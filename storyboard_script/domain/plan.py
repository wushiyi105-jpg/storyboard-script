"""Model-driven tool-or-final planning for storyboard-script."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from storyboard_script.domain.gate import run_gates
from storyboard_script.domain.render import render_storyboard
from storyboard_script.domain.tools import (
    TOOL_STEP_LIMIT,
    TOOL_VERSION,
    ToolError,
    ToolNotFoundError,
    ToolRegistry,
)

ActionCallback = Callable[[dict[str, Any], list[dict[str, Any]]], dict[str, Any]]


class PlanError(ValueError):
    """The plan violates the tool-or-final protocol."""


class PlanStepLimitError(PlanError):
    """The planner exceeded the allowed number of decisions."""


def _step_record(
    index: int,
    action: str,
    payload: dict[str, Any],
    *,
    ok: bool,
    observation: dict[str, Any] | None = None,
    error: str = "",
    observation_sha256: str = "",
    output: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "step": index,
        "action": action,
        "tool": payload.get("tool"),
        "args": payload.get("args", {}),
        "reason": payload.get("reason", ""),
        "ok": ok,
        "observation": observation,
        "observation_sha256": observation_sha256,
        "output": output,
        "error": error,
    }


def _decision(step: Any, index: int) -> dict[str, Any]:
    if not isinstance(step, dict):
        raise PlanError(f"step {index} must be an object")
    action = step.get("action")
    if action not in {"tool", "final"}:
        raise PlanError(f"step {index} action must be tool or final")
    expected = (
        {"action", "tool", "args", "reason"} if action == "tool" else {"action", "output", "reason"}
    )
    extra = [key for key in step if key not in expected]
    missing = [key for key in expected if key not in step]
    if missing or extra:
        raise PlanError(f"step {index} {action} keys must be exactly {sorted(expected)}")
    if not isinstance(step["reason"], str) or not step["reason"].strip():
        raise PlanError(f"step {index} reason must be a non-empty string")
    if action == "tool" and not isinstance(step["args"], dict):
        raise PlanError(f"step {index} args must be an object")
    return step


def validate_output(facts: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        raise PlanError("final output must be an object")
    storyboard = render_storyboard(facts, output, [], "PLAN")
    gates = run_gates(facts, output, storyboard)
    failed = [item["gate"] for item in gates if not item["passed"]]
    if failed:
        raise PlanError("门禁未通过：" + "、".join(failed))
    return output


def run_agent_plan(
    facts: dict[str, Any],
    source_refs: list[dict[str, Any]] | None,
    decide: ActionCallback,
    *,
    max_steps: int = TOOL_STEP_LIMIT,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    registry = ToolRegistry(facts, source_refs)
    trace: list[dict[str, Any]] = []
    tool_calls = 0
    for index in range(1, max_steps + 1):
        try:
            step = decide({"step": index, "tools": registry.describe(), "trace": trace}, trace)
        except PlanStepLimitError:
            raise
        except Exception as exc:
            raise PlanError(f"model decision failed at step {index}: {exc}") from exc
        step = _decision(step, index)
        if step["action"] == "tool":
            try:
                result = registry.call(step["tool"], step["args"])
            except ToolNotFoundError as exc:
                trace.append(_step_record(index, "tool", step, ok=False, error=str(exc)))
                raise PlanError(str(exc)) from exc
            except ToolError as exc:
                error = f"{type(exc).__name__}: {exc}"
                trace.append(_step_record(index, "tool", step, ok=False, error=error))
                continue
            tool_calls += 1
            trace.append(
                _step_record(
                    index,
                    "tool",
                    step,
                    ok=True,
                    observation=result["observation"],
                    observation_sha256=result["observation_sha256"],
                )
            )
            continue
        if tool_calls == 0:
            message = "final requires tool observation"
            trace.append(_step_record(index, "final", step, ok=False, error=message))
            raise PlanError("final before any successful tool call")
        distinct = {
            item["tool"] for item in trace if item.get("action") == "tool" and item.get("ok")
        }
        if len(distinct) < 2:
            message = "final requires two distinct tools"
            trace.append(_step_record(index, "final", step, ok=False, error=message))
            raise PlanError("final requires observations from two distinct tools")
        try:
            checked = validate_output(facts, step["output"])
        except PlanError as exc:
            trace.append(_step_record(index, "final", step, ok=False, error=str(exc)))
            raise
        except Exception as exc:  # noqa: BLE001 - schema errors become plan failures
            message = f"invalid final output: {type(exc).__name__}: {exc}"
            trace.append(_step_record(index, "final", step, ok=False, error=message))
            raise PlanError(message) from exc
        trace.append(_step_record(index, "final", step, ok=True, output=step["output"]))
        return checked, trace
    raise PlanStepLimitError(f"plan exceeded {max_steps} steps without final")


def replay_tools(
    facts: dict[str, Any],
    source_refs: list[dict[str, Any]] | None,
    trace: list[dict[str, Any]],
) -> None:
    """Recompute every successful observation and compare content and digest."""
    registry = ToolRegistry(facts, source_refs)
    for item in trace:
        if not isinstance(item, dict) or item.get("action") != "tool" or item.get("ok") is not True:
            continue
        result = registry.call(item.get("tool"), item.get("args"))
        if result["observation_sha256"] != item.get("observation_sha256"):
            raise PlanError(f"tool observation digest mismatch at step {item.get('step')}")
        if result["observation"] != item.get("observation"):
            raise PlanError(f"tool observation content mismatch at step {item.get('step')}")


def plan_summary(trace: list[dict[str, Any]]) -> dict[str, Any]:
    tools = [item["tool"] for item in trace if item.get("action") == "tool" and item.get("ok")]
    return {
        "tool_version": TOOL_VERSION,
        "step_limit": TOOL_STEP_LIMIT,
        "step_count": len(trace),
        "tool_calls": len(tools),
        "tools": tools,
    }


def validate_plan(
    facts: dict[str, Any],
    source_refs: list[dict[str, Any]] | None,
    container: Any,
    model_output: dict[str, Any],
) -> None:
    """Validate the persisted plan, replay every step, and bind the unique final."""
    if not isinstance(container, dict):
        raise PlanError("agent plan must be an object")
    expected_keys = {"plan", "summary", "explanation", "requests_made", "source_ids"}
    if set(container) != expected_keys:
        raise PlanError(f"agent plan keys must be exactly {sorted(expected_keys)}")
    trace = container["plan"]
    if not isinstance(trace, list) or not trace:
        raise PlanError("agent plan trace must be a non-empty array")
    if len(trace) > TOOL_STEP_LIMIT:
        raise PlanError("agent plan exceeds the step limit")
    allowed = {
        "step",
        "action",
        "tool",
        "args",
        "reason",
        "ok",
        "observation",
        "observation_sha256",
        "output",
        "error",
    }
    registry = ToolRegistry(facts, source_refs)
    final_indexes: list[int] = []
    successes: list[str] = []
    for expected, item in enumerate(trace, start=1):
        if not isinstance(item, dict):
            raise PlanError(f"step {expected} must be an object")
        if set(item) != allowed:
            raise PlanError(f"step {expected} keys must be exactly {sorted(allowed)}")
        if item.get("step") != expected:
            raise PlanError(f"step numbering must be consecutive at {expected}")
        action = item.get("action")
        if action not in {"tool", "final"}:
            raise PlanError(f"step {expected} action must be tool or final")
        if not isinstance(item.get("reason"), str) or not item["reason"].strip():
            raise PlanError(f"step {expected} reason must be a non-empty string")
        if action == "tool":
            if not isinstance(item.get("tool"), str) or not item["tool"].strip():
                raise PlanError(f"step {expected} tool must be a non-empty string")
            if not isinstance(item.get("args"), dict):
                raise PlanError(f"step {expected} args must be an object")
            if item.get("output") is not None:
                raise PlanError(f"step {expected} tool cannot carry final output")
            if not isinstance(item.get("ok"), bool):
                raise PlanError(f"step {expected} ok must be boolean")
            if item["ok"]:
                if item.get("error") != "":
                    raise PlanError(f"step {expected} successful tool carries an error")
                observation = item.get("observation")
                if not isinstance(observation, dict):
                    raise PlanError(f"step {expected} successful tool lacks observation")
                try:
                    result = registry.call(item["tool"], item["args"])
                except ToolError as exc:
                    raise PlanError(
                        f"successful tool no longer replays at step {expected}: {exc}"
                    ) from exc
                if result["observation"] != observation:
                    raise PlanError(f"tool observation content mismatch at step {expected}")
                if result["observation_sha256"] != item.get("observation_sha256"):
                    raise PlanError(f"tool observation digest mismatch at step {expected}")
                successes.append(item["tool"])
            else:
                if item.get("observation") is not None or item.get("observation_sha256") != "":
                    raise PlanError(f"step {expected} failed tool carries an observation")
                error = item.get("error")
                if not isinstance(error, str) or not error:
                    raise PlanError(f"step {expected} failed tool lacks error")
                try:
                    registry.call(item["tool"], item["args"])
                except ToolError as exc:
                    replay = f"{type(exc).__name__}: {exc}"
                    if replay != error:
                        raise PlanError(f"failed tool replay mismatch at step {expected}") from exc
                else:
                    raise PlanError(
                        f"failed tool unexpectedly replays successfully at step {expected}"
                    )
            continue
        final_indexes.append(expected)
        if expected != len(trace):
            raise PlanError("final must be the last step")
        if item.get("tool") is not None or item.get("args") != {}:
            raise PlanError("final step cannot carry tool fields")
        if item.get("ok") is not True or item.get("error") != "":
            raise PlanError("final step must be successful")
        if item.get("observation") is not None or item.get("observation_sha256") != "":
            raise PlanError("final step cannot carry a tool observation")
        output = item.get("output")
        if not isinstance(output, dict):
            raise PlanError("final step must carry an output object")
        if validate_output(facts, output) != model_output:
            raise PlanError("final output does not match the persisted model output")
    if final_indexes != [len(trace)]:
        raise PlanError("plan must contain exactly one final step")
    if len(set(successes)) < 2:
        raise PlanError("final requires observations from two distinct tools")
    if container.get("summary") != plan_summary(trace):
        raise PlanError("plan summary does not match the replayed trace")
    if container.get("explanation") != explain_trace(trace):
        raise PlanError("plan explanation does not match the replayed trace")
    if container.get("requests_made") != len(trace):
        raise PlanError("requests_made does not match the decision count")
    if container.get("source_ids") != model_output.get("source_ids"):
        raise PlanError("plan source_ids do not match the final output")


def explain_trace(trace: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for item in trace:
        if item.get("action") == "tool":
            status = "成功" if item.get("ok") else "失败"
            lines.append(
                f"第 {item['step']} 步：查 {item['tool']}（{status}）；"
                f"原因：{item.get('reason', '')}"
            )
        else:
            lines.append(f"第 {item['step']} 步：给出分镜终稿")
    return "\n".join(lines)


def dump_trace(trace: list[dict[str, Any]]) -> str:
    return json.dumps(trace, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


__all__ = [
    "PlanError",
    "PlanStepLimitError",
    "dump_trace",
    "explain_trace",
    "plan_summary",
    "replay_tools",
    "run_agent_plan",
    "validate_output",
    "validate_plan",
]

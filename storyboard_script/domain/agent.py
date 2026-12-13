"""Runtime-model agent path: read-only tools first, then one storyboard output."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from storyboard_script.domain import spec
from storyboard_script.domain.ai_settings import apply_env
from storyboard_script.domain.engine import (
    CaseValidationError,
    _now,
    _report_id,
    _store_facts,
    canonical_digest,
    validate_case,
)
from storyboard_script.domain.facts import FactsError, compute_facts, sha256_text
from storyboard_script.domain.gate import GateFailure, run_gates
from storyboard_script.domain.model import HttpTransport, build_messages
from storyboard_script.domain.plan import (
    PlanError,
    dump_trace,
    explain_trace,
    plan_summary,
    replay_tools,
    run_agent_plan,
)
from storyboard_script.domain.render import render_storyboard, render_voiceover

ENV_AGENT_EVIDENCE = "STORYBOARD_SCRIPT_AGENT_EVIDENCE"


class ModelDecisionError(PlanError):
    """The model decision is not valid JSON or lacks action/output."""


def build_agent_messages(facts: dict[str, Any], context: dict[str, Any]) -> list[dict[str, str]]:
    protocol = [
        "你是分镜脚本规划器。先调用只读工具核实行级事实，再一次性给出最终分镜。",
        "只输出一个 JSON 对象，不要 Markdown 代码围栏。",
        "工具动作：",
        '{"action":"tool","tool":"<工具名>","args":{...},"reason":"<为什么查>"}',
        "终稿动作：",
        '{"action":"final","output":{...},"reason":"<为什么可以定稿>"}',
        "最多 5 步；final 前至少成功调用两个不同工具；工具失败可换工具重试。",
        "output 必须含 title、summary、shots、checks、risks、source_ids。",
        "shots 数量等于脚本行数，逐镜字段：shot_id、shot_type、camera_move、pace、"
        "transition、duration_seconds、visual、subtitle、voiceover、performance_note、sfx_note。",
        "voiceover 必须逐字等于对应脚本行；duration_seconds 必须等于该行程序秒数（容差 0.1）；",
        "subtitle 必须是 voiceover 的子串且不超过 20 字；visual 不含阿拉伯数字。",
        "可选枚举：景别 "
        + "/".join(spec.SHOT_TYPES)
        + "；运镜 "
        + "/".join(spec.CAMERA_MOVES)
        + "；节奏 "
        + "/".join(spec.PACES)
        + "；转场 "
        + "/".join(spec.TRANSITIONS)
        + "。",
    ]
    observation = {
        "step": context.get("step"),
        "tools": context.get("tools"),
        "trace": [
            {
                "step": item.get("step"),
                "action": item.get("action"),
                "tool": item.get("tool"),
                "ok": item.get("ok"),
                "observation": item.get("observation"),
                "error": item.get("error"),
            }
            for item in context.get("trace", [])
        ],
    }
    messages = build_messages(facts)
    messages.append({"role": "system", "content": "\n".join(protocol)})
    messages.append(
        {
            "role": "user",
            "content": "当前规划上下文：\n"
            + json.dumps(observation, ensure_ascii=False, sort_keys=True),
        }
    )
    return messages


def parse_decision(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
    if text.startswith("{") and text.endswith("}"):
        pass
    else:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ModelDecisionError("model decision contains no JSON object")
        text = text[start : end + 1]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ModelDecisionError(f"model decision is not JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ModelDecisionError("model decision must be an object")
    return data


class ModelDecider:
    """Make one HTTP call per plan step using the configured runtime model."""

    def __init__(self, facts: dict[str, Any], transport: Any | None = None) -> None:
        apply_env()
        self.facts = facts
        self.transport = transport or HttpTransport()
        self.requests_made = 0

    def __call__(self, context: dict[str, Any], trace: list[dict[str, Any]]) -> dict[str, Any]:
        content = self.transport.complete(build_agent_messages(self.facts, context))
        self.requests_made += 1
        return parse_decision(content)


def _write_agent_evidence(record: dict[str, Any], trace: list[dict[str, Any]]) -> None:
    target = os.environ.get(ENV_AGENT_EVIDENCE, "").strip()
    if not target:
        return
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    summary = plan_summary(trace)
    payload = {
        "synthetic": True,
        "review_id": record["report_id"],
        "status": record["status"],
        "gate_passed": sum(1 for item in record["gates"] if item["passed"]),
        "gate_checks": len(record["gates"]),
        "gate_failed": sum(1 for item in record["gates"] if not item["passed"]),
        "shot_count": record["shot_count"],
        "total_seconds": record["total_seconds"],
        "verdict": record["verdict"],
        "tools": summary["tools"],
        "tool_calls": summary["tool_calls"],
        "step_count": summary["step_count"],
        "plan_sha256": record["plan_sha256"],
        "final_sha256": record["final_sha256"],
        "input_sha256": record["input_sha256"],
        "storyboard_sha256": sha256_text(record["storyboard"]),
        "voiceover_sha256": sha256_text(record["voiceover"]),
        "trace_sha256": sha256_text(dump_trace(trace)),
        "requests_made": record["agent_plan"].get("requests_made", 0),
        "plan_bytes": len(record["storyboard"].encode("utf-8")),
        "summary_length": len(record["payload"]["summary"]),
        "title_length": len(record["payload"]["title"]),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def run_agent_report(
    case: dict[str, Any],
    store: Any,
    decide: Any | None = None,
    transport: Any | None = None,
) -> dict[str, Any]:
    validate_case(case)
    try:
        facts = compute_facts(case)
    except FactsError as exc:
        raise CaseValidationError(str(exc)) from exc
    facts["case_id"] = case["case_id"].strip()
    if decide is None:
        decide = ModelDecider(facts, transport)
    output, trace = run_agent_plan(facts, case.get("sources", []), decide)
    requests = getattr(decide, "requests_made", 0)
    report_id = _report_id(case, facts)
    storyboard = render_storyboard(facts, output, [], report_id)
    gates = run_gates(facts, output, storyboard)
    if not all(item["passed"] for item in gates):
        raise GateFailure(gates)
    storyboard = render_storyboard(facts, output, gates, report_id)
    voiceover = render_voiceover(facts, output)
    plan_payload = {
        "plan": trace,
        "summary": plan_summary(trace),
        "explanation": explain_trace(trace),
        "requests_made": requests,
        "source_ids": output["source_ids"],
    }
    record = {
        "report_id": report_id,
        "case_id": case["case_id"].strip(),
        "title": output["title"].strip(),
        "input_sha256": canonical_digest(case),
        "version": 1,
        "status": "model_validated",
        "shot_count": len(output["shots"]),
        "total_seconds": float(output["total_seconds"]),
        "verdict": output["pacing"],
        "payload": output,
        "facts": _store_facts(facts),
        "gates": gates,
        "storyboard": storyboard,
        "voiceover": voiceover,
        "proof": sha256_text(storyboard),
        "edits": [],
        "agent_plan": plan_payload,
        "plan_sha256": sha256_text(
            json.dumps(plan_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        ),
        "final_sha256": sha256_text(storyboard + "\n" + voiceover + "\n" + dump_trace(trace)),
        "updated_at": _now(),
    }
    store.save(record)
    _write_agent_evidence(record, trace)
    return record


def confirm_agent(store: Any, report_id: str) -> dict[str, Any]:
    record = store.get(report_id)
    if record is None:
        raise KeyError(f"unknown report: {report_id}")
    if record["status"] == "confirmed":
        return record
    if record["proof"] != sha256_text(record["storyboard"]):
        raise PlanError(f"storyboard hash drifted for {report_id}")
    facts = record["facts"]
    replay_tools(facts, [], record["agent_plan"].get("plan", []))
    gates = run_gates(facts, record["payload"], record["storyboard"])
    failed = [item["gate"] for item in gates if not item["passed"]]
    if failed:
        raise PlanError("确认失败：门禁未通过 " + ", ".join(failed))
    record["status"] = "confirmed"
    record["gates"] = gates
    record["version"] = record["version"] + 1
    record["updated_at"] = _now()
    record["edits"] = record["edits"] + [
        {"version": record["version"], "note": "Agent 结果确认，逐工具重放通过"}
    ]
    store.save(record)
    _write_agent_evidence(record, record["agent_plan"].get("plan", []))
    return record


def agent_trace_view(record: dict[str, Any]) -> dict[str, Any]:
    plan = record.get("agent_plan", {})
    return {
        "trace": plan.get("plan", []),
        "summary": plan.get("summary", {}),
        "explanation": plan.get("explanation", ""),
    }


__all__ = [
    "ENV_AGENT_EVIDENCE",
    "ModelDecider",
    "ModelDecisionError",
    "agent_trace_view",
    "build_agent_messages",
    "confirm_agent",
    "parse_decision",
    "run_agent_report",
]

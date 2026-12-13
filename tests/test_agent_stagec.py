"""Stage C: read-only tools, tool-or-final plan, agent report and BYOK."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from storyboard_script.domain.agent import confirm_agent, run_agent_report
from storyboard_script.domain.ai_settings import (
    clear_key,
    load_settings,
    save_settings,
    settings_view,
)
from storyboard_script.domain.plan import PlanError, replay_tools, run_agent_plan
from storyboard_script.domain.store import Store
from storyboard_script.domain.tools import ToolArgumentError, ToolNotFoundError, ToolRegistry
from tests.fixture_model import build_output


def _registry(facts: dict[str, Any]) -> ToolRegistry:
    return ToolRegistry(facts)


def test_seven_read_only_tools_and_overview(case, facts) -> None:
    facts["case_id"] = case["case_id"]
    registry = _registry(facts)
    names = [item["name"] for item in registry.describe()]
    assert names == [
        "duration_detail",
        "keep_detail",
        "shot_candidates",
        "shot_detail",
        "source_lookup",
        "storyboard_overview",
        "voiceover_detail",
    ]
    overview = registry.call("storyboard_overview", {})["observation"]
    assert overview["case_id"] == case["case_id"]
    assert overview["total_chars"] == 93
    assert overview["total_seconds"] == 22.2
    assert overview["shot_ids"] == [f"S-0{i}" for i in range(1, 7)]
    assert "全稿 93 字" in overview["anchors"]


def test_tool_arguments_are_strict(facts) -> None:
    registry = _registry(facts)
    with pytest.raises(ToolArgumentError):
        registry.call("shot_detail", {"shot_id": "S-99"})
    with pytest.raises(ToolArgumentError):
        registry.call("shot_detail", {"shot_id": "S-01", "extra": 1})
    with pytest.raises(ToolNotFoundError):
        registry.call("delete_everything", {})
    keep = registry.call("keep_detail", {"phrase": facts["must_keep"][0]})["observation"]
    assert keep["occurrences"] >= 1


class _FinalAfterOne:
    def __init__(self, output: dict[str, Any]) -> None:
        self.output = output
        self.requests_made = 0

    def __call__(self, context, trace):
        self.requests_made += 1
        if not trace:
            return {
                "action": "tool",
                "tool": "storyboard_overview",
                "args": {},
                "reason": "先看总览",
            }
        return {"action": "final", "output": self.output, "reason": "直接定稿"}


def test_plan_requires_two_distinct_tools(case, facts) -> None:
    with pytest.raises(PlanError, match="two distinct tools"):
        run_agent_plan(facts, case["sources"], _FinalAfterOne(build_output(facts)))


class _PlanDecider:
    def __init__(self, output: dict[str, Any]) -> None:
        self.output = output
        self.requests_made = 0

    def __call__(self, context, trace):
        self.requests_made += 1
        if not trace:
            return {"action": "tool", "tool": "storyboard_overview", "args": {}, "reason": "总览"}
        if len(trace) == 1:
            return {
                "action": "tool",
                "tool": "duration_detail",
                "args": {"shot_id": "S-01"},
                "reason": "核对首镜秒数",
            }
        return {"action": "final", "output": self.output, "reason": "事实已核对"}


def test_agent_report_is_deterministic(case, facts, store, tmp_path, monkeypatch) -> None:
    output = build_output(facts)
    monkeypatch.setenv("STORYBOARD_SCRIPT_DB", str(tmp_path / "agent.sqlite3"))
    first = run_agent_report(case, store, _PlanDecider(output))
    assert first["status"] == "model_validated"
    assert first["shot_count"] == 6
    assert first["total_seconds"] == 22.2
    assert all(item["passed"] for item in first["gates"])
    assert first["agent_plan"]["summary"]["tool_calls"] == 2
    assert len(first["plan_sha256"]) == 64
    second_store = Store(tmp_path / "agent2.sqlite3")
    try:
        second = run_agent_report(case, second_store, _PlanDecider(output))
    finally:
        second_store.close()
    assert second["plan_sha256"] == first["plan_sha256"]
    assert second["final_sha256"] == first["final_sha256"]


def test_agent_rejects_bad_final(case, facts, store) -> None:
    output = build_output(facts)
    output["shots"][0]["duration_seconds"] = 9.9
    with pytest.raises(PlanError):
        run_agent_report(case, store, _PlanDecider(output))


def test_confirm_replays_tools_and_is_idempotent(case, facts, store) -> None:
    record = run_agent_report(case, store, _PlanDecider(build_output(facts)))
    confirmed = confirm_agent(store, record["report_id"])
    assert confirmed["status"] == "confirmed"
    assert confirm_agent(store, record["report_id"])["status"] == "confirmed"
    trace = record["agent_plan"]["plan"]
    replay_tools(record["facts"], [], trace)
    trace[0]["observation_sha256"] = "0" * 64
    with pytest.raises(PlanError, match="digest mismatch"):
        replay_tools(record["facts"], [], trace)


def test_byok_masks_and_roundtrips(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STORYBOARD_SCRIPT_DB", str(tmp_path / "settings.sqlite3"))
    assert settings_view()["source"] == "none"
    saved = save_settings("https://api.example.com/v1", "demo-model", "sk-test-123456")
    assert saved["key_masked"] == "****3456"
    assert load_settings()["api_key"] == "sk-test-123456"
    cleared = clear_key()
    assert cleared["key_masked"] == ""
    assert settings_view()["source"] == "none"


def test_agent_evidence_contains_plan_and_trace(case, facts, store, tmp_path, monkeypatch) -> None:
    evidence = tmp_path / "agent-evidence.json"
    monkeypatch.setenv("STORYBOARD_SCRIPT_AGENT_EVIDENCE", str(evidence))
    record = run_agent_report(case, store, _PlanDecider(build_output(facts)))
    payload = json.loads(evidence.read_text(encoding="utf-8"))
    assert payload["review_id"] == record["report_id"]
    assert payload["gate_checks"] == 22
    assert payload["tool_calls"] == 2
    assert payload["plan_sha256"] == record["plan_sha256"]
    assert payload["final_sha256"] == record["final_sha256"]
    assert payload["shot_count"] == 6
    assert (
        payload["trace_sha256"]
        == hashlib.sha256(
            json.dumps(
                record["agent_plan"]["plan"],
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
    )

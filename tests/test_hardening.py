"""Hardening tests for provenance, plan binding and effective BYOK config."""

from __future__ import annotations

import json
from typing import Any

import pytest

from storyboard_script.domain.agent import confirm_agent, run_agent_report
from storyboard_script.domain.ai_settings import (
    clear_key,
    effective_config,
    save_settings,
    settings_view,
)
from storyboard_script.domain.engine import (
    TamperError,
    apply_edits,
    confirm_report,
    run_report,
)
from storyboard_script.domain.model import HttpTransport
from storyboard_script.domain.plan import PlanError
from tests.fixture_model import StubModel, build_output


def _configure(stub: StubModel, monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("STORYBOARD_SCRIPT_MODEL_BASE_URL", stub.base_url)
    monkeypatch.setenv("STORYBOARD_SCRIPT_MODEL_API_KEY", "synthetic-key-a")
    monkeypatch.setenv("STORYBOARD_SCRIPT_MODEL_NAME", "synthetic-model-a")
    monkeypatch.setenv("STORYBOARD_SCRIPT_DB", str(tmp_path / "settings.sqlite3"))


class _PlanDecider:
    def __init__(self, output: dict[str, Any]) -> None:
        self.output = output
        self.requests_made = 0

    def __call__(self, context: dict[str, Any], trace: list[dict[str, Any]]) -> dict[str, Any]:
        self.requests_made += 1
        if not trace:
            return {"action": "tool", "tool": "storyboard_overview", "args": {}, "reason": "总览"}
        if len(trace) == 1:
            return {
                "action": "tool",
                "tool": "duration_detail",
                "args": {"shot_id": "S-01"},
                "reason": "核对首镜",
            }
        return {"action": "final", "output": self.output, "reason": "定稿"}


def _agent(case, store, facts):
    return run_agent_report(case, store, _PlanDecider(build_output(facts)))


def test_confirm_detects_case_and_gate_changes(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(stub, monkeypatch, tmp_path)
    record = run_report(case, store)
    changed_case = json.loads(json.dumps(case, ensure_ascii=False))
    changed_case["facts"]["script"] = changed_case["facts"]["script"].replace("80", "81")
    store.conn.execute(
        "UPDATE storyboard_sheets SET case_json = ? WHERE report_id = ?",
        (json.dumps(changed_case, ensure_ascii=False), record["report_id"]),
    )
    store.conn.commit()
    with pytest.raises(TamperError):
        confirm_report(store, record["report_id"])


def test_confirm_detects_stored_storyboard_change(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(stub, monkeypatch, tmp_path)
    record = run_report(case, store)
    changed_storyboard = record["storyboard"].replace("山雾茶铺", "山雾茶铺改", 1)
    store.conn.execute(
        "UPDATE storyboard_sheets SET storyboard = ? WHERE report_id = ?",
        (changed_storyboard, record["report_id"]),
    )
    store.conn.commit()
    with pytest.raises(TamperError):
        confirm_report(store, record["report_id"])


def test_confirm_detects_input_sha_change(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(stub, monkeypatch, tmp_path)
    record = run_report(case, store)
    store.conn.execute(
        "UPDATE storyboard_sheets SET input_sha256 = ? WHERE report_id = ?",
        ("0" * 64, record["report_id"]),
    )
    store.conn.commit()
    with pytest.raises(TamperError):
        confirm_report(store, record["report_id"])


def test_confirm_detects_gate_change(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(stub, monkeypatch, tmp_path)
    record = run_report(case, store)
    gates = json.loads(json.dumps(record["gates"], ensure_ascii=False))
    gates[0]["note"] = "forged"
    store.conn.execute(
        "UPDATE storyboard_sheets SET gates = ? WHERE report_id = ?",
        (json.dumps(gates, ensure_ascii=False), record["report_id"]),
    )
    store.conn.commit()
    with pytest.raises(TamperError):
        confirm_report(store, record["report_id"])


@pytest.mark.parametrize("field", ["output", "observation_sha256", "summary", "explanation"])
def test_agent_plan_tamper_is_rejected(case, facts, store, field) -> None:
    record = _agent(case, store, facts)
    plan = json.loads(json.dumps(record["agent_plan"], ensure_ascii=False))
    if field == "output":
        plan["plan"][-1]["output"]["shots"][0]["visual"] = "被改过的画面"
    elif field == "observation_sha256":
        plan["plan"][0]["observation_sha256"] = "0" * 64
    elif field == "summary":
        plan["summary"]["tool_calls"] = 99
    else:
        plan["explanation"] = "伪造说明"
    store.conn.execute(
        "UPDATE storyboard_sheets SET agent_plan = ? WHERE report_id = ?",
        (json.dumps(plan, ensure_ascii=False), record["report_id"]),
    )
    store.conn.commit()
    with pytest.raises((TamperError, PlanError)):
        confirm_agent(store, record["report_id"])


def test_edit_preserves_plan_and_original(case, facts, store) -> None:
    record = _agent(case, store, facts)
    edited = apply_edits(store, record["report_id"], {"title": "山雾茶铺：六镜一季新茶"})
    assert edited["edited"] is True
    assert edited["render_status"] == "edited"
    assert edited["agent_plan"] == record["agent_plan"]
    assert edited["original_output"] == record["original_output"]
    assert edited["model_output"] == record["model_output"]
    assert edited["edit_log"][0]["changes"][0]["path"] == "title"
    assert edited["final_sha256"] != record["final_sha256"]
    confirmed = confirm_agent(store, record["report_id"])
    assert confirmed["status"] == "confirmed"


def test_edit_log_detects_after_change(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(stub, monkeypatch, tmp_path)
    record = run_report(case, store)
    edited = apply_edits(store, record["report_id"], {"title": "山雾茶铺：六镜一季新茶"})
    log = json.loads(json.dumps(edited["edit_log"], ensure_ascii=False))
    log[0]["after_sha256"] = "0" * 64
    store.conn.execute(
        "UPDATE storyboard_sheets SET edit_log = ? WHERE report_id = ?",
        (json.dumps(log, ensure_ascii=False), record["report_id"]),
    )
    store.conn.commit()
    with pytest.raises(TamperError):
        confirm_report(store, record["report_id"])


def test_confirmed_record_is_still_verified(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(stub, monkeypatch, tmp_path)
    record = run_report(case, store)
    confirm_report(store, record["report_id"])
    store.conn.execute(
        "UPDATE storyboard_sheets SET voiceover = ? WHERE report_id = ?",
        (record["voiceover"] + "\n篡改", record["report_id"]),
    )
    store.conn.commit()
    with pytest.raises(TamperError):
        confirm_report(store, record["report_id"])


def test_base_and_agent_ids_do_not_collide(case, facts, stub, store, monkeypatch, tmp_path) -> None:
    _configure(stub, monkeypatch, tmp_path)
    base = run_report(case, store)
    agent = _agent(case, store, facts)
    assert base["report_id"] != agent["report_id"]
    assert base["stage"] == "base"
    assert agent["stage"] == "agent"


def test_settings_external_overrides_saved_per_field(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STORYBOARD_SCRIPT_DB", str(tmp_path / "settings.sqlite3"))
    save_settings("https://saved.example/v1", "saved-model", "saved-key-1234")
    monkeypatch.setenv("STORYBOARD_SCRIPT_MODEL_NAME", "external-model")
    current = effective_config()
    assert current.base_url == "https://saved.example/v1"
    assert current.model == "external-model"
    assert current.api_key == "saved-key-1234"
    assert current.sources["base_url"] == "sqlite"
    assert current.sources["model"] == "env"
    assert current.sources["api_key"] == "sqlite"
    assert settings_view()["fields"]["model"] == "env"


def test_clear_key_keeps_address_and_external_key(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STORYBOARD_SCRIPT_DB", str(tmp_path / "settings.sqlite3"))
    save_settings("https://saved.example/v1", "saved-model", "saved-key-1234")
    monkeypatch.setenv("STORYBOARD_SCRIPT_MODEL_API_KEY", "external-key-9999")
    cleared = clear_key()
    assert cleared["key_masked"] == "****9999"
    assert cleared["base_url"] == "https://saved.example/v1"
    assert cleared["model"] == "saved-model"
    assert effective_config().api_key == "external-key-9999"
    assert effective_config().sources["api_key"] == "env"


def test_transport_sends_no_authorization_with_empty_key(stub, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STORYBOARD_SCRIPT_DB", str(tmp_path / "settings.sqlite3"))
    monkeypatch.setenv("STORYBOARD_SCRIPT_MODEL_BASE_URL", stub.base_url)
    monkeypatch.setenv("STORYBOARD_SCRIPT_MODEL_NAME", "synthetic-model")
    monkeypatch.delenv("STORYBOARD_SCRIPT_MODEL_API_KEY", raising=False)
    transport = HttpTransport()
    transport.complete([{"role": "user", "content": "{}"}])
    assert stub.exchanges[-1]["authorization_present"] is False


def test_saved_and_external_keys_rotate(stub, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STORYBOARD_SCRIPT_DB", str(tmp_path / "settings.sqlite3"))
    monkeypatch.setenv("STORYBOARD_SCRIPT_MODEL_BASE_URL", stub.base_url)
    monkeypatch.setenv("STORYBOARD_SCRIPT_MODEL_NAME", "synthetic-model")
    save_settings(stub.base_url, "saved-model", "saved-key-1111")
    monkeypatch.delenv("STORYBOARD_SCRIPT_MODEL_API_KEY", raising=False)
    HttpTransport().complete([{"role": "user", "content": "{}"}])
    assert stub.exchanges[-1]["authorization_tail"] == "1111"
    monkeypatch.setenv("STORYBOARD_SCRIPT_MODEL_API_KEY", "external-key-2222")
    HttpTransport().complete([{"role": "user", "content": "{}"}])
    assert stub.exchanges[-1]["authorization_tail"] == "2222"


def test_base_stage_rejects_an_agent_plan(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(stub, monkeypatch, tmp_path)
    record = run_report(case, store)
    fake_plan = {
        "plan": [],
        "summary": {},
        "explanation": "",
        "requests_made": 0,
        "source_ids": [],
    }
    store.conn.execute(
        "UPDATE storyboard_sheets SET agent_plan = ? WHERE report_id = ?",
        (json.dumps(fake_plan, ensure_ascii=False), record["report_id"]),
    )
    store.conn.commit()
    with pytest.raises(TamperError):
        confirm_report(store, record["report_id"])
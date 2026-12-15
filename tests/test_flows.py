"""End-to-end flow tests for storyboard_script."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from storyboard_script.domain import model
from storyboard_script.domain.engine import (
    AlreadyConfirmedError,
    EditRejectedError,
    GateFailure,
    TamperError,
    apply_edits,
    confirm_report,
    run_report,
)
from storyboard_script.domain.model import ModelConfigError
from storyboard_script.domain.store import Store
from storyboard_script.iface.cli import app
from storyboard_script.iface.web import app as web_app
from tests.conftest import SAMPLE_PATH
from tests.fixture_model import build_output

runner = CliRunner()
client = TestClient(web_app)


def _configure(monkeypatch: pytest.MonkeyPatch, stub, tmp_path: Path) -> None:
    monkeypatch.setenv(model.ENV_BASE_URL, stub.base_url)
    monkeypatch.setenv(model.ENV_API_KEY, "test-key")
    monkeypatch.setenv(model.ENV_MODEL, "stub-model")
    monkeypatch.setenv(model.ENV_TIMEOUT, "5")
    monkeypatch.setenv("STORYBOARD_SCRIPT_DB", str(tmp_path / "settings.sqlite3"))
    monkeypatch.setenv(
        "STORYBOARD_SCRIPT_SYNTHETIC_EVIDENCE", str(tmp_path / "evidence" / "synthetic.json")
    )


def test_run_report_creates_draft(case, facts, stub, store, monkeypatch, tmp_path) -> None:
    _configure(monkeypatch, stub, tmp_path)
    record = run_report(case, store)
    assert record["status"] == "draft"
    assert record["version"] == 1
    assert record["shot_count"] == 6
    assert record["verdict"] == "on_target"
    assert record["total_seconds"] == 22.2
    assert len(record["proof"]) == 64
    assert len(stub.requests) == 1
    assert store.get(record["report_id"])["title"] == record["title"]


def test_evidence_file_is_written(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(monkeypatch, stub, tmp_path)
    record = run_report(case, store)
    evidence = json.loads(
        (tmp_path / "evidence" / "synthetic.json").read_text(encoding="utf-8")
    )
    assert evidence["report_id"] == record["report_id"]
    assert evidence["http_requests"] == 1
    assert evidence["gates"] == {"passed": 22, "total": 22}
    assert evidence["counts"]["lines"] == 6
    assert evidence["bytes"]["storyboard"] > 1000
    assert evidence["digests"]["storyboard_sha256"] == record["proof"]


def test_history_and_counts(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(monkeypatch, stub, tmp_path)
    record = run_report(case, store)
    assert store.counts() == {"sheets": 1, "confirmed": 0, "shots": 6}
    history = store.history()
    assert history[0]["report_id"] == record["report_id"]
    confirm_report(store, record["report_id"])
    assert store.counts()["confirmed"] == 1


def test_gate_failure_when_model_changes_duration(
    case, facts, stub, store, monkeypatch, tmp_path
) -> None:
    _configure(monkeypatch, stub, tmp_path)
    payload = build_output(facts)
    payload["shots"][0]["duration_seconds"] = 9.9
    stub.raw_content = json.dumps(payload, ensure_ascii=False)
    with pytest.raises(GateFailure) as excinfo:
        run_report(case, store)
    assert "G3-1" in str(excinfo.value)
    assert store.history() == []


def test_missing_model_config_fails_explicitly(case, store, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("STORYBOARD_SCRIPT_DB", str(tmp_path / "missing.sqlite3"))
    for name in ("ENV_BASE_URL", "ENV_API_KEY", "ENV_MODEL"):
        monkeypatch.delenv(getattr(model, name), raising=False)
    with pytest.raises(ModelConfigError):
        run_report(case, store)


def test_apply_edits_bumps_version(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(monkeypatch, stub, tmp_path)
    record = run_report(case, store)
    edited = apply_edits(store, record["report_id"], {"title": "山雾茶铺：六镜一季新茶"})
    assert edited["version"] == 2
    assert edited["title"] == "山雾茶铺：六镜一季新茶"
    assert edited["edits"][-1]["version"] == 2
    assert "山雾茶铺：六镜一季新茶" in edited["storyboard"]


def test_apply_edits_rejects_unknown_key(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(monkeypatch, stub, tmp_path)
    record = run_report(case, store)
    with pytest.raises(EditRejectedError, match="unknown edit keys"):
        apply_edits(store, record["report_id"], {"hero": "x"})
    with pytest.raises(EditRejectedError, match="unknown shot"):
        apply_edits(store, record["report_id"], {"shots": {"S-99": {"subtitle": "x"}}})


def test_apply_edits_breaking_gate_is_rejected(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(monkeypatch, stub, tmp_path)
    record = run_report(case, store)
    with pytest.raises(EditRejectedError) as excinfo:
        apply_edits(store, record["report_id"], {"title": "最好的茶"})
    assert excinfo.value.gates
    with pytest.raises(EditRejectedError):
        apply_edits(
            store,
            record["report_id"],
            {"shots": {"S-02": {"voiceover": "这一批只做四百斤。"}}},
        )
    assert store.get(record["report_id"])["version"] == 1


def test_confirm_then_locked(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(monkeypatch, stub, tmp_path)
    record = run_report(case, store)
    confirmed = confirm_report(store, record["report_id"])
    assert confirmed["status"] == "confirmed"
    repeat = confirm_report(store, record["report_id"])
    assert repeat["status"] == "confirmed"
    assert repeat["final_sha256"] == confirmed["final_sha256"]
    with pytest.raises(AlreadyConfirmedError):
        apply_edits(store, record["report_id"], {"title": "改个标题再说"})


def test_confirm_detects_tamper(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(monkeypatch, stub, tmp_path)
    record = run_report(case, store)
    store.conn.execute(
        "UPDATE storyboard_sheets SET storyboard = ? WHERE report_id = ?",
        (record["storyboard"] + "\n篡改", record["report_id"]),
    )
    store.conn.commit()
    with pytest.raises(TamperError):
        confirm_report(store, record["report_id"])


def test_cli_run_and_export(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(monkeypatch, stub, tmp_path)
    db = tmp_path / "cli.sqlite3"
    monkeypatch.setenv("STORYBOARD_SCRIPT_DB", str(db))
    result = runner.invoke(app, ["run", "--input", str(SAMPLE_PATH)])
    assert result.exit_code == 0, result.output
    report_id = result.output.strip().splitlines()[-1].strip()
    assert report_id.startswith("SB-")
    export = runner.invoke(
        app,
        [
            "export",
            "--report-id",
            report_id,
            "--format",
            "md",
            "--out",
            str(tmp_path / "board.md"),
        ],
    )
    assert export.exit_code == 0, export.output
    assert (tmp_path / "board.md").read_text(encoding="utf-8").startswith("# 分镜脚本")
    voice = runner.invoke(
        app,
        [
            "export",
            "--report-id",
            report_id,
            "--format",
            "txt",
            "--out",
            str(tmp_path / "voice.txt"),
        ],
    )
    assert voice.exit_code == 0, voice.output
    assert "口播稿" in voice.output


def test_cli_run_rejects_bad_input(tmp_path, monkeypatch) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"case_id": "x"}), encoding="utf-8")
    result = runner.invoke(app, ["run", "--input", str(bad)])
    assert result.exit_code == 2


def test_web_report_flow(case, stub, monkeypatch, tmp_path) -> None:
    _configure(monkeypatch, stub, tmp_path)
    monkeypatch.setenv("STORYBOARD_SCRIPT_DB", str(tmp_path / "web.sqlite3"))
    created = client.post("/reports", json=case)
    assert created.status_code == 200, created.text
    report_id = created.json()["report_id"]
    detail = client.get(f"/reports/{report_id}")
    assert detail.status_code == 200
    assert detail.json()["shot_count"] == 6
    sheet = client.get(f"/sheet?report_id={report_id}")
    assert sheet.status_code == 200
    assert "## 3 分镜表" in sheet.text
    voice = client.get(f"/voiceover?report_id={report_id}")
    assert "口播：" in voice.text
    missing = client.get("/reports/SB-NOPE")
    assert missing.status_code == 404


def test_web_rejects_invalid_case(case, monkeypatch) -> None:
    case["facts"]["script"] = "只有一行"
    response = client.post("/reports", json=case)
    assert response.status_code == 422
    assert "3" in response.json()["detail"]


def test_store_reopen_keeps_record(case, stub, store, monkeypatch, tmp_path) -> None:
    _configure(monkeypatch, stub, tmp_path)
    record = run_report(case, store)
    store.close()
    reopened = Store(tmp_path / "storyboard.sqlite3")
    try:
        assert reopened.get(record["report_id"])["proof"] == record["proof"]
    finally:
        reopened.close()

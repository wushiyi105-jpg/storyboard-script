"""Contract tests for storyboard_script stage B."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from storyboard_script.domain.engine import CaseValidationError, build_draft, canonical_digest
from storyboard_script.domain.facts import FactsError, compute_facts
from storyboard_script.iface.cli import app
from storyboard_script.iface.web import app as web_app
from tests.conftest import SAMPLE_PATH

runner = CliRunner()
client = TestClient(web_app)


def test_sample_is_synthetic_and_complete(case: dict) -> None:
    assert case["case_id"] == "storyboard-script-synthetic-001"
    assert case["facts"]["synthetic"] is True
    assert len(case["sources"]) == 3
    assert case["facts"]["must_keep"] == ["400 斤", "7 天"]


def test_draft_reports_hard_facts(case: dict) -> None:
    draft = build_draft(case)
    assert draft["status"] == "model_pending"
    assert draft["artifact_kind"] == "分镜表与口播稿"
    assert draft["hard_fact_summary"]["line_count"] == 6
    assert draft["hard_fact_summary"]["total_chars"] == 93
    assert draft["hard_fact_summary"]["verdict"] == "on_target"
    assert len(draft["input_sha256"]) == 64
    assert len(draft["lines"]) == 6


def test_missing_sources_is_rejected(case: dict) -> None:
    case["sources"] = []
    try:
        build_draft(case)
    except CaseValidationError as exc:
        assert "sources" in str(exc)
    else:
        raise AssertionError("empty sources must be rejected")


def test_missing_script_is_rejected(case: dict) -> None:
    case["facts"]["script"] = "   "
    try:
        build_draft(case)
    except CaseValidationError as exc:
        assert "script" in str(exc)
    else:
        raise AssertionError("blank script must be rejected")


def test_digest_is_stable_and_sensitive(case: dict) -> None:
    first = canonical_digest(case)
    assert first == canonical_digest(case)
    case["facts"]["target_seconds"] = 30
    assert canonical_digest(case) != first


def test_cli_writes_draft(tmp_path: Path) -> None:
    out = tmp_path / "draft.json"
    result = runner.invoke(app, ["intake", "--input", str(SAMPLE_PATH), "--out", str(out)])
    assert result.exit_code == 0, result.output
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["status"] == "model_pending"
    assert payload["hard_fact_summary"]["total_seconds"] == 22.2


def test_cli_rejects_bad_case(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"case_id": "x"}), encoding="utf-8")
    out = tmp_path / "draft.json"
    result = runner.invoke(app, ["intake", "--input", str(bad), "--out", str(out)])
    assert result.exit_code == 2


def test_web_intake_rejects_empty_sources(case: dict) -> None:
    case["sources"] = []
    response = client.post("/intake", json=case)
    assert response.status_code == 422
    assert "sources" in response.json()["detail"]


def test_web_healthz_is_ok() -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_facts_reject_too_few_lines(case: dict) -> None:
    case["facts"]["script"] = "只有一行脚本"
    try:
        compute_facts(case)
    except FactsError as exc:
        assert "3" in str(exc)
    else:
        raise AssertionError("one-line script must be rejected")

"""Storyboard pipeline: facts, runtime model, gates, storage and evidence."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from storyboard_script.domain import spec
from storyboard_script.domain.ai_settings import apply_env
from storyboard_script.domain.facts import (
    FactsError,
    compute_facts,
    draft_text,
    sha256_text,
    trace_text,
)
from storyboard_script.domain.gate import GateFailure, run_gates
from storyboard_script.domain.model import (
    HttpTransport,
    ModelOutputError,
    build_messages,
    parse_output,
)
from storyboard_script.domain.render import render_storyboard, render_voiceover
from storyboard_script.domain.store import Store

REQUIRED_FIELDS = ("case_id", "title", "context", "facts", "sources")
ARTIFACT_KIND = spec.ARTIFACT_KIND
MODEL_TASK = spec.MODEL_TASK
ENV_EVIDENCE = "STORYBOARD_SCRIPT_SYNTHETIC_EVIDENCE"
EDITABLE_FIELDS = (
    "shot_type",
    "camera_move",
    "pace",
    "transition",
    "visual",
    "subtitle",
    "performance_note",
    "sfx_note",
    "voiceover",
)
FACT_KEYS = (
    "line_count",
    "total_chars",
    "total_seconds",
    "target_seconds",
    "tolerance_seconds",
    "tolerance_ratio",
    "speech_rate",
    "verdict",
    "verdict_label",
    "script_flat",
    "counts",
    "anchors",
    "lines",
    "sources",
    "must_keep",
    "allowed_numbers",
    "channel",
    "aspect",
    "tone",
)


class CaseValidationError(ValueError):
    """Raised when an input case misses required facts or sources."""


class EditRejectedError(ValueError):
    """Raised when an edit targets an unknown key or breaks a gate."""

    def __init__(self, message: str, gates: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.gates = gates or []


class AlreadyConfirmedError(RuntimeError):
    """Raised when a confirmed sheet is edited again."""


class TamperError(RuntimeError):
    """Raised when the stored storyboard no longer matches its proof hash."""


def load_case(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise CaseValidationError("case root must be a JSON object")
    return data


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CaseValidationError(f"{field} must be a non-empty string")
    return value.strip()


def validate_case(case: dict[str, Any]) -> None:
    for field in REQUIRED_FIELDS:
        if field not in case:
            raise CaseValidationError(f"missing field: {field}")
    for field in ("case_id", "title", "context"):
        _text(case[field], field)
    facts = case["facts"]
    if not isinstance(facts, dict) or not facts:
        raise CaseValidationError("facts must be a non-empty object")
    for field in ("script", "channel", "tone"):
        _text(facts.get(field), f"facts.{field}")
    if not isinstance(facts.get("target_seconds"), (int, float)):
        raise CaseValidationError("facts.target_seconds must be a number")
    sources = case["sources"]
    if not isinstance(sources, list) or not sources:
        raise CaseValidationError("sources must be a non-empty array")
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            raise CaseValidationError(f"sources[{index}] must be an object")
        _text(source.get("name"), f"sources[{index}].name")
        _text(source.get("version"), f"sources[{index}].version")


def canonical_digest(case: dict[str, Any]) -> str:
    payload = json.dumps(case, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_draft(case: dict[str, Any]) -> dict[str, Any]:
    validate_case(case)
    try:
        facts = compute_facts(case)
    except FactsError as exc:
        raise CaseValidationError(str(exc)) from exc
    return {
        "schema_version": spec.SCHEMA_VERSION,
        "case_id": case["case_id"].strip(),
        "status": "model_pending",
        "stage": "bootstrap",
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "input_sha256": canonical_digest(case),
        "hard_fact_summary": {
            "line_count": facts["line_count"],
            "total_chars": facts["total_chars"],
            "total_seconds": facts["total_seconds"],
            "target_seconds": facts["target_seconds"],
            "verdict": facts["verdict"],
            "numbers": facts["counts"]["numbers"],
            "source_count": len(facts["sources"]),
        },
        "lines": [
            {"shot_id": row["shot_id"], "chars": row["chars"], "seconds": row["seconds"]}
            for row in facts["lines"]
        ],
        "anchors": facts["anchors"],
        "source_refs": [{"id": item["id"], "name": item["name"]} for item in facts["sources"]],
        "notice": (
            "阶段 A 只做输入校验与硬事实测算；正式分镜必须由运行时模型生成、"
            "经 22 项门禁校验后才可确认保存。"
        ),
    }


def _report_id(case: dict[str, Any], facts: dict[str, Any]) -> str:
    seed = canonical_digest(case) + ":" + sha256_text(draft_text(facts))
    return spec.REPORT_PREFIX + sha256_text(seed)[:12].upper()


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _store_facts(facts: dict[str, Any]) -> dict[str, Any]:
    stored = {key: facts[key] for key in FACT_KEYS}
    stored["case_id"] = facts.get("case_id", "")
    stored["draft_sha256"] = sha256_text(trace_text(facts))
    return stored


def _write_evidence(record: dict[str, Any]) -> None:
    target = os.environ.get(ENV_EVIDENCE, "").strip()
    if not target:
        return
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "report_id": record["report_id"],
        "case_id": record["case_id"],
        "http_requests": 1,
        "policy": spec.POLICY_VERSION,
        "counts": record["facts"]["counts"],
        "shots": record["shot_count"],
        "verdict": record["verdict"],
        "total_seconds": record["total_seconds"],
        "target_seconds": record["facts"]["target_seconds"],
        "tolerance_seconds": record["facts"]["tolerance_seconds"],
        "anchors": record["facts"]["anchors"],
        "gates": {
            "passed": sum(1 for item in record["gates"] if item["passed"]),
            "total": len(record["gates"]),
        },
        "bytes": {
            "storyboard": len(record["storyboard"].encode("utf-8")),
            "voiceover": len(record["voiceover"].encode("utf-8")),
        },
        "digests": {
            "input_sha256": record["input_sha256"],
            "draft_sha256": record["facts"]["draft_sha256"],
            "storyboard_sha256": record["proof"],
            "voiceover_sha256": sha256_text(record["voiceover"]),
        },
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_report(
    case: dict[str, Any],
    store: Store,
    transport: Any | None = None,
) -> dict[str, Any]:
    validate_case(case)
    try:
        facts = compute_facts(case)
    except FactsError as exc:
        raise CaseValidationError(str(exc)) from exc
    if transport is None:
        apply_env()
        transport = HttpTransport()
    content = transport.complete(build_messages(facts))
    output = parse_output(content)
    report_id = _report_id(case, facts)
    storyboard = render_storyboard(facts, output, [], report_id)
    gates = run_gates(facts, output, storyboard)
    if not all(item["passed"] for item in gates):
        raise GateFailure(gates)
    storyboard = render_storyboard(facts, output, gates, report_id)
    voiceover = render_voiceover(facts, output)
    record = {
        "report_id": report_id,
        "case_id": case["case_id"].strip(),
        "title": output["title"].strip(),
        "input_sha256": canonical_digest(case),
        "version": 1,
        "status": "draft",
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
        "updated_at": _now(),
    }
    store.save(record)
    _write_evidence(record)
    return record


def _rebuild(
    record: dict[str, Any],
    output: dict[str, Any],
    facts: dict[str, Any],
    note: str,
) -> dict[str, Any]:
    storyboard = render_storyboard(facts, output, [], record["report_id"])
    gates = run_gates(facts, output, storyboard)
    failed = [item for item in gates if not item["passed"]]
    if failed:
        raise EditRejectedError(
            "edit breaks gates: " + ", ".join(item["gate"] for item in failed), gates
        )
    storyboard = render_storyboard(facts, output, gates, record["report_id"])
    voiceover = render_voiceover(facts, output)
    record.update(
        {
            "title": output["title"].strip(),
            "version": record["version"] + 1,
            "payload": output,
            "gates": gates,
            "storyboard": storyboard,
            "voiceover": voiceover,
            "proof": sha256_text(storyboard),
            "total_seconds": float(output["total_seconds"]),
            "verdict": output["pacing"],
            "updated_at": _now(),
        }
    )
    record["edits"].append({"version": record["version"], "note": note})
    return record


def apply_edits(store: Store, report_id: str, edits: dict[str, Any]) -> dict[str, Any]:
    record = store.get(report_id)
    if record is None:
        raise KeyError(report_id)
    if record["status"] == "confirmed":
        raise AlreadyConfirmedError("confirmed sheets are locked")
    if not isinstance(edits, dict) or not edits:
        raise EditRejectedError("edits must be a non-empty object")
    unknown = [key for key in edits if key not in ("title", "summary", "shots")]
    if unknown:
        raise EditRejectedError("unknown edit keys: " + ", ".join(unknown))
    output = json.loads(json.dumps(record["payload"]))
    if "title" in edits:
        if not isinstance(edits["title"], str):
            raise EditRejectedError("title must be a string")
        output["title"] = edits["title"].strip()
    if "summary" in edits:
        if not isinstance(edits["summary"], str):
            raise EditRejectedError("summary must be a string")
        output["summary"] = edits["summary"].strip()
    shot_edits = edits.get("shots", {})
    if shot_edits:
        if not isinstance(shot_edits, dict):
            raise EditRejectedError("shots edits must be an object keyed by shot id")
        by_id = {shot["shot_id"]: shot for shot in output["shots"]}
        for shot_id, patch in shot_edits.items():
            if shot_id not in by_id:
                raise EditRejectedError(f"unknown shot: {shot_id}")
            if not isinstance(patch, dict):
                raise EditRejectedError(f"shot patch for {shot_id} must be an object")
            for field, value in patch.items():
                if field not in EDITABLE_FIELDS:
                    raise EditRejectedError(f"field not editable: {field}")
                if not isinstance(value, str):
                    raise EditRejectedError(f"{shot_id}.{field} must be a string")
                by_id[shot_id][field] = value.strip()
    record = _rebuild(record, output, record["facts"], "手动改稿")
    store.save(record)
    return record


def confirm_report(store: Store, report_id: str) -> dict[str, Any]:
    record = store.get(report_id)
    if record is None:
        raise KeyError(report_id)
    if record["status"] == "confirmed":
        raise AlreadyConfirmedError("sheet already confirmed")
    if sha256_text(record["storyboard"]) != record["proof"]:
        raise TamperError("storyboard was modified outside the pipeline")
    failed = [item for item in record["gates"] if not item["passed"]]
    if failed or len(record["gates"]) != len(spec.CHECK_LABELS):
        raise GateFailure(record["gates"])
    if record["shot_count"] != record["facts"]["line_count"]:
        raise GateFailure(record["gates"])
    record["status"] = "confirmed"
    record["updated_at"] = _now()
    store.save(record)
    return record


__all__ = [
    "ARTIFACT_KIND",
    "AlreadyConfirmedError",
    "CaseValidationError",
    "EditRejectedError",
    "MODEL_TASK",
    "ModelOutputError",
    "TamperError",
    "apply_edits",
    "build_draft",
    "canonical_digest",
    "confirm_report",
    "load_case",
    "run_report",
    "validate_case",
]

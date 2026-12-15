"""Storyboard pipeline: facts, runtime model, gates, storage and evidence."""

from __future__ import annotations

import copy
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from storyboard_script.domain import spec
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
    """Raised when stored provenance no longer matches its source evidence."""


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


def _digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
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


def _facts_for_case(case: dict[str, Any]) -> dict[str, Any]:
    try:
        facts = compute_facts(case)
    except FactsError as exc:
        raise CaseValidationError(str(exc)) from exc
    facts["case_id"] = case["case_id"].strip()
    return facts


def _report_id(case: dict[str, Any], facts: dict[str, Any], stage: str = "base") -> str:
    seed = canonical_digest(case) + ":" + sha256_text(draft_text(facts)) + ":" + stage
    return spec.REPORT_PREFIX + sha256_text(seed)[:12].upper()


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _store_facts(facts: dict[str, Any]) -> dict[str, Any]:
    stored = {key: facts[key] for key in FACT_KEYS}
    stored["case_id"] = facts.get("case_id", "")
    stored["draft_sha256"] = sha256_text(trace_text(facts))
    return stored


def _model_meta(transport: Any, stage: str) -> dict[str, Any]:
    return {
        "stage": stage,
        "transport": type(transport).__name__,
        "base_url": getattr(transport, "base_url", ""),
        "model": getattr(transport, "model", ""),
        "key_sent": bool(getattr(transport, "api_key", "")),
    }


def _edit_log_digest(edit_log: list[dict[str, Any]]) -> str:
    return _digest(edit_log)


def _compute_digests(record: dict[str, Any]) -> dict[str, str]:
    return {
        "case_sha256": _digest(record["case"]),
        "input_sha256": record["input_sha256"],
        "draft_sha256": _digest(record["draft"]),
        "original_output_sha256": _digest(record["original_output"]),
        "model_output_sha256": _digest(record["model_output"]),
        "payload_sha256": _digest(record["payload"]),
        "gates_sha256": _digest(record["gates"]),
        "storyboard_sha256": sha256_text(record["storyboard"]),
        "voiceover_sha256": sha256_text(record["voiceover"]),
        "plan_sha256": record.get("plan_sha256", ""),
        "edit_log_sha256": _edit_log_digest(record.get("edit_log", [])),
    }


def _final_sha(record: dict[str, Any], digests: dict[str, str] | None = None) -> str:
    bundle = digests if digests is not None else _compute_digests(record)
    payload = {
        "report_id": record["report_id"],
        "case_id": record["case_id"],
        "input_sha256": record["input_sha256"],
        "version": record["version"],
        "stage": record["stage"],
        "edited": bool(record["edited"]),
        "render_status": record["render_status"],
        "digests": bundle,
    }
    return _digest(payload)


def _seal(record: dict[str, Any]) -> dict[str, Any]:
    digests = _compute_digests(record)
    record["digests"] = dict(digests)
    record["final_sha256"] = _final_sha(record, digests)
    record["digests"]["final_sha256"] = record["final_sha256"]
    return record


def _write_evidence(record: dict[str, Any]) -> None:
    target = os.environ.get(ENV_EVIDENCE, "").strip()
    if not target:
        return
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "report_id": record["report_id"],
        "case_id": record["case_id"],
        "stage": record["stage"],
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
        "digests": dict(record["digests"]),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _build_record(
    case: dict[str, Any],
    facts: dict[str, Any],
    draft: dict[str, Any],
    output: dict[str, Any],
    gates: list[dict[str, Any]],
    storyboard: str,
    voiceover: str,
    *,
    stage: str,
    status: str,
    transport: Any,
    agent_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    plan_payload = agent_plan or {}
    plan_sha = _digest(plan_payload) if plan_payload else ""
    record: dict[str, Any] = {
        "report_id": _report_id(case, facts, stage),
        "case_id": case["case_id"].strip(),
        "title": output["title"].strip(),
        "input_sha256": canonical_digest(case),
        "version": 1,
        "status": status,
        "shot_count": len(output["shots"]),
        "total_seconds": float(output["total_seconds"]),
        "verdict": output["pacing"],
        "payload": copy.deepcopy(output),
        "facts": _store_facts(facts),
        "gates": copy.deepcopy(gates),
        "storyboard": storyboard,
        "voiceover": voiceover,
        "proof": sha256_text(storyboard),
        "edits": [],
        "agent_plan": plan_payload,
        "plan_sha256": plan_sha,
        "final_sha256": "",
        "case": copy.deepcopy(case),
        "draft": copy.deepcopy(draft),
        "original_output": copy.deepcopy(output),
        "model_output": copy.deepcopy(output),
        "digests": {},
        "stage": stage,
        "render_status": status,
        "edited": False,
        "edit_log": [],
        "model_meta": _model_meta(transport, stage),
        "updated_at": _now(),
    }
    return _seal(record)


def run_report(
    case: dict[str, Any],
    store: Store,
    transport: Any | None = None,
) -> dict[str, Any]:
    validate_case(case)
    facts = _facts_for_case(case)
    draft = build_draft(case)
    if transport is None:
        transport = HttpTransport()
    content = transport.complete(build_messages(facts))
    output = parse_output(content)
    report_id = _report_id(case, facts, "base")
    storyboard = render_storyboard(facts, output, [], report_id)
    gates = run_gates(facts, output, storyboard)
    if not all(item["passed"] for item in gates):
        raise GateFailure(gates)
    storyboard = render_storyboard(facts, output, gates, report_id)
    voiceover = render_voiceover(facts, output)
    record = _build_record(
        case,
        facts,
        draft,
        output,
        gates,
        storyboard,
        voiceover,
        stage="base",
        status="draft",
        transport=transport,
    )
    store.save(record)
    _write_evidence(record)
    return record


def _patch_output(
    output: dict[str, Any], edits: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not isinstance(edits, dict) or not edits:
        raise EditRejectedError("edits must be a non-empty object")
    unknown = [key for key in edits if key not in ("title", "summary", "shots")]
    if unknown:
        raise EditRejectedError("unknown edit keys: " + ", ".join(unknown))
    before = copy.deepcopy(output)
    changes: list[dict[str, Any]] = []
    if "title" in edits:
        if not isinstance(edits["title"], str):
            raise EditRejectedError("title must be a string")
        old = output["title"]
        output["title"] = edits["title"].strip()
        changes.append({"path": "title", "before": old, "after": output["title"]})
    if "summary" in edits:
        if not isinstance(edits["summary"], str):
            raise EditRejectedError("summary must be a string")
        old = output["summary"]
        output["summary"] = edits["summary"].strip()
        changes.append({"path": "summary", "before": old, "after": output["summary"]})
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
                old = by_id[shot_id][field]
                by_id[shot_id][field] = value.strip()
                changes.append(
                    {
                        "path": f"shots.{shot_id}.{field}",
                        "before": old,
                        "after": by_id[shot_id][field],
                    }
                )
    if not changes:
        raise EditRejectedError("edits did not change any value")
    if before == output:
        raise EditRejectedError("edits did not change any value")
    return output, changes


def _apply_changes(output: dict[str, Any], changes: list[dict[str, Any]]) -> dict[str, Any]:
    result = copy.deepcopy(output)
    by_id = {shot["shot_id"]: shot for shot in result["shots"]}
    for change in changes:
        path = change["path"]
        after = change["after"]
        if path == "title":
            result["title"] = after
        elif path == "summary":
            result["summary"] = after
        elif path.startswith("shots."):
            parts = path.split(".")
            if len(parts) != 3 or parts[1] not in by_id or parts[2] not in EDITABLE_FIELDS:
                raise TamperError(f"invalid edit log path: {path}")
            by_id[parts[1]][parts[2]] = after
        else:
            raise TamperError(f"invalid edit log path: {path}")
    return result


def _replay_edit_log(original: dict[str, Any], edit_log: list[dict[str, Any]]) -> dict[str, Any]:
    current = copy.deepcopy(original)
    for expected, entry in enumerate(edit_log, start=2):
        if not isinstance(entry, dict):
            raise TamperError("edit log entries must be objects")
        if entry.get("version") != expected:
            raise TamperError("edit log versions must be consecutive")
        changes = entry.get("changes")
        if not isinstance(changes, list) or not changes:
            raise TamperError("edit log entry lacks field changes")
        if _digest(current) != entry.get("before_sha256"):
            raise TamperError("edit log before snapshot does not match")
        try:
            replayed, fresh = _patch_output(current, entry.get("edits", {}))
        except EditRejectedError as exc:
            raise TamperError(f"edit log cannot be replayed: {exc}") from exc
        if fresh != changes:
            raise TamperError("edit log field changes do not match the applied edits")
        if _digest(replayed) != entry.get("after_sha256"):
            raise TamperError("edit log after snapshot does not match")
        current = replayed
    return current


def _validate_stored(record: dict[str, Any]) -> dict[str, Any]:
    case = record.get("case") or {}
    if not isinstance(case, dict) or not case:
        raise TamperError("stored case is missing")
    try:
        validate_case(case)
    except CaseValidationError as exc:
        raise TamperError(f"stored case is invalid: {exc}") from exc
    facts = _facts_for_case(case)
    draft = build_draft(case)
    if canonical_digest(case) != record["input_sha256"]:
        raise TamperError("input digest does not match the stored case")
    if record.get("draft") != draft:
        raise TamperError("stored draft does not match the source case")
    if record.get("facts") != _store_facts(facts):
        raise TamperError("stored facts do not match the source case")
    if record["case_id"] != case["case_id"].strip():
        raise TamperError("case id does not match the source case")
    if record["stage"] not in {"base", "agent"}:
        raise TamperError("unknown stage")
    if record["stage"] == "base":
        if record.get("agent_plan") not in ({}, None) or record.get("plan_sha256"):
            raise TamperError("base stage cannot carry an agent plan")
    else:
        from storyboard_script.domain.plan import validate_plan

        if _digest(record.get("agent_plan")) != record.get("plan_sha256"):
            raise TamperError("plan digest does not match the stored plan")
        validate_plan(
            facts, case.get("sources", []), record.get("agent_plan"), record["model_output"]
        )
    if record["original_output"] != record["model_output"]:
        raise TamperError("original and model outputs differ")
    edit_log = record.get("edit_log", [])
    if not isinstance(edit_log, list):
        raise TamperError("edit log must be an array")
    if record.get("edited"):
        output = _replay_edit_log(record["original_output"], edit_log)
        if output != record["payload"]:
            raise TamperError("edited payload does not match the edit log")
        if not edit_log:
            raise TamperError("edited record carries an empty edit log")
    else:
        if edit_log:
            raise TamperError("unedited record carries an edit log")
        output = record["model_output"]
        if record["payload"] != output:
            raise TamperError("payload does not match the model output")
    report_id = _report_id(case, facts, record["stage"])
    if report_id != record["report_id"]:
        raise TamperError("report id does not match the source case and stage")
    storyboard = render_storyboard(facts, output, [], report_id)
    gates = run_gates(facts, output, storyboard)
    if gates != record["gates"]:
        raise TamperError("gates do not match a fresh evaluation")
    if not all(item["passed"] for item in gates) or len(gates) != len(spec.CHECK_LABELS):
        raise TamperError("stored gates are not the complete passing set")
    storyboard = render_storyboard(facts, output, gates, report_id)
    voiceover = render_voiceover(facts, output)
    if storyboard != record["storyboard"]:
        raise TamperError("stored storyboard does not match a fresh render")
    if voiceover != record["voiceover"]:
        raise TamperError("stored voiceover does not match a fresh render")
    if record["proof"] != sha256_text(storyboard):
        raise TamperError("proof does not match the fresh storyboard")
    if record["title"] != output["title"].strip():
        raise TamperError("title does not match payload")
    if record["shot_count"] != len(output["shots"]):
        raise TamperError("shot count does not match payload")
    if abs(record["total_seconds"] - float(output["total_seconds"])) > 0.001:
        raise TamperError("total seconds do not match payload")
    if record["verdict"] != output["pacing"]:
        raise TamperError("verdict does not match payload")
    computed = _compute_digests(record)
    stored_digests = record.get("digests") or {}
    if {k: v for k, v in stored_digests.items() if k != "final_sha256"} != computed:
        raise TamperError("digests do not match the stored record")
    if stored_digests.get("final_sha256") != _final_sha(record, computed):
        raise TamperError("final digest does not match the stored record")
    return facts


def apply_edits(store: Store, report_id: str, edits: dict[str, Any]) -> dict[str, Any]:
    existing = store.get(report_id)
    if existing is None:
        raise KeyError(report_id)
    facts = _validate_stored(existing)
    if existing["status"] == "confirmed":
        raise AlreadyConfirmedError("confirmed sheets are locked")
    before = copy.deepcopy(existing["payload"])
    output, changes = _patch_output(copy.deepcopy(before), edits)
    storyboard = render_storyboard(facts, output, [], report_id)
    gates = run_gates(facts, output, storyboard)
    failed = [item for item in gates if not item["passed"]]
    if failed:
        raise EditRejectedError(
            "edit breaks gates: " + ", ".join(item["gate"] for item in failed), gates
        )
    storyboard = render_storyboard(facts, output, gates, report_id)
    voiceover = render_voiceover(facts, output)
    record = copy.deepcopy(existing)
    record.update(
        {
            "title": output["title"].strip(),
            "version": existing["version"] + 1,
            "shot_count": len(output["shots"]),
            "total_seconds": float(output["total_seconds"]),
            "verdict": output["pacing"],
            "payload": output,
            "gates": gates,
            "storyboard": storyboard,
            "voiceover": voiceover,
            "proof": sha256_text(storyboard),
            "edited": True,
            "render_status": "edited",
            "updated_at": _now(),
        }
    )
    record["edit_log"].append(
        {
            "version": record["version"],
            "note": "手动改稿",
            "edits": copy.deepcopy(edits),
            "changes": changes,
            "before_sha256": _digest(before),
            "after_sha256": _digest(output),
        }
    )
    record["edits"].append({"version": record["version"], "note": "手动改稿"})
    _seal(record)
    store.save(record)
    return record


def confirm_report(store: Store, report_id: str) -> dict[str, Any]:
    record = store.get(report_id)
    if record is None:
        raise KeyError(report_id)
    _validate_stored(record)
    if record["status"] == "confirmed":
        return record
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
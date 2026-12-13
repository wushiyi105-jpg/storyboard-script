"""CI evidence: one synthetic HTTP run, gate checks and failure modes."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from storyboard_script.domain.agent import (  # noqa: E402
    ENV_AGENT_EVIDENCE,
    confirm_agent,
    run_agent_report,
)
from storyboard_script.domain.engine import run_report  # noqa: E402
from storyboard_script.domain.facts import compute_facts  # noqa: E402
from storyboard_script.domain.gate import GateFailure  # noqa: E402
from storyboard_script.domain.model import ModelConfigError  # noqa: E402
from storyboard_script.domain.store import Store  # noqa: E402
from tests.fixture_model import StubModel, build_output  # noqa: E402

BUILD = ROOT / "build"
BUILD.mkdir(exist_ok=True)
CASE = json.loads((ROOT / "examples" / "storyboard-script-case.json").read_text(encoding="utf-8"))


def configure(stub: StubModel, db_name: str, evidence: Path) -> None:
    os.environ["STORYBOARD_SCRIPT_MODEL_BASE_URL"] = stub.base_url
    os.environ["STORYBOARD_SCRIPT_MODEL_API_KEY"] = "synthetic-key"
    os.environ["STORYBOARD_SCRIPT_MODEL_NAME"] = "synthetic-model"
    os.environ["STORYBOARD_SCRIPT_MODEL_TIMEOUT"] = "5"
    os.environ["STORYBOARD_SCRIPT_DB"] = str(BUILD / db_name)
    os.environ["STORYBOARD_SCRIPT_SYNTHETIC_EVIDENCE"] = str(evidence)


class PlanDecider:
    """Deterministic synthetic planner matching the real tool-or-final protocol."""

    def __init__(self, output: dict) -> None:
        self.output = output
        self.requests_made = 0

    def __call__(self, context: dict, trace: list) -> dict:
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


def main() -> int:
    facts = compute_facts(CASE)
    evidence_path = BUILD / "synthetic-http-evidence.json"
    with StubModel() as stub:
        configure(stub, "ci.sqlite3", evidence_path)
        first = Store(BUILD / "ci.sqlite3")
        try:
            record = run_report(CASE, first)
        finally:
            first.close()
        (BUILD / "board.md").write_text(record["storyboard"], encoding="utf-8")
        (BUILD / "voiceover.txt").write_text(record["voiceover"], encoding="utf-8")

        second_store = Store(BUILD / "ci-repeat.sqlite3")
        try:
            repeat = run_report(CASE, second_store)
        finally:
            second_store.close()
        if repeat["report_id"] != record["report_id"] or repeat["proof"] != record["proof"]:
            raise SystemExit("determinism broken: report_id or proof changed")

        tampered = json.loads(json.dumps(build_output(facts), ensure_ascii=False))
        tampered["shots"][0]["duration_seconds"] = 9.9
        stub.raw_content = json.dumps(tampered, ensure_ascii=False)
        gate_error = ""
        try:
            broken = Store(BUILD / "ci-broken.sqlite3")
            try:
                run_report(CASE, broken)
            finally:
                broken.close()
        except GateFailure as exc:
            gate_error = str(exc)
        if "G3-1" not in gate_error:
            raise SystemExit(f"tampered duration was not gated: {gate_error}")
        stub.raw_content = None

        for key in ("BASE_URL", "API_KEY", "MODEL"):
            os.environ.pop(f"STORYBOARD_SCRIPT_MODEL_{key}", None)
        try:
            missing = Store(BUILD / "ci-missing.sqlite3")
            try:
                run_report(CASE, missing)
            finally:
                missing.close()
        except ModelConfigError:
            pass
        else:
            raise SystemExit("missing model configuration did not fail")

    payload = json.loads(evidence_path.read_text(encoding="utf-8"))
    summary = {
        "report_id": payload["report_id"],
        "shots": payload["shots"],
        "lines": facts["line_count"],
        "chars": facts["total_chars"],
        "total_seconds": facts["total_seconds"],
        "verdict": facts["verdict"],
        "gates": payload["gates"],
        "bytes": payload["bytes"],
        "http_requests": payload["http_requests"],
        "storyboard_sha256": payload["digests"]["storyboard_sha256"],
        "voiceover_sha256": payload["digests"]["voiceover_sha256"],
        "deterministic": True,
        "gate_failure": gate_error,
        "missing_config": "ModelConfigError",
    }

    agent_target = BUILD / "agent-evidence.json"
    os.environ[ENV_AGENT_EVIDENCE] = str(agent_target)
    os.environ["STORYBOARD_SCRIPT_DB"] = str(BUILD / "ci-agent.sqlite3")
    agent_store = Store(BUILD / "ci-agent.sqlite3")
    try:
        agent_record = run_agent_report(CASE, agent_store, PlanDecider(build_output(facts)))
        confirmed = confirm_agent(agent_store, agent_record["report_id"])
    finally:
        agent_store.close()
    agent_payload = json.loads(agent_target.read_text(encoding="utf-8"))
    if confirmed["status"] != "confirmed":
        raise SystemExit("agent confirm did not reach confirmed")
    if agent_payload["gate_passed"] != 22 or agent_payload["tool_calls"] < 2:
        raise SystemExit("agent evidence did not prove 22 gates and two tools")
    summary["agent"] = {
        "report_id": agent_payload["review_id"],
        "status": confirmed["status"],
        "tool_calls": agent_payload["tool_calls"],
        "tools": agent_payload["tools"],
        "gates": {"passed": agent_payload["gate_passed"], "total": agent_payload["gate_checks"]},
        "plan_sha256": agent_payload["plan_sha256"],
        "final_sha256": agent_payload["final_sha256"],
        "trace_sha256": agent_payload["trace_sha256"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

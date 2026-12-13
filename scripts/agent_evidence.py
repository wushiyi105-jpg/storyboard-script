"""Agent evidence: two read-only tools, final storyboard, confirm replay."""

from __future__ import annotations

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from storyboard_script.domain.agent import (  # noqa: E402
    ENV_AGENT_EVIDENCE,
    confirm_agent,
    run_agent_report,
)
from storyboard_script.domain.facts import compute_facts  # noqa: E402
from storyboard_script.domain.store import Store  # noqa: E402
from tests.fixture_model import build_output, envelope  # noqa: E402

BUILD = ROOT / "build"
BUILD.mkdir(exist_ok=True)
CASE = json.loads((ROOT / "examples" / "storyboard-script-case.json").read_text(encoding="utf-8"))


class PlanServer:
    """Synthetic OpenAI-compatible endpoint returning a 3-step tool-or-final plan."""

    def __init__(self, output: dict) -> None:
        self.output = output
        self.requests = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                outer.requests += 1
                if outer.requests == 1:
                    content = {
                        "action": "tool",
                        "tool": "storyboard_overview",
                        "args": {},
                        "reason": "先核对行数与时长",
                    }
                elif outer.requests == 2:
                    content = {
                        "action": "tool",
                        "tool": "duration_detail",
                        "args": {"shot_id": "S-01"},
                        "reason": "核对首镜秒数",
                    }
                else:
                    content = {
                        "action": "final",
                        "output": outer.output,
                        "reason": "事实已核对，可以定稿",
                    }
                data = json.dumps(envelope(content), ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_: object) -> None:
                return None

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def __enter__(self) -> PlanServer:
        self.thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.server.shutdown()
        self.server.server_close()


def main() -> int:
    facts = compute_facts(CASE)
    evidence = BUILD / "agent-evidence.json"
    os.environ[ENV_AGENT_EVIDENCE] = str(evidence)
    os.environ["STORYBOARD_SCRIPT_DB"] = str(BUILD / "agent.sqlite3")
    store = Store(BUILD / "agent.sqlite3")
    try:
        with PlanServer(build_output(facts)) as plan:
            os.environ["STORYBOARD_SCRIPT_MODEL_BASE_URL"] = plan.base_url
            os.environ["STORYBOARD_SCRIPT_MODEL_API_KEY"] = "synthetic-key"
            os.environ["STORYBOARD_SCRIPT_MODEL_NAME"] = "synthetic-model"
            record = run_agent_report(CASE, store)
        confirmed = confirm_agent(store, record["report_id"])
    finally:
        store.close()
    payload = json.loads(evidence.read_text(encoding="utf-8"))
    summary = {
        "review_id": payload["review_id"],
        "status": confirmed["status"],
        "tool_calls": payload["tool_calls"],
        "tools": payload["tools"],
        "step_count": payload["step_count"],
        "http_requests": record["agent_plan"]["requests_made"],
        "gates": {"passed": payload["gate_passed"], "total": payload["gate_checks"]},
        "plan_sha256": payload["plan_sha256"],
        "final_sha256": payload["final_sha256"],
        "trace_sha256": payload["trace_sha256"],
        "shot_count": payload["shot_count"],
        "total_seconds": payload["total_seconds"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

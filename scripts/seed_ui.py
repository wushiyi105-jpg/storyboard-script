"""Seed a local demo database for screenshots and manual UI checks."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from storyboard_script.domain.agent import run_agent_report  # noqa: E402
from storyboard_script.domain.ai_settings import save_settings  # noqa: E402
from storyboard_script.domain.facts import compute_facts  # noqa: E402
from storyboard_script.domain.store import Store  # noqa: E402
from tests.fixture_model import build_output  # noqa: E402


class DemoDecider:
    def __init__(self, output: dict) -> None:
        self.output = output
        self.requests_made = 0

    def __call__(self, context: dict, trace: list) -> dict:
        self.requests_made += 1
        if not trace:
            return {
                "action": "tool",
                "tool": "storyboard_overview",
                "args": {},
                "reason": "先核对全稿行数、总字数与时长判定",
            }
        if len(trace) == 1:
            return {
                "action": "tool",
                "tool": "shot_candidates",
                "args": {},
                "reason": "读取候选镜头序列，确定景别与运镜",
            }
        return {"action": "final", "output": self.output, "reason": "事实已核对，可以定稿"}


def main() -> int:
    db = ROOT / "build" / "ui-demo.sqlite3"
    os.environ["STORYBOARD_SCRIPT_DB"] = str(db)
    case = json.loads(
        (ROOT / "examples" / "storyboard-script-case.json").read_text(encoding="utf-8")
    )
    facts = compute_facts(case)
    output = build_output(facts)
    store = Store(db)
    try:
        record = run_agent_report(case, store, DemoDecider(output))
    finally:
        store.close()
    save_settings("https://api.example.com/v1", "demo-model", "sk-demo-1234")
    print(json.dumps({"db": str(db), "report_id": record["report_id"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

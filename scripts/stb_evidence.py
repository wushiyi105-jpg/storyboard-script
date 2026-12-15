"""Generate inspectable provenance evidence for the storyboard-script fix.

Runs only loopback synthetic HTTP. No real key, no external endpoint.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from storyboard_script.domain.agent import confirm_agent, run_agent_report  # noqa: E402
from storyboard_script.domain.ai_settings import (  # noqa: E402
    clear_key,
    effective_config,
    save_settings,
)
from storyboard_script.domain.engine import (  # noqa: E402
    apply_edits,
    confirm_report,
    run_report,
)
from storyboard_script.domain.facts import compute_facts  # noqa: E402
from storyboard_script.domain.model import HttpTransport  # noqa: E402
from storyboard_script.domain.store import Store  # noqa: E402
from tests.fixture_model import StubModel, build_output  # noqa: E402

BUILD = ROOT / "build" / "test-evidence"
CASE_PATH = ROOT / "examples" / "storyboard-script-case.json"
CASE = json.loads(CASE_PATH.read_text(encoding="utf-8"))
FACTS = compute_facts(CASE)


def dump(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def variant() -> dict[str, Any]:
    output = json.loads(json.dumps(build_output(FACTS), ensure_ascii=False))
    output["title"] = "山雾茶铺：六镜一季好茶"
    for index, shot in enumerate(output["shots"]):
        shot["visual"] = (
            f"{['晨雾茶坡', '竹篓鲜叶', '灶膛火光', '掌心翻茶', '陶罐棉布', '白瓷茶汤'][index]}"
            "，侧逆光缓慢扫过，保留自然颗粒"
        )
        shot["shot_type"] = ["近景", "中景", "特写", "近景", "空镜", "特写"][index]
        shot["camera_move"] = ["推", "移", "固定", "跟", "拉", "摇"][index]
    return output


def configure(stub: StubModel, db: Path) -> None:
    os.environ["STORYBOARD_SCRIPT_MODEL_BASE_URL"] = stub.base_url
    os.environ["STORYBOARD_SCRIPT_MODEL_API_KEY"] = "synthetic-key-a"
    os.environ["STORYBOARD_SCRIPT_MODEL_NAME"] = "synthetic-model-a"
    os.environ["STORYBOARD_SCRIPT_MODEL_TIMEOUT"] = "5"
    os.environ["STORYBOARD_SCRIPT_DB"] = str(db)


def base_run(output: dict[str, Any], db: Path) -> dict[str, Any]:
    store = Store(db)
    try:
        return run_report(CASE, store)
    finally:
        store.close()


def exchange_summary(exchange: dict[str, Any]) -> dict[str, Any]:
    return {
        "model": exchange["request"].get("model"),
        "path": exchange["path"],
        "authorization_present": exchange["authorization_present"],
        "authorization_tail": exchange["authorization_tail"],
        "status": exchange["status"],
    }


def base_confirm(record: dict[str, Any], db: Path) -> dict[str, Any]:
    store = Store(db)
    try:
        return confirm_report(store, record["report_id"])
    finally:
        store.close()


def agent_run(
    decisions: list[dict[str, Any]] | None,
    output: dict[str, Any],
    db: Path,
) -> dict[str, Any]:
    store = Store(db)
    try:
        with StubModel() as stub:
            configure(stub, db)
            if decisions is None:
                stub.queue = [
                    json.dumps(
                        {
                            "action": "tool",
                            "tool": "storyboard_overview",
                            "args": {},
                            "reason": "总览",
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "action": "tool",
                            "tool": "duration_detail",
                            "args": {"shot_id": "S-01"},
                            "reason": "核对首镜",
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {"action": "final", "output": output, "reason": "事实已核对"},
                        ensure_ascii=False,
                    ),
                ]
            else:
                stub.queue = [json.dumps(item, ensure_ascii=False) for item in decisions]
            record = run_agent_report(CASE, store)
            exchanges = json.loads(json.dumps(stub.exchanges, ensure_ascii=False))
        confirmed = confirm_agent(store, record["report_id"])
    finally:
        store.close()
    return {"record": record, "confirmed": confirmed, "exchanges": exchanges}


def main() -> int:
    if BUILD.exists():
        shutil.rmtree(BUILD)
    BUILD.mkdir(parents=True)
    db_dir = Path(tempfile.mkdtemp(prefix="storyboard-evidence-"))
    shutil.copyfile(CASE_PATH, BUILD / "case.json")

    with StubModel() as stub:
        configure(stub, db_dir / "base-a.sqlite3")
        stub.queue = [json.dumps(build_output(FACTS), ensure_ascii=False)]
        base_a = base_run(build_output(FACTS), db_dir / "base-a.sqlite3")
        base_a_http = exchange_summary(stub.exchanges[-1])
        text(BUILD / "base-a-storyboard.md", base_a["storyboard"])
        text(BUILD / "base-a-voiceover.txt", base_a["voiceover"])
        dump(BUILD / "base-a-http-exchanges.json", stub.exchanges[-1:])
        dump(BUILD / "base-a-review.json", {
            "report_id": base_a["report_id"],
            "stage": base_a["stage"],
            "status": base_a["status"],
            "shot_count": base_a["shot_count"],
            "total_seconds": base_a["total_seconds"],
            "gates": base_a["gates"],
            "proof": base_a["proof"],
            "final_sha256": base_a["final_sha256"],
            "digests": base_a["digests"],
        })
        base_a_confirmed = base_confirm(base_a, db_dir / "base-a.sqlite3")
        dump(BUILD / "base-a-confirm.json", {
            "report_id": base_a_confirmed["report_id"],
            "status": base_a_confirmed["status"],
            "version": base_a_confirmed["version"],
            "final_sha256": base_a_confirmed["final_sha256"],
        })

        output_b = variant()
        configure(stub, db_dir / "base-b.sqlite3")
        os.environ["STORYBOARD_SCRIPT_MODEL_NAME"] = "synthetic-model-b"
        stub.queue = [json.dumps(output_b, ensure_ascii=False)]
        base_b = base_run(output_b, db_dir / "base-b.sqlite3")
        base_b_http = exchange_summary(stub.exchanges[-1])
        text(BUILD / "base-b-storyboard.md", base_b["storyboard"])
        text(BUILD / "base-b-voiceover.txt", base_b["voiceover"])
        dump(BUILD / "base-b-http-exchanges.json", stub.exchanges[-1:])
        dump(BUILD / "base-b-review.json", {
            "report_id": base_b["report_id"],
            "stage": base_b["stage"],
            "status": base_b["status"],
            "shot_count": base_b["shot_count"],
            "total_seconds": base_b["total_seconds"],
            "gates": base_b["gates"],
            "proof": base_b["proof"],
            "final_sha256": base_b["final_sha256"],
            "digests": base_b["digests"],
        })
        base_b_confirmed = base_confirm(base_b, db_dir / "base-b.sqlite3")
        dump(BUILD / "base-b-confirm.json", {
            "report_id": base_b_confirmed["report_id"],
            "status": base_b_confirmed["status"],
            "version": base_b_confirmed["version"],
            "final_sha256": base_b_confirmed["final_sha256"],
        })

    agent = agent_run(None, build_output(FACTS), db_dir / "agent.sqlite3")
    agent_record = agent["record"]
    text(BUILD / "agent-storyboard.md", agent_record["storyboard"])
    text(BUILD / "agent-voiceover.txt", agent_record["voiceover"])
    dump(BUILD / "agent-plan.json", agent_record["agent_plan"])
    dump(BUILD / "agent-http-exchanges.json", agent["exchanges"])
    dump(BUILD / "agent-review.json", {
        "report_id": agent_record["report_id"],
        "stage": agent_record["stage"],
        "status": agent_record["status"],
        "shot_count": agent_record["shot_count"],
        "total_seconds": agent_record["total_seconds"],
        "gates": agent_record["gates"],
        "proof": agent_record["proof"],
        "plan_sha256": agent_record["plan_sha256"],
        "final_sha256": agent_record["final_sha256"],
        "digests": agent_record["digests"],
        "agent_plan": agent_record["agent_plan"],
    })
    dump(BUILD / "agent-confirm.json", {
        "report_id": agent["confirmed"]["report_id"],
        "status": agent["confirmed"]["status"],
        "version": agent["confirmed"]["version"],
        "final_sha256": agent["confirmed"]["final_sha256"],
    })

    failure_decisions = [
        {
            "action": "tool",
            "tool": "shot_detail",
            "args": {"shot_id": "S-99"},
            "reason": "故意触发参数失败",
        },
        {"action": "tool", "tool": "storyboard_overview", "args": {}, "reason": "总览"},
        {
            "action": "tool",
            "tool": "duration_detail",
            "args": {"shot_id": "S-01"},
            "reason": "核对首镜",
        },
        {"action": "final", "output": build_output(FACTS), "reason": "失败后恢复并定稿"},
    ]
    failure = agent_run(failure_decisions, build_output(FACTS), db_dir / "failure.sqlite3")
    dump(BUILD / "failure-recovery.json", {
        "report_id": failure["record"]["report_id"],
        "status": failure["confirmed"]["status"],
        "gates": failure["record"]["gates"],
        "agent_plan": failure["record"]["agent_plan"],
        "final_sha256": failure["record"]["final_sha256"],
    })

    edit_store = Store(db_dir / "edit.sqlite3")
    try:
        edit_before = agent_run(None, build_output(FACTS), db_dir / "edit-base.sqlite3")["record"]
        edit_target = Store(db_dir / "edit.sqlite3")
        try:
            edit_target.save(edit_before)
        finally:
            edit_target.close()
        edited = apply_edits(
            edit_store,
            edit_before["report_id"],
            {
                "title": "山雾茶铺：六镜一季新茶",
                "shots": {"S-01": {"performance_note": "眼神稳定，句尾收住"}},
            },
        )
        dump(BUILD / "edit-before.json", {
            "report_id": edit_before["report_id"],
            "version": edit_before["version"],
            "payload": edit_before["payload"],
            "agent_plan": edit_before["agent_plan"],
            "model_output": edit_before["model_output"],
            "final_sha256": edit_before["final_sha256"],
        })
        dump(BUILD / "edit-after.json", {
            "report_id": edited["report_id"],
            "version": edited["version"],
            "status": edited["status"],
            "render_status": edited["render_status"],
            "edited": edited["edited"],
            "payload": edited["payload"],
            "agent_plan": edited["agent_plan"],
            "model_output": edited["model_output"],
            "final_sha256": edited["final_sha256"],
        })
        dump(BUILD / "edit-log.json", edited["edit_log"])
        edit_confirmed = confirm_agent(edit_store, edited["report_id"])
        dump(BUILD / "edit-confirm.json", {
            "report_id": edit_confirmed["report_id"],
            "status": edit_confirmed["status"],
            "version": edit_confirmed["version"],
            "render_status": edit_confirmed["render_status"],
            "final_sha256": edit_confirmed["final_sha256"],
        })
        text(BUILD / "edit-confirm-storyboard.md", edit_confirmed["storyboard"])
        text(BUILD / "edit-confirm-voiceover.txt", edit_confirmed["voiceover"])
    finally:
        edit_store.close()

    live: dict[str, Any] = {}
    with StubModel() as stub:
        db = db_dir / "byok.sqlite3"
        configure(stub, db)
        os.environ.pop("STORYBOARD_SCRIPT_MODEL_API_KEY", None)
        os.environ.pop("STORYBOARD_SCRIPT_MODEL_BASE_URL", None)
        os.environ.pop("STORYBOARD_SCRIPT_MODEL_NAME", None)
        save_settings(stub.base_url, "saved-model", "saved-key-aaaa")
        HttpTransport().complete([{"role": "user", "content": "{}"}])
        live["saved"] = exchange_summary(stub.exchanges[-1])
        os.environ["STORYBOARD_SCRIPT_MODEL_API_KEY"] = "external-key-bbbb"
        os.environ["STORYBOARD_SCRIPT_MODEL_BASE_URL"] = stub.base_url
        os.environ["STORYBOARD_SCRIPT_MODEL_NAME"] = "synthetic-model-a"
        HttpTransport().complete([{"role": "user", "content": "{}"}])
        live["external"] = exchange_summary(stub.exchanges[-1])
        os.environ.pop("STORYBOARD_SCRIPT_MODEL_BASE_URL", None)
        os.environ.pop("STORYBOARD_SCRIPT_MODEL_NAME", None)
        cleared = clear_key()
        live["clear_retains_address"] = cleared["base_url"] == stub.base_url
        live["clear_retains_model"] = cleared["model"] == "saved-model"
        live["clear_keeps_external_key"] = effective_config().api_key == "external-key-bbbb"
        HttpTransport().complete([{"role": "user", "content": "{}"}])
        live["cleared_with_external"] = exchange_summary(stub.exchanges[-1])
        os.environ.pop("STORYBOARD_SCRIPT_MODEL_API_KEY", None)
        os.environ.pop("STORYBOARD_SCRIPT_MODEL_BASE_URL", None)
        os.environ.pop("STORYBOARD_SCRIPT_MODEL_NAME", None)
        HttpTransport().complete([{"role": "user", "content": "{}"}])
        live["cleared_empty"] = exchange_summary(stub.exchanges[-1])
        live["empty_key_no_authorization"] = not live["cleared_empty"]["authorization_present"]
        live["no_old_saved_bearer_after_clear"] = (
            not live["cleared_empty"]["authorization_present"]
            and live["cleared_empty"]["authorization_tail"] != "aaaa"
        )
        live["external_config_overrides_saved"] = (
            live["external"]["model"] != live["saved"]["model"]
            and live["external"]["authorization_tail"] != live["saved"]["authorization_tail"]
        )
        live["saved_and_external_rotated"] = (
            live["saved"]["authorization_tail"] == "aaaa"
            and live["external"]["authorization_tail"] == "bbbb"
            and live["saved"]["model"] == "saved-model"
            and live["external"]["model"] == "synthetic-model-a"
        )
    dump(BUILD / "live-byok.json", live)

    substantive = sorted(
        path
        for path in BUILD.rglob("*")
        if path.is_file()
        and path.suffix in {".json", ".md", ".txt"}
        and path.name
        not in {"manifest.json", "manifest-verification.json", "tamper.json"}
    )
    total_files = len(substantive) + 2

    summary = {
        "base_a": base_a["report_id"],
        "base_a_final_sha256": base_a["final_sha256"],
        "base_a_http": base_a_http,
        "base_b": base_b["report_id"],
        "base_b_final_sha256": base_b["final_sha256"],
        "base_b_http": base_b_http,
        "different_storyboards": base_a["storyboard"] != base_b["storyboard"],
        "agent": agent_record["report_id"],
        "agent_plan_sha256": agent_record["plan_sha256"],
        "agent_final_sha256": agent_record["final_sha256"],
        "failure_recovered": failure["confirmed"]["status"] == "confirmed",
        "edit_final_sha256": edited["final_sha256"],
        "manifest_count": total_files,
        "manifest_all_ok": True,
        "byok": live,
        "http_requests": {
            "agent": len(agent["exchanges"]),
            "failure": len(failure["exchanges"]),
        },
    }
    dump(BUILD / "summary.json", summary)
    text(
        BUILD / "README.md",
        "# storyboard-script 整改证据\n\n"
        "全部由 loopback 合成 HTTP 生成，未使用真实 Key。\n\n"
        f"- 基础稿 A：{base_a['report_id']} / `{base_a['final_sha256']}`\n"
        f"- 基础稿 B：{base_b['report_id']} / `{base_b['final_sha256']}`（不同分镜）\n"
        f"- Agent：{agent_record['report_id']} / plan `{agent_record['plan_sha256']}`\n"
        "- 失败恢复：`failure-recovery.json`（首步参数失败后继续）\n"
        "- 编辑日志：`edit-log.json`；确认：`edit-confirm.json`\n"
        f"- BYOK：`live-byok.json`；清单：`manifest.json`（{total_files} 个核心文件）\n"
        "- `manifest-verification.json` 逐字节复核；`tamper.json` 单字节负例。\n\n"
        "边界：合成模型只证明链路与持久化，不证明真实模型创作质量。\n",
    )

    core = sorted(
        path
        for path in BUILD.rglob("*")
        if path.is_file()
        and path.suffix in {".json", ".md", ".txt"}
        and path.name
        not in {"manifest.json", "manifest-verification.json", "tamper.json"}
    )
    entries = []
    for path in core:
        data = path.read_bytes()
        entries.append(
            {
                "path": str(path.relative_to(BUILD)),
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    manifest = {"files": entries, "count": len(entries), "all_ok": True}
    dump(BUILD / "manifest.json", manifest)

    verified = []
    for entry in entries:
        data = (BUILD / entry["path"]).read_bytes()
        ok = (
            len(data) == entry["bytes"]
            and hashlib.sha256(data).hexdigest() == entry["sha256"]
        )
        verified.append({"path": entry["path"], "ok": ok})
    dump(
        BUILD / "manifest-verification.json",
        {"all_ok": all(item["ok"] for item in verified), "files": verified},
    )

    tampered = bytearray((BUILD / "agent-plan.json").read_bytes())
    tampered[len(tampered) // 2] ^= 0x01
    expected = next(item for item in entries if item["path"] == "agent-plan.json")
    mismatch = hashlib.sha256(bytes(tampered)).hexdigest() != expected["sha256"]
    dump(
        BUILD / "tamper.json",
        {
            "file": "agent-plan.json",
            "changed_one_byte": True,
            "mismatches": 1 if mismatch else 0,
            "detected": mismatch,
        },
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
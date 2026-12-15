"""Synthetic OpenAI-compatible stub used by tests and CI evidence."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

SHOT_TYPES = ("特写", "近景", "中景", "全景", "空镜", "近景")
CAMERA_MOVES = ("固定", "推", "拉", "摇", "移", "跟")
CN_INDEX = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十")
VISUALS = (
    "晨雾里的茶坡，镜头贴近嫩芽与指节的动作",
    "竹篓里的鲜叶被轻轻压实，背景只剩风声",
    "灶膛火光映在铁锅边缘，热气缓慢升起",
    "手掌在锅里翻动茶叶，水汽一层层散开",
    "陶罐口的棉布被压紧，光从侧面扫过",
    "茶汤落进白瓷杯，杯沿留一圈细密水痕",
)


def _subtitle(text: str) -> str:
    head = text.split("，")[0]
    if len(head) > 14:
        head = head[:14]
    return head.strip("，。！？ ")


def build_output(facts: dict[str, Any]) -> dict[str, Any]:
    shots = []
    for index, row in enumerate(facts["lines"]):
        seconds = float(row["seconds"])
        pace = "fast" if seconds < 3.0 else "slow" if seconds > 5.0 else "normal"
        shots.append(
            {
                "shot_id": row["shot_id"],
                "shot_type": SHOT_TYPES[index % len(SHOT_TYPES)],
                "camera_move": CAMERA_MOVES[index % len(CAMERA_MOVES)],
                "pace": pace,
                "transition": "叠化" if index == len(facts["lines"]) - 1 else "硬切",
                "duration_seconds": seconds,
                "visual": f"{VISUALS[index % len(VISUALS)]}，第{CN_INDEX[index % 10]}个落点",
                "subtitle": _subtitle(row["text"]),
                "voiceover": row["text"],
                "sfx_note": "现场环境声压低，保留呼吸与风声",
                "performance_note": "语速放稳，句尾收住，不抢画面",
            }
        )
    anchors = "；".join(facts["anchors"])
    summary = (
        f"{anchors}。六镜按采、称、杀青、翻炒、装罐、出汤推进，"
        "前两镜用近景交代产地与产量，中间两镜靠手部特写交代工艺，"
        "末两镜用空镜与出汤收尾，把节奏压在目标时长附近。"
        "全片口播逐字照稿，字幕只截取原文，未改动任何数字。"
    )
    for _ in range(3):
        if len(summary) < 150:
            summary += "画面以自然光为主，避免摆拍痕迹。"
        if len(summary) >= 150:
            break
    return {
        "title": "山雾茶铺：六镜讲完一季新茶",
        "summary": summary,
        "total_seconds": facts["total_seconds"],
        "pacing": facts["verdict"],
        "source_ids": ["SRC-01", "SRC-02"],
        "shots": shots,
        "checks": [
            "每镜口播与脚本原文逐字一致，未改写数字与顺序",
            "每镜时长照抄程序测算结果，合计与目标区间相符",
            "字幕全部截取原文，长度未超过二十字",
        ],
        "risks": [
            "灶膛实拍光线不稳，需要补一盏低色温侧光以免噪点过高",
            "末镜出汤需要多次拍摄取最佳水位，可能拉长现场时间",
        ],
    }


def envelope(output: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": "chatcmpl-stub",
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": json.dumps(output, ensure_ascii=False)},
                "finish_reason": "stop",
            }
        ],
    }


class StubModel:
    """Local HTTP stub: one POST /chat/completions, echoes facts into shots."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.exchanges: list[dict[str, Any]] = []
        self.queue: list[str] = []
        self.fail_status: int | None = None
        self.raw_content: str | None = None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8")
                body = json.loads(raw)
                auth = self.headers.get("Authorization", "")
                outer.requests.append(body)
                if outer.fail_status:
                    outer.exchanges.append(
                        {
                            "path": self.path,
                            "authorization_present": bool(auth),
                            "authorization_tail": auth[-4:] if auth else "",
                            "request": body,
                            "status": outer.fail_status,
                            "response": {"error": "stub"},
                        }
                    )
                    self.send_response(outer.fail_status)
                    self.end_headers()
                    self.wfile.write(b'{"error":"stub"}')
                    return
                try:
                    if outer.queue:
                        content = outer.queue.pop(0)
                    elif outer.raw_content is not None:
                        content = outer.raw_content
                    else:
                        payload = json.loads(body["messages"][-1]["content"])
                        if payload.get("lines"):
                            result = build_output(payload)
                        else:
                            result = {"ok": True, "note": "stub echo"}
                        content = json.dumps(result, ensure_ascii=False)
                except Exception as exc:  # noqa: BLE001 - stub must answer, never drop
                    data = json.dumps({"error": str(exc)}).encode("utf-8")
                    self.send_response(500)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                response = envelope(json.loads(content))
                outer.exchanges.append(
                    {
                        "path": self.path,
                        "authorization_present": bool(auth),
                        "authorization_tail": auth[-4:] if auth else "",
                        "request": body,
                        "status": 200,
                        "response": response,
                    }
                )
                data = json.dumps(response, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_: Any) -> None:
                return None

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def __enter__(self) -> StubModel:
        self.thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.server.shutdown()
        self.server.server_close()

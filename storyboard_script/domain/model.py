"""Runtime model call for storyboard_script (OpenAI compatible, single request)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Any

from storyboard_script.domain import spec


class ModelConfigError(RuntimeError):
    """Raised when the model endpoint or credentials are not configured."""


class ModelTimeoutError(RuntimeError):
    """Raised when the model call exceeds the configured timeout."""


class ModelHTTPError(RuntimeError):
    """Raised when the model endpoint returns a non-200 response."""


class ModelOutputError(ValueError):
    """Raised when the model payload is not a valid storyboard envelope."""


ENV_BASE_URL = "STORYBOARD_SCRIPT_MODEL_BASE_URL"
ENV_API_KEY = "STORYBOARD_SCRIPT_MODEL_API_KEY"
ENV_MODEL = "STORYBOARD_SCRIPT_MODEL_NAME"
ENV_TIMEOUT = "STORYBOARD_SCRIPT_MODEL_TIMEOUT"


@dataclass(frozen=True)
class ModelConfig:
    """One resolved model configuration used for a single operation."""

    base_url: str = ""
    model: str = ""
    api_key: str = ""
    timeout: float = 20.0
    sources: dict[str, str] = dataclass_field(default_factory=dict)


def resolve_config() -> ModelConfig:
    """Resolve external environment values over saved SQLite values, per field."""
    from storyboard_script.domain.ai_settings import effective_config

    return effective_config()


def from_env() -> ModelConfig:
    """Explicit environment-only snapshot, kept for diagnostics."""
    raw_timeout = os.environ.get(ENV_TIMEOUT, "20")
    try:
        timeout = float(raw_timeout)
    except ValueError as exc:
        raise ModelConfigError(f"{ENV_TIMEOUT} must be numeric") from exc
    return ModelConfig(
        base_url=os.environ.get(ENV_BASE_URL, "").rstrip("/"),
        model=os.environ.get(ENV_MODEL, ""),
        api_key=os.environ.get(ENV_API_KEY, ""),
        timeout=timeout,
        sources={
            "base_url": "env" if os.environ.get(ENV_BASE_URL) else "none",
            "model": "env" if os.environ.get(ENV_MODEL) else "none",
            "api_key": "env" if os.environ.get(ENV_API_KEY) else "none",
            "timeout": "env" if os.environ.get(ENV_TIMEOUT) else "default",
        },
    )

REQUIRED_SHOT_FIELDS = (
    "shot_id",
    "shot_type",
    "camera_move",
    "pace",
    "transition",
    "duration_seconds",
    "visual",
    "subtitle",
    "voiceover",
    "sfx_note",
    "performance_note",
)

SYSTEM_PROMPT = """你是短视频分镜师。用户给你一份已经切好行的口播脚本，每行对应一个镜头。
严格按以下规则输出 JSON，不要输出任何解释文字：
1. shots 数量必须等于脚本行数，shot_id 从 S-01 开始连续递增，顺序与脚本行完全一致。
2. voiceover 必须逐字复制该行原文，不改写、不增删、不换序，不加标点以外的新内容。
3. duration_seconds 必须照抄输入给你的每行秒数，不得自行估算或调整。
4. subtitle 必须从本行原文中截取，长度不超过 20 字，不得编造。
5. visual 描述这一镜的画面，12 到 80 字，禁止出现阿拉伯数字。
6. shot_type 只能是 特写/近景/中景/全景/空镜；camera_move 只能是 固定/推/拉/摇/移/跟；
   pace 只能是 slow/normal/fast；transition 只能是 硬切/叠化/划像/黑场。
7. total_seconds 等于各镜 duration_seconds 之和；pacing 只能是 on_target/over/under，
   必须与输入的判定一致。
8. summary 150 到 420 字，必须原样包含输入的五个锚点句子，并说明分镜节奏安排。
9. checks 写 2 到 4 条自检，每条 12 到 80 字；risks 写 2 到 3 条风险，每条 14 到 100 字。
10. 标题 8 到 30 字，标题与摘要不得出现极限词与承诺话术。
11. sfx_note 写 2 到 40 字的环境声或音乐提示；performance_note 写 4 到 60 字的表演提示。
12. source_ids 列出 1 到 3 个输入 sources 里的 id，只能引用给定来源。
"""

SCHEMA_BLOCK = {
    "title": "string",
    "summary": "string",
    "total_seconds": "number",
    "pacing": "on_target|over|under",
    "source_ids": ["SRC-01"],
    "shots": [
        {
            "shot_id": "S-01",
            "shot_type": "特写|近景|中景|全景|空镜",
            "camera_move": "固定|推|拉|摇|移|跟",
            "pace": "slow|normal|fast",
            "transition": "硬切|叠化|划像|黑场",
            "duration_seconds": "number",
            "visual": "string",
            "subtitle": "string",
            "voiceover": "string",
            "sfx_note": "string",
            "performance_note": "string",
        }
    ],
    "checks": ["string"],
    "risks": ["string"],
}


def build_messages(facts: dict[str, Any]) -> list[dict[str, str]]:
    lines = [
        {
            "shot_id": row["shot_id"],
            "text": row["text"],
            "chars": row["chars"],
            "seconds": row["seconds"],
            "numbers": row["numbers"],
            "start_seconds": row["start_seconds"],
            "end_seconds": row["end_seconds"],
        }
        for row in facts["lines"]
    ]
    payload = {
        "channel": facts["channel"],
        "aspect": facts["aspect"],
        "tone": facts["tone"],
        "speech_rate": facts["speech_rate"],
        "target_seconds": facts["target_seconds"],
        "tolerance_seconds": facts["tolerance_seconds"],
        "total_seconds": facts["total_seconds"],
        "verdict": facts["verdict"],
        "verdict_label": facts["verdict_label"],
        "anchors": facts["anchors"],
        "must_keep": facts["must_keep"],
        "lines": lines,
        "sources": facts["sources"],
        "output_schema": SCHEMA_BLOCK,
    }
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, indent=2)},
    ]


def _need(value: Any, field: str, kind: type) -> Any:
    if not isinstance(value, kind):
        raise ModelOutputError(f"{field} must be {kind.__name__}")
    return value


def parse_output(content: str) -> dict[str, Any]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ModelOutputError(f"model output is not JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ModelOutputError("model output must be an object")
    for field in (
        "title",
        "summary",
        "total_seconds",
        "pacing",
        "shots",
        "checks",
        "risks",
        "source_ids",
    ):
        if field not in data:
            raise ModelOutputError(f"missing field: {field}")
    _need(data["title"], "title", str)
    _need(data["summary"], "summary", str)
    if not isinstance(data["total_seconds"], (int, float)):
        raise ModelOutputError("total_seconds must be a number")
    _need(data["pacing"], "pacing", str)
    if data["pacing"] not in spec.PACING_VERDICTS:
        raise ModelOutputError(f"pacing must be one of {spec.PACING_VERDICTS}")
    shots = _need(data["shots"], "shots", list)
    if not shots:
        raise ModelOutputError("shots must not be empty")
    for index, shot in enumerate(shots):
        if not isinstance(shot, dict):
            raise ModelOutputError(f"shots[{index}] must be an object")
        for field in REQUIRED_SHOT_FIELDS:
            if field not in shot:
                raise ModelOutputError(f"shots[{index}] missing {field}")
        for field in REQUIRED_SHOT_FIELDS:
            if field == "duration_seconds":
                if not isinstance(shot[field], (int, float)):
                    raise ModelOutputError(f"shots[{index}].duration_seconds must be a number")
            elif not isinstance(shot[field], str):
                raise ModelOutputError(f"shots[{index}].{field} must be a string")
    for field in ("checks", "risks", "source_ids"):
        values = _need(data[field], field, list)
        if not all(isinstance(item, str) for item in values):
            raise ModelOutputError(f"{field} must be an array of strings")
    return data


class HttpTransport:
    """Single POST /chat/completions call; no retries, explicit failures."""

    def __init__(
        self,
        timeout: float | None = None,
        config: ModelConfig | None = None,
    ) -> None:
        resolved = config or resolve_config()
        self.base_url = resolved.base_url.rstrip("/")
        self.api_key = resolved.api_key
        self.model = resolved.model
        self.timeout = float(timeout if timeout is not None else resolved.timeout)
        if self.timeout <= 0:
            raise ModelConfigError("model timeout must be positive")
        self.requests_made = 0

    def ensure_ready(self) -> None:
        missing = [
            name
            for name, value in (
                (ENV_BASE_URL, self.base_url),
                (ENV_MODEL, self.model),
            )
            if not value
        ]
        if missing:
            raise ModelConfigError("model not configured: " + ", ".join(missing))

    def complete(self, messages: list[dict[str, str]]) -> str:
        self.ensure_ready()
        body = json.dumps(
            {"model": self.model, "messages": messages, "temperature": 0.2},
            ensure_ascii=False,
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            headers=headers,
            method="POST",
        )
        self.requests_made += 1
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:200]
            raise ModelHTTPError(f"model http {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, TimeoutError) or "timed out" in str(reason):
                raise ModelTimeoutError(f"model timeout after {self.timeout}s") from exc
            raise ModelHTTPError(f"model transport error: {reason}") from exc
        except TimeoutError as exc:
            raise ModelTimeoutError(f"model timeout after {self.timeout}s") from exc
        try:
            return payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelOutputError("model response misses choices[0].message.content") from exc


def probe_model() -> dict[str, Any]:
    """Send one minimal request to verify the runtime model configuration."""
    transport = HttpTransport()
    content = transport.complete(
        [{"role": "user", "content": '只回复 {"status":"ok"}，不要输出其他文字。'}]
    )
    return {
        "status": "ok",
        "detail": content[:80],
        "requests": transport.requests_made,
    }


__all__ = [
    "ENV_API_KEY",
    "ENV_BASE_URL",
    "ENV_MODEL",
    "ENV_TIMEOUT",
    "HttpTransport",
    "ModelConfig",
    "ModelConfigError",
    "ModelHTTPError",
    "ModelOutputError",
    "ModelTimeoutError",
    "build_messages",
    "from_env",
    "parse_output",
    "probe_model",
    "resolve_config",
]

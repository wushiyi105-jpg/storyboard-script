"""Read-only evidence tools for the storyboard sheet."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

from storyboard_script.domain import spec

TOOL_VERSION = "1.0"
TOOL_STEP_LIMIT = 5


class ToolError(ValueError):
    """Unknown tool, bad arguments or unavailable object."""


class ToolNotFoundError(ToolError):
    """The requested tool is not registered."""


class ToolArgumentError(ToolError):
    """Arguments do not match the tool contract."""


def _sha(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _str(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ToolArgumentError(f"argument {key} must be a non-empty string")
    return value.strip()


def _only(args: dict[str, Any], keys: tuple[str, ...]) -> None:
    extra = [key for key in args if key not in keys]
    if extra:
        raise ToolArgumentError(f"unexpected arguments: {sorted(extra)}")


class ToolRegistry:
    """Deterministic read-only view over the recomputed storyboard evidence."""

    def __init__(
        self, facts: dict[str, Any], source_refs: list[dict[str, Any]] | None = None
    ) -> None:
        self.facts = facts
        self.source_refs = source_refs or []
        self._shots = {row["shot_id"]: row for row in facts["lines"]}
        self._sources = {row["id"]: row for row in facts["sources"]}
        self._tools: dict[str, tuple[str, Callable[[dict[str, Any]], dict[str, Any]]]] = {
            "storyboard_overview": (
                "总览：行数/镜头数、字数、预计秒数、目标区间、判定、必保词与来源数",
                self._overview,
            ),
            "shot_detail": (
                "按 S 编号读取该镜对应脚本行、字数、起止秒、数字 token 与原文",
                self._shot,
            ),
            "duration_detail": (
                "按 S 编号读取字数、语速、程序秒数、单镜上下限与全片合计",
                self._duration,
            ),
            "voiceover_detail": (
                "按 S 编号读取口播原文、归一化文本、字幕上限与必保词命中",
                self._voiceover,
            ),
            "keep_detail": ("按必保词读取逐行出现位置与总次数", self._keep),
            "source_lookup": ("按 SRC 编号读取来源名称、版本、类型与原文", self._source),
            "shot_candidates": (
                "按脚本行给出候选镜头序列：景别/运镜/节奏/转场建议、秒数与数字",
                self._candidates,
            ),
        }

    def describe(self) -> list[dict[str, Any]]:
        return [
            {"name": name, "description": desc} for name, (desc, _) in sorted(self._tools.items())
        ]

    def call(self, name: Any, args: Any) -> dict[str, Any]:
        if not isinstance(name, str) or name not in self._tools:
            raise ToolNotFoundError(f"unknown tool: {name!r}")
        if not isinstance(args, dict):
            raise ToolArgumentError("arguments must be an object")
        _, handler = self._tools[name]
        observation = handler(args)
        return {
            "tool": name,
            "args": args,
            "observation": observation,
            "observation_sha256": _sha(observation),
        }

    def _overview(self, args: dict[str, Any]) -> dict[str, Any]:
        _only(args, ())
        facts = self.facts
        return {
            "case_id": facts.get("case_id", ""),
            "channel": facts["channel"],
            "aspect": facts["aspect"],
            "tone": facts["tone"],
            "speech_rate": facts["speech_rate"],
            "target_seconds": facts["target_seconds"],
            "tolerance_seconds": facts["tolerance_seconds"],
            "total_chars": facts["total_chars"],
            "total_seconds": facts["total_seconds"],
            "verdict": facts["verdict"],
            "verdict_label": facts["verdict_label"],
            "anchors": list(facts["anchors"]),
            "counts": dict(facts["counts"]),
            "line_ids": [row["line_id"] for row in facts["lines"]],
            "shot_ids": [row["shot_id"] for row in facts["lines"]],
            "must_keep": list(facts["must_keep"]),
            "source_ids": [item["id"] for item in facts["sources"]],
        }

    def _row(
        self, mapping: dict[str, dict[str, Any]], args: dict[str, Any], key: str
    ) -> dict[str, Any]:
        value = _str(args, key)
        _only(args, (key,))
        row = mapping.get(value)
        if row is None:
            raise ToolArgumentError(f"unknown {key}: {value}")
        return dict(row)

    def _shot(self, args: dict[str, Any]) -> dict[str, Any]:
        row = self._row(self._shots, args, "shot_id")
        return {
            "shot_id": row["shot_id"],
            "line_id": row["line_id"],
            "index": row["index"],
            "text": row["text"],
            "chars": row["chars"],
            "numbers": list(row["numbers"]),
            "seconds": row["seconds"],
            "start_seconds": row["start_seconds"],
            "end_seconds": row["end_seconds"],
        }

    def _duration(self, args: dict[str, Any]) -> dict[str, Any]:
        row = self._row(self._shots, args, "shot_id")
        return {
            "shot_id": row["shot_id"],
            "chars": row["chars"],
            "speech_rate": self.facts["speech_rate"],
            "seconds": row["seconds"],
            "seconds_min": spec.SECONDS_MIN,
            "seconds_max": spec.SECONDS_MAX,
            "total_seconds": self.facts["total_seconds"],
            "target_seconds": self.facts["target_seconds"],
            "tolerance_seconds": self.facts["tolerance_seconds"],
            "verdict": self.facts["verdict"],
        }

    def _voiceover(self, args: dict[str, Any]) -> dict[str, Any]:
        row = self._row(self._shots, args, "shot_id")
        hits = [phrase for phrase in self.facts["must_keep"] if phrase in row["text"]]
        return {
            "shot_id": row["shot_id"],
            "text": row["text"],
            "normalized": row["normalized"],
            "chars": row["chars"],
            "subtitle_max": spec.SUBTITLE_MAX,
            "numbers": list(row["numbers"]),
            "must_keep_hits": hits,
        }

    def _keep(self, args: dict[str, Any]) -> dict[str, Any]:
        phrase = _str(args, "phrase")
        _only(args, ("phrase",))
        if phrase not in self.facts["must_keep"]:
            raise ToolArgumentError(f"unknown must_keep phrase: {phrase}")
        hits = [
            {"shot_id": row["shot_id"], "start": row["text"].find(phrase)}
            for row in self.facts["lines"]
            if phrase in row["text"]
        ]
        return {
            "phrase": phrase,
            "occurrences": len(hits),
            "hits": hits,
        }

    def _source(self, args: dict[str, Any]) -> dict[str, Any]:
        row = self._row(self._sources, args, "source_id")
        return {
            "id": row["id"],
            "name": row["name"],
            "version": row["version"],
            "kind": row["kind"],
            "text": row["text"],
        }

    def _candidates(self, args: dict[str, Any]) -> dict[str, Any]:
        _only(args, ())
        rows = []
        for index, row in enumerate(self.facts["lines"]):
            seconds = float(row["seconds"])
            pace = "fast" if seconds < 3.0 else "slow" if seconds > 5.0 else "normal"
            rows.append(
                {
                    "shot_id": row["shot_id"],
                    "line_id": row["line_id"],
                    "shot_type": spec.SHOT_TYPES[index % len(spec.SHOT_TYPES)],
                    "camera_move": spec.CAMERA_MOVES[index % len(spec.CAMERA_MOVES)],
                    "pace": pace,
                    "transition": "硬切",
                    "duration_seconds": seconds,
                    "voiceover": row["text"],
                    "subtitle_max": spec.SUBTITLE_MAX,
                    "numbers": list(row["numbers"]),
                    "visual_min": spec.VISUAL_MIN,
                    "visual_max": spec.VISUAL_MAX,
                }
            )
        return {"shots": rows, "count": len(rows), "target_seconds": self.facts["target_seconds"]}

    def allowed_numbers(self) -> list[float]:
        return list(self.facts["allowed_numbers"])


__all__ = [
    "TOOL_STEP_LIMIT",
    "TOOL_VERSION",
    "ToolArgumentError",
    "ToolError",
    "ToolNotFoundError",
    "ToolRegistry",
]

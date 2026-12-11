"""Deterministic facts for storyboard_script: lines, chars, seconds, numbers."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from storyboard_script.domain import spec

CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]")
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9]+(?:[.%][A-Za-z0-9]+)*")
NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?%?")
ASPECTS = ("9:16", "16:9", "1:1", "4:5")


class FactsError(ValueError):
    """Raised when the script or its constraints cannot be measured."""


def parse_lines(script: str) -> list[str]:
    lines = [line.strip() for line in script.replace("\r\n", "\n").split("\n")]
    return [line for line in lines if line]


def count_chars(text: str) -> int:
    cjk = len(CJK_PATTERN.findall(text))
    tokens = len(TOKEN_PATTERN.findall(CJK_PATTERN.sub(" ", text)))
    return cjk + tokens


def numbers_in(text: str) -> tuple[str, ...]:
    return tuple(NUMBER_PATTERN.findall(text))


def _number(value: float) -> str:
    return f"{value:.1f}"


def _verdict(total: float, target: float, tolerance: float) -> str:
    delta = round(total - target, 1)
    if abs(delta) <= tolerance + 0.05:
        return "on_target"
    return "over" if delta > 0 else "under"


VERDICT_LABELS = {"on_target": "达标", "over": "超时", "under": "偏短"}


def _constraints(case: dict[str, Any]) -> dict[str, Any]:
    facts = case["facts"]
    rate = facts.get("speech_rate", 4.2)
    target = facts.get("target_seconds")
    ratio = facts.get("tolerance_ratio", 0.1)
    if not isinstance(rate, (int, float)) or not spec.RATE_MIN <= float(rate) <= spec.RATE_MAX:
        raise FactsError(f"speech_rate must be between {spec.RATE_MIN} and {spec.RATE_MAX}")
    if (
        not isinstance(target, (int, float))
        or not spec.TARGET_MIN <= float(target) <= spec.TARGET_MAX
    ):
        raise FactsError(
            f"target_seconds must be between {spec.TARGET_MIN} and {spec.TARGET_MAX}"
        )
    if not isinstance(ratio, (int, float)) or not 0.02 <= float(ratio) <= 0.3:
        raise FactsError("tolerance_ratio must be between 0.02 and 0.3")
    aspect = facts.get("aspect", "9:16")
    if aspect not in ASPECTS:
        raise FactsError(f"aspect must be one of {ASPECTS}")
    for field in ("channel", "tone"):
        value = facts.get(field)
        if not isinstance(value, str) or not value.strip():
            raise FactsError(f"facts.{field} must be a non-empty string")
    must_keep = facts.get("must_keep", [])
    if not isinstance(must_keep, list) or not all(isinstance(item, str) for item in must_keep):
        raise FactsError("facts.must_keep must be an array of strings")
    return {
        "speech_rate": float(rate),
        "target_seconds": float(target),
        "tolerance_ratio": float(ratio),
        "tolerance_seconds": round(float(target) * float(ratio), 1),
        "aspect": aspect,
        "channel": facts["channel"].strip(),
        "tone": facts["tone"].strip(),
        "must_keep": [item.strip() for item in must_keep if item.strip()],
    }


def normalize_sources(case: dict[str, Any]) -> list[dict[str, str]]:
    sources = []
    seen: set[str] = set()
    for index, item in enumerate(case["sources"]):
        source_id = str(item.get("id") or f"SRC-{index + 1:02d}").strip()
        if not source_id.startswith("SRC-"):
            raise FactsError(f"sources[{index}].id must start with SRC-")
        if source_id in seen:
            raise FactsError(f"duplicate source id: {source_id}")
        seen.add(source_id)
        name = str(item.get("name", "")).strip()
        version = str(item.get("version", "")).strip()
        text = str(item.get("text", "")).strip()
        kind = str(item.get("kind") or "official").strip()
        if not name or not version:
            raise FactsError(f"sources[{index}] needs name and version")
        if kind not in spec.SOURCE_KINDS:
            raise FactsError(f"sources[{index}].kind must be one of {spec.SOURCE_KINDS}")
        sources.append(
            {
                "id": source_id,
                "name": name,
                "version": version,
                "kind": kind,
                "text": text,
            }
        )
    return sources


def compute_facts(case: dict[str, Any]) -> dict[str, Any]:
    facts = case["facts"]
    script = facts.get("script")
    if not isinstance(script, str) or not script.strip():
        raise FactsError("facts.script must be a non-empty string")
    lines = parse_lines(script)
    if not spec.SHOTS_MIN <= len(lines) <= spec.SHOTS_MAX:
        raise FactsError(f"script must have {spec.SHOTS_MIN}-{spec.SHOTS_MAX} non-empty lines")
    constraints = _constraints(case)
    sources = normalize_sources(case)
    rate = constraints["speech_rate"]

    rows = []
    total_chars = 0
    total_seconds = 0.0
    for index, text in enumerate(lines):
        chars = count_chars(text)
        if chars < 2:
            raise FactsError(f"line {index + 1} is too short to read aloud")
        seconds = max(spec.SECONDS_MIN, round(chars / rate, 1))
        if seconds > spec.SECONDS_MAX:
            raise FactsError(f"line {index + 1} exceeds {spec.SECONDS_MAX}s after rate check")
        offset = round(total_seconds, 1)
        total_chars += chars
        total_seconds += seconds
        rows.append(
            {
                "line_id": f"L-{index + 1:02d}",
                "shot_id": f"S-{index + 1:02d}",
                "index": index,
                "text": text,
                "normalized": re.sub(r"\s+", "", text),
                "chars": chars,
                "numbers": list(numbers_in(text)),
                "seconds": seconds,
                "start_seconds": offset,
                "end_seconds": round(offset + seconds, 1),
            }
        )

    total_seconds = round(total_seconds, 1)
    target = constraints["target_seconds"]
    tolerance = constraints["tolerance_seconds"]
    verdict = _verdict(total_seconds, target, tolerance)
    script_flat = "".join(row["normalized"] for row in rows)
    for phrase in constraints["must_keep"]:
        if phrase not in script:
            raise FactsError(f"must_keep phrase not found in script: {phrase}")

    anchors = [
        f"全稿 {total_chars} 字",
        f"共 {len(rows)} 个镜头",
        f"预计 {_number(total_seconds)} 秒",
        f"目标 {_number(target)} 秒",
        f"判定 {VERDICT_LABELS[verdict]}",
    ]
    counts = {
        "lines": len(rows),
        "chars": total_chars,
        "numbers": sum(len(row["numbers"]) for row in rows),
        "sources": len(sources),
        "must_keep": len(constraints["must_keep"]),
    }
    allowed = set()
    for row in rows:
        allowed.update(row["numbers"])
        allowed.add(str(row["chars"]))
        allowed.add(_number(row["seconds"]))
    allowed.add(str(total_chars))
    allowed.add(_number(total_seconds))
    allowed.add(_number(target))
    allowed.add(_number(tolerance))
    allowed.update(str(value) for value in range(1, spec.SHOTS_MAX + 1))
    allowed.update(str(count) for count in counts.values())

    return {
        "script": script,
        "script_flat": script_flat,
        "lines": rows,
        "line_count": len(rows),
        "total_chars": total_chars,
        "total_seconds": total_seconds,
        "target_seconds": target,
        "tolerance_seconds": tolerance,
        "tolerance_ratio": constraints["tolerance_ratio"],
        "verdict": verdict,
        "verdict_label": VERDICT_LABELS[verdict],
        "speech_rate": rate,
        "aspect": constraints["aspect"],
        "channel": constraints["channel"],
        "tone": constraints["tone"],
        "must_keep": constraints["must_keep"],
        "sources": sources,
        "anchors": anchors,
        "counts": counts,
        "allowed_numbers": sorted(allowed),
        "rules": [rule for rule, _ in spec.RULES],
    }


def draft_text(facts: dict[str, Any]) -> str:
    lines = [f"{row['shot_id']} {row['seconds']}s {row['text']}" for row in facts["lines"]]
    return "\n".join(lines)


def trace_text(facts: dict[str, Any]) -> str:
    payload = {
        "line_count": facts["line_count"],
        "total_chars": facts["total_chars"],
        "total_seconds": facts["total_seconds"],
        "target_seconds": facts["target_seconds"],
        "verdict": facts["verdict"],
        "sources": [source["id"] for source in facts["sources"]],
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

"""Gate checks for storyboard_script: 22 deterministic checks."""
from __future__ import annotations

import re
from typing import Any

from storyboard_script.domain import spec

DIGIT_PATTERN = re.compile(r"[0-9]")


class GateFailure(RuntimeError):
    """Raised when the model storyboard violates a gate."""

    def __init__(self, gates: list[dict[str, Any]]) -> None:
        self.gates = gates
        failed = [item["gate"] for item in gates if not item["passed"]]
        super().__init__("gate failure: " + ", ".join(failed))


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _result(gate: str, passed: bool, note: str) -> dict[str, Any]:
    return {"gate": gate, "passed": passed, "note": note}


def run_gates(
    facts: dict[str, Any],
    output: dict[str, Any],
    storyboard_md: str,
) -> list[dict[str, Any]]:
    shots = output["shots"]
    lines = facts["lines"]
    gates: list[dict[str, Any]] = []

    gates.append(
        _result(
            "G1-1",
            spec.SHOTS_MIN <= len(shots) <= spec.SHOTS_MAX,
            f"镜头数 {len(shots)}",
        )
    )
    expected_ids = [row["shot_id"] for row in lines]
    actual_ids = [str(shot.get("shot_id", "")) for shot in shots]
    gates.append(
        _result(
            "G1-2",
            actual_ids == expected_ids,
            f"镜号 {'连续' if actual_ids == expected_ids else '不连续'}",
        )
    )
    bad_enums = []
    for index, shot in enumerate(shots):
        if (
            shot.get("shot_type") not in spec.SHOT_TYPES
            or shot.get("camera_move") not in spec.CAMERA_MOVES
            or shot.get("pace") not in spec.PACES
            or shot.get("transition") not in spec.TRANSITIONS
        ):
            bad_enums.append(str(index + 1))
    gates.append(
        _result(
            "G1-3",
            not bad_enums,
            "枚举值合法" if not bad_enums else "非法：" + ",".join(bad_enums),
        )
    )
    gates.append(
        _result(
            "G1-4",
            len(shots) == len(lines),
            f"镜头 {len(shots)} / 脚本行 {len(lines)}",
        )
    )

    mismatch = [
        shot.get("shot_id", "?")
        for shot, row in zip(shots, lines, strict=False)
        if _norm(str(shot.get("voiceover", ""))) != row["normalized"]
    ]
    gates.append(
        _result(
            "G2-1",
            not mismatch,
            "逐镜逐字一致" if not mismatch else "改写：" + ",".join(mismatch),
        )
    )
    joined = "".join(_norm(str(shot.get("voiceover", ""))) for shot in shots)
    gates.append(
        _result("G2-2", joined == facts["script_flat"], "全片拼接一致")
    )
    bad_subtitles = []
    for shot, row in zip(shots, lines, strict=False):
        subtitle = _norm(str(shot.get("subtitle", "")))
        if not subtitle or len(subtitle) > spec.SUBTITLE_MAX or subtitle not in row["normalized"]:
            bad_subtitles.append(str(shot.get("shot_id", "?")))
    gates.append(
        _result(
            "G2-3",
            not bad_subtitles,
            "字幕合规" if not bad_subtitles else "越界：" + ",".join(bad_subtitles),
        )
    )

    duration_mismatch = [
        str(shot.get("shot_id", "?"))
        for shot, row in zip(shots, lines, strict=False)
        if abs(float(shot.get("duration_seconds", 0)) - float(row["seconds"])) > 0.05
    ]
    gates.append(
        _result(
            "G3-1",
            not duration_mismatch,
            "每镜时长与程序一致"
            if not duration_mismatch
            else "被改：" + ",".join(duration_mismatch),
        )
    )
    reported_total = float(output["total_seconds"])
    sum_total = round(sum(float(shot.get("duration_seconds", 0)) for shot in shots), 1)
    gates.append(
        _result(
            "G3-2",
            abs(reported_total - sum_total) <= 0.06,
            f"自报 {reported_total:.1f} / 合计 {sum_total:.1f}",
        )
    )
    gates.append(
        _result(
            "G3-3",
            abs(reported_total - facts["total_seconds"]) <= 0.05,
            f"自报 {reported_total:.1f} / 程序 {facts['total_seconds']:.1f}",
        )
    )
    gates.append(
        _result(
            "G3-4",
            output["pacing"] == facts["verdict"],
            f"模型 {output['pacing']} / 程序 {facts['verdict']}",
        )
    )

    bad_visuals = [
        str(shot.get("shot_id", "?"))
        for shot in shots
        if not spec.VISUAL_MIN <= len(str(shot.get("visual", "")).strip()) <= spec.VISUAL_MAX
    ]
    gates.append(
        _result(
            "G4-1",
            not bad_visuals,
            "画面描述长度合规" if not bad_visuals else "超界：" + ",".join(bad_visuals),
        )
    )
    digit_visuals = [
        str(shot.get("shot_id", "?"))
        for shot in shots
        if DIGIT_PATTERN.search(str(shot.get("visual", "")))
    ]
    gates.append(
        _result(
            "G4-2",
            not digit_visuals,
            "无阿拉伯数字" if not digit_visuals else "含数字：" + ",".join(digit_visuals),
        )
    )
    repeats = [
        str(shots[index].get("shot_id", "?"))
        for index in range(1, len(shots))
        if _norm(str(shots[index].get("visual", "")))
        == _norm(str(shots[index - 1].get("visual", "")))
    ]
    gates.append(
        _result(
            "G4-3",
            not repeats,
            "相邻画面不重复" if not repeats else "重复：" + ",".join(repeats),
        )
    )

    missing_numbers = []
    for shot, row in zip(shots, lines, strict=False):
        voice = _norm(str(shot.get("voiceover", "")))
        if any(token not in voice for token in row["numbers"]):
            missing_numbers.append(row["shot_id"])
    gates.append(
        _result(
            "G5-1",
            not missing_numbers,
            "数字全保留" if not missing_numbers else "缺数字：" + ",".join(missing_numbers),
        )
    )
    all_voice = "".join(_norm(str(shot.get("voiceover", ""))) for shot in shots)
    missing_keep = [item for item in facts["must_keep"] if _norm(item) not in all_voice]
    gates.append(
        _result(
            "G5-2",
            not missing_keep,
            "必保词组齐全" if not missing_keep else "缺失：" + "、".join(missing_keep),
        )
    )
    known = {source["id"] for source in facts["sources"]}
    cited = output.get("source_ids", [])
    gates.append(
        _result(
            "G5-3",
            isinstance(cited, list) and bool(cited) and all(item in known for item in cited),
            f"引用 {len(cited) if isinstance(cited, list) else 0} 份",
        )
    )

    title = str(output["title"]).strip()
    banned = [term for term in spec.DEFAULT_BANNED_TERMS if term in title]
    gates.append(
        _result(
            "G6-1",
            spec.TITLE_MIN <= len(title) <= spec.TITLE_MAX and not banned,
            f"标题 {len(title)} 字",
        )
    )
    summary = str(output["summary"]).strip()
    gates.append(
        _result(
            "G6-2",
            spec.LIMITS["summary"][0] <= len(summary) <= spec.LIMITS["summary"][1],
            f"摘要 {len(summary)} 字",
        )
    )
    missing_anchors = [item for item in facts["anchors"] if item not in summary]
    gates.append(
        _result(
            "G6-3",
            not missing_anchors,
            "锚点齐全" if not missing_anchors else "缺：" + "；".join(missing_anchors),
        )
    )

    check_range, risk_range = spec.LIMITS["checks"], spec.LIMITS["risks"]
    check_len, risk_len = spec.LIMITS["check_text"], spec.LIMITS["risk_text"]
    checks = output["checks"]
    risks = output["risks"]
    checks_ok = check_range[0] <= len(checks) <= check_range[1] and all(
        check_len[0] <= len(item.strip()) <= check_len[1] for item in checks
    )
    risks_ok = risk_range[0] <= len(risks) <= risk_range[1] and all(
        risk_len[0] <= len(item.strip()) <= risk_len[1] for item in risks
    )
    gates.append(
        _result("G7-1", checks_ok and risks_ok, f"checks {len(checks)} / risks {len(risks)}")
    )
    table_rows = sum(1 for line in storyboard_md.splitlines() if line.startswith("| S-"))
    gates.append(
        _result("G7-2", table_rows == len(shots), f"表格 {table_rows} 行 / 镜头 {len(shots)}")
    )
    return gates

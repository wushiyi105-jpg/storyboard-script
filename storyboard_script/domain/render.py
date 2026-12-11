"""Markdown storyboard and plain voiceover rendering."""
from __future__ import annotations

from typing import Any

from storyboard_script.domain import spec


def _clock(value: float) -> str:
    minutes = int(value // 60)
    seconds = value - minutes * 60
    return f"{minutes:02d}:{seconds:04.1f}"


def render_storyboard(
    facts: dict[str, Any],
    output: dict[str, Any],
    gates: list[dict[str, Any]],
    report_id: str,
) -> str:
    lines = [
        f"# 分镜脚本 · {output['title']}",
        "",
        f"- 报告编号：{report_id}",
        f"- 渠道 / 画幅：{facts['channel']} / {facts['aspect']}",
        f"- 语速：{facts['speech_rate']} 字每秒；目标 {facts['target_seconds']:.1f} 秒",
        f"- 结论：{facts['verdict_label']}，"
        f"预计 {facts['total_seconds']:.1f} 秒（容差 ±{facts['tolerance_seconds']:.1f} 秒）",
        "",
        "## 1 分镜结论",
        "",
        output["summary"],
        "",
        "## 2 原稿与时长测算",
        "",
        f"全稿 {facts['total_chars']} 字，拆成 {facts['line_count']} 行，"
        f"按每秒 {facts['speech_rate']} 字估算合计 {facts['total_seconds']:.1f} 秒。",
        "",
        "| 行 | 字数 | 秒数 | 起始 | 数字 | 原文 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in facts["lines"]:
        numbers = "、".join(row["numbers"]) or "—"
        lines.append(
            f"| {row['line_id']} | {row['chars']} | {row['seconds']:.1f} | "
            f"{_clock(row['start_seconds'])} | {numbers} | {row['text']} |"
        )
    lines.extend(
        [
            "",
            "## 3 分镜表",
            "",
            "| 镜号 | 景别 | 运镜 | 节奏 | 时长 | 转场 | 画面 | 字幕 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for shot in output["shots"]:
        lines.append(
            f"| {shot['shot_id']} | {shot['shot_type']} | {shot['camera_move']} | "
            f"{shot['pace']} | {float(shot['duration_seconds']):.1f}s | "
            f"{shot['transition']} | {shot['visual']} | {shot['subtitle']} |"
        )
    lines.extend(["", "## 4 口播稿", ""])
    for row, shot in zip(facts["lines"], output["shots"], strict=False):
        lines.append(
            f"**{shot['shot_id']}** {_clock(row['start_seconds'])}–{_clock(row['end_seconds'])} · "
            f"{shot['shot_type']} · {shot['camera_move']} · {shot['pace']}"
        )
        lines.append("")
        lines.append(shot["voiceover"])
        lines.append("")
        lines.append(f"表演提示：{shot['performance_note']}")
        lines.append("")
    lines.extend(["## 5 声音与节奏", ""])
    for shot in output["shots"]:
        lines.append(f"- {shot['shot_id']}（{shot['pace']}）：{shot['sfx_note']}")
    lines.extend(
        [
            "",
            f"全片预计 {facts['total_seconds']:.1f} 秒，目标 {facts['target_seconds']:.1f} 秒，"
            f"判定 {facts['verdict_label']}。",
            "",
            "## 6 标题与摘要（模型）",
            "",
            f"- 标题（{len(output['title'])} 字）：{output['title']}",
            f"- 摘要（{len(output['summary'])} 字）：见第 1 节",
            "",
            "## 7 校验与风险",
            "",
            "自检：",
            "",
        ]
    )
    lines.extend([f"- {item}" for item in output["checks"]])
    lines.extend(["", "风险：", ""])
    lines.extend([f"- {item}" for item in output["risks"]])
    passed = sum(1 for item in gates if item["passed"])
    lines.extend(["", f"门禁 {passed}/{len(gates)} 通过：", ""])
    lines.extend(
        [
            f"- {item['gate']} {'通过' if item['passed'] else '失败'}：{item['note']}"
            for item in gates
        ]
    )
    lines.extend(["", "## 8 来源与限制", ""])
    for source in facts["sources"]:
        lines.append(
            f"- {source['id']} {source['name']}（{source['version']} · {source['kind']}）："
            f"{source['text'] or '无摘录'}"
        )
    lines.extend(
        [
            "",
            f"- 规则版本：{spec.POLICY_VERSION}；口播逐字保留原文，时长由程序按字数测算。",
            "- 样例若为合成数据，仅用于链路验证，不代表真实拍摄执行结果。",
            "",
        ]
    )
    return "\n".join(lines)


def render_voiceover(facts: dict[str, Any], output: dict[str, Any]) -> str:
    lines = [
        f"口播稿 · {output['title']}",
        f"{facts['channel']} / {facts['aspect']} / 预计 {facts['total_seconds']:.1f} 秒",
        "",
    ]
    for row, shot in zip(facts["lines"], output["shots"], strict=False):
        lines.append(
            f"{shot['shot_id']} {_clock(row['start_seconds'])}–{_clock(row['end_seconds'])}"
            f"（{row['seconds']:.1f} 秒｜{shot['shot_type']}｜"
            f"{shot['camera_move']}｜{shot['pace']}）"
        )
        lines.append(f"口播：{shot['voiceover']}")
        lines.append(f"字幕：{shot['subtitle']}")
        lines.append("")
    return "\n".join(lines)

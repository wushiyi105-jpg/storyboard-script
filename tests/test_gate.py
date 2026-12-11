"""Gate tests for storyboard_script: 22 checks."""
from __future__ import annotations

import copy
import json
from typing import Any

from storyboard_script.domain import spec
from storyboard_script.domain.gate import run_gates
from storyboard_script.domain.render import render_storyboard
from tests.fixture_model import build_output

REPORT_ID = "SB-TEST000001"


def _gates(facts: dict, output: dict, storyboard: str | None = None) -> list[dict[str, Any]]:
    board = storyboard if storyboard is not None else render_storyboard(
        facts, output, [], REPORT_ID
    )
    return run_gates(facts, output, board)


def _failed(facts: dict, output: dict, gate: str, storyboard: str | None = None) -> bool:
    result = _gates(facts, output, storyboard)
    return any(item["gate"] == gate and not item["passed"] for item in result)


def _output(facts: dict) -> dict[str, Any]:
    return copy.deepcopy(build_output(facts))


def test_all_gates_pass_on_fixture(facts: dict) -> None:
    result = _gates(facts, _output(facts))
    assert len(result) == len(spec.CHECK_LABELS) == 22
    assert all(item["passed"] for item in result), [item for item in result if not item["passed"]]


def test_g1_1_shot_count(facts: dict) -> None:
    output = _output(facts)
    output["shots"] = output["shots"][:2]
    assert _failed(facts, output, "G1-1")


def test_g1_2_shot_id_mismatch(facts: dict) -> None:
    output = _output(facts)
    output["shots"][2]["shot_id"] = "S-09"
    assert _failed(facts, output, "G1-2")


def test_g1_2_shot_order_swapped(facts: dict) -> None:
    output = _output(facts)
    output["shots"][0], output["shots"][1] = output["shots"][1], output["shots"][0]
    assert _failed(facts, output, "G1-2")


def test_g1_3_bad_shot_type(facts: dict) -> None:
    output = _output(facts)
    output["shots"][0]["shot_type"] = "航拍"
    assert _failed(facts, output, "G1-3")


def test_g1_3_bad_pace(facts: dict) -> None:
    output = _output(facts)
    output["shots"][1]["pace"] = "turbo"
    assert _failed(facts, output, "G1-3")


def test_g1_4_missing_shot(facts: dict) -> None:
    output = _output(facts)
    output["shots"].pop()
    assert _failed(facts, output, "G1-4")


def test_g2_1_voiceover_rewritten(facts: dict) -> None:
    output = _output(facts)
    output["shots"][1]["voiceover"] = "这一批只做四百斤，采完就收工。"
    assert _failed(facts, output, "G2-1")


def test_g2_2_full_concat_mismatch(facts: dict) -> None:
    output = _output(facts)
    output["shots"][0]["voiceover"] = "清晨五点，山雾还没散。"
    assert _failed(facts, output, "G2-2")


def test_g2_3_subtitle_too_long(facts: dict) -> None:
    output = _output(facts)
    output["shots"][0]["subtitle"] = output["shots"][0]["voiceover"].replace(" ", "")[:21]
    assert _failed(facts, output, "G2-3")


def test_g2_3_subtitle_fabricated(facts: dict) -> None:
    output = _output(facts)
    output["shots"][5]["subtitle"] = "点击下方链接"
    assert _failed(facts, output, "G2-3")


def test_g3_1_duration_changed(facts: dict) -> None:
    output = _output(facts)
    output["shots"][0]["duration_seconds"] = 9.9
    assert _failed(facts, output, "G3-1")
    assert _failed(facts, output, "G3-2")


def test_g3_3_total_not_program(facts: dict) -> None:
    output = _output(facts)
    output["total_seconds"] = 30.0
    assert _failed(facts, output, "G3-3")
    assert _failed(facts, output, "G3-2")


def test_g3_4_pacing_mismatch(facts: dict) -> None:
    output = _output(facts)
    output["pacing"] = "over"
    assert _failed(facts, output, "G3-4")


def test_g4_1_visual_too_short(facts: dict) -> None:
    output = _output(facts)
    output["shots"][2]["visual"] = "茶锅"
    assert _failed(facts, output, "G4-1")


def test_g4_2_visual_with_digit(facts: dict) -> None:
    output = _output(facts)
    output["shots"][2]["visual"] = "灶膛火光映在 35 厘米的铁锅边缘，热气升起"
    assert _failed(facts, output, "G4-2")


def test_g4_3_adjacent_duplicate_visual(facts: dict) -> None:
    output = _output(facts)
    output["shots"][1]["visual"] = output["shots"][0]["visual"]
    assert _failed(facts, output, "G4-3")


def test_g5_1_number_dropped(facts: dict) -> None:
    output = _output(facts)
    output["shots"][0]["voiceover"] = output["shots"][0]["voiceover"].replace("1200", "很高")
    assert _failed(facts, output, "G5-1")
    assert _failed(facts, output, "G2-1")


def test_g5_2_must_keep_missing(facts: dict) -> None:
    output = _output(facts)
    output["shots"][1]["voiceover"] = "这一批只做 400 斤，采完就停手。".replace("400 斤", "四百斤")
    assert _failed(facts, output, "G5-2")


def test_g5_3_unknown_source(facts: dict) -> None:
    output = _output(facts)
    output["source_ids"] = ["SRC-99"]
    assert _failed(facts, output, "G5-3")


def test_g6_1_title_banned_term(facts: dict) -> None:
    output = _output(facts)
    output["title"] = "最好的茶铺短片"
    assert _failed(facts, output, "G6-1")


def test_g6_2_summary_too_short(facts: dict) -> None:
    output = _output(facts)
    output["summary"] = "六个镜头按流程推进。"
    assert _failed(facts, output, "G6-2")


def test_g6_3_anchor_missing(facts: dict) -> None:
    output = _output(facts)
    output["summary"] = output["summary"].replace("全稿 93 字", "全片九十三字")
    assert _failed(facts, output, "G6-3")


def test_g7_1_checks_too_few(facts: dict) -> None:
    output = _output(facts)
    output["checks"] = output["checks"][:1]
    assert _failed(facts, output, "G7-1")


def test_g7_1_risk_too_short(facts: dict) -> None:
    output = _output(facts)
    output["risks"][0] = "光线不稳"
    assert _failed(facts, output, "G7-1")


def test_g7_2_table_rows_mismatch(facts: dict) -> None:
    output = _output(facts)
    assert _failed(facts, output, "G7-2", storyboard="# 分镜脚本\n\n无表格\n")


def test_gate_labels_are_complete() -> None:
    assert len(set(spec.CHECK_LABELS)) == 22
    assert set(spec.CHECK_LABELS) == {
        f"G{group}-{index}"
        for group, count in ((1, 4), (2, 3), (3, 4), (4, 3), (5, 3), (6, 3), (7, 2))
        for index in range(1, count + 1)
    }


def test_json_roundtrip_keeps_gate_shape(facts: dict) -> None:
    gates = _gates(facts, _output(facts))
    assert json.loads(json.dumps(gates, ensure_ascii=False))[0]["gate"] == "G1-1"



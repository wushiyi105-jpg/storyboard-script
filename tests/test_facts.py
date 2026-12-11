"""Facts layer tests for storyboard_script."""
from __future__ import annotations

import pytest

from storyboard_script.domain.facts import (
    FactsError,
    compute_facts,
    count_chars,
    numbers_in,
    parse_lines,
)


def test_parse_lines_drops_blank_lines() -> None:
    assert parse_lines("一\n\n  \n二\n") == ["一", "二"]


def test_parse_lines_handles_crlf() -> None:
    assert parse_lines("一\r\n二\r\n") == ["一", "二"]


def test_count_chars_counts_cjk_and_tokens() -> None:
    assert count_chars("海拔 1200 米") == 4
    assert count_chars("只有中文四个字") == 7


def test_numbers_in_keeps_order_and_percent() -> None:
    assert numbers_in("从 48 小时到 12 小时，提升 75%") == ("48", "12", "75%")


def test_line_ids_are_sequential(facts: dict) -> None:
    assert [row["line_id"] for row in facts["lines"]] == [f"L-0{i}" for i in range(1, 7)]
    assert [row["shot_id"] for row in facts["lines"]] == [f"S-0{i}" for i in range(1, 7)]


def test_chars_and_seconds_match_rate(facts: dict) -> None:
    assert facts["speech_rate"] == 4.2
    assert facts["lines"][0]["chars"] == 27
    assert facts["lines"][0]["seconds"] == 6.4


def test_offsets_are_cumulative(facts: dict) -> None:
    assert facts["lines"][0]["start_seconds"] == 0.0
    assert facts["lines"][1]["start_seconds"] == facts["lines"][0]["seconds"]
    assert facts["lines"][-1]["end_seconds"] == facts["total_seconds"]


def test_total_chars_and_seconds(facts: dict) -> None:
    assert facts["total_chars"] == 93
    assert facts["total_seconds"] == 22.2


def test_verdict_on_target(facts: dict) -> None:
    assert facts["target_seconds"] == 22.0
    assert facts["tolerance_seconds"] == 2.6
    assert facts["verdict"] == "on_target"


def test_verdict_over_and_under(case: dict) -> None:
    case["facts"]["target_seconds"] = 10
    assert compute_facts(case)["verdict"] == "over"
    case["facts"]["target_seconds"] = 40
    assert compute_facts(case)["verdict"] == "under"


def test_anchors_are_fixed_text(facts: dict) -> None:
    assert facts["anchors"] == [
        "全稿 93 字",
        "共 6 个镜头",
        "预计 22.2 秒",
        "目标 22.0 秒",
        "判定 达标",
    ]


def test_must_keep_missing_is_rejected(case: dict) -> None:
    case["facts"]["must_keep"] = ["不存在词组"]
    with pytest.raises(FactsError, match="must_keep"):
        compute_facts(case)


def test_source_id_prefix_and_uniqueness(case: dict) -> None:
    case["sources"][0]["id"] = "BAD-01"
    with pytest.raises(FactsError, match="SRC-"):
        compute_facts(case)
    case["sources"][0]["id"] = "SRC-01"
    case["sources"][1]["id"] = "SRC-01"
    with pytest.raises(FactsError, match="duplicate"):
        compute_facts(case)


def test_source_kind_must_be_known(case: dict) -> None:
    case["sources"][0]["kind"] = "blog"
    with pytest.raises(FactsError, match="kind"):
        compute_facts(case)


def test_constraints_are_validated(case: dict) -> None:
    case["facts"]["speech_rate"] = 12
    with pytest.raises(FactsError, match="speech_rate"):
        compute_facts(case)
    case["facts"]["speech_rate"] = 4.2
    case["facts"]["tolerance_ratio"] = 0.9
    with pytest.raises(FactsError, match="tolerance_ratio"):
        compute_facts(case)
    case["facts"]["tolerance_ratio"] = 0.1
    case["facts"]["aspect"] = "21:9"
    with pytest.raises(FactsError, match="aspect"):
        compute_facts(case)


def test_allowed_numbers_cover_counts(facts: dict) -> None:
    allowed = facts["allowed_numbers"]
    for token in ("93", "22.2", "6", "1200", "400", "80", "40", "30", "7"):
        assert token in allowed


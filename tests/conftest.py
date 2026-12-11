"""Shared fixtures for storyboard_script tests."""
from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from storyboard_script.domain.facts import compute_facts
from storyboard_script.domain.store import Store
from tests.fixture_model import StubModel

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = ROOT / "examples" / "storyboard-script-case.json"


@pytest.fixture(scope="session")
def sample_case() -> dict[str, Any]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


@pytest.fixture()
def case(sample_case: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(sample_case)


@pytest.fixture()
def facts(case: dict[str, Any]) -> dict[str, Any]:
    return compute_facts(case)


@pytest.fixture()
def stub() -> Iterator[StubModel]:
    with StubModel() as server:
        yield server


@pytest.fixture()
def store(tmp_path: Path) -> Iterator[Store]:
    store = Store(tmp_path / "storyboard.sqlite3")
    try:
        yield store
    finally:
        store.close()

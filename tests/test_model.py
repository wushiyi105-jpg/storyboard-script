"""Model layer tests for storyboard_script."""
from __future__ import annotations

import json
import urllib.error

import pytest

from storyboard_script.domain import model
from storyboard_script.domain.model import (
    ModelConfigError,
    ModelHTTPError,
    ModelOutputError,
    ModelTimeoutError,
    build_messages,
    parse_output,
)
from tests.fixture_model import build_output


def test_messages_carry_hard_facts(facts: dict) -> None:
    messages = build_messages(facts)
    assert messages[0]["role"] == "system"
    payload = json.loads(messages[1]["content"])
    assert payload["total_seconds"] == 22.2
    assert payload["verdict"] == "on_target"
    assert len(payload["lines"]) == 6
    assert payload["lines"][0]["seconds"] == 6.4
    assert payload["anchors"][0] == "全稿 93 字"
    assert payload["output_schema"]["source_ids"] == ["SRC-01"]


def test_system_prompt_states_verbatim_rule() -> None:
    prompt = model.SYSTEM_PROMPT
    assert "逐字复制" in prompt
    assert "duration_seconds" in prompt
    assert "阿拉伯数字" in prompt


def test_parse_output_accepts_fixture(facts: dict) -> None:
    output = parse_output(json.dumps(build_output(facts), ensure_ascii=False))
    assert output["pacing"] == "on_target"
    assert len(output["shots"]) == 6
    assert output["source_ids"] == ["SRC-01", "SRC-02"]


def test_parse_output_rejects_non_json() -> None:
    with pytest.raises(ModelOutputError, match="not JSON"):
        parse_output("这不是 JSON")


def test_parse_output_rejects_missing_field(facts: dict) -> None:
    payload = build_output(facts)
    payload.pop("risks")
    with pytest.raises(ModelOutputError, match="risks"):
        parse_output(json.dumps(payload, ensure_ascii=False))


def test_parse_output_rejects_bad_pacing(facts: dict) -> None:
    payload = build_output(facts)
    payload["pacing"] = "close"
    with pytest.raises(ModelOutputError, match="pacing"):
        parse_output(json.dumps(payload, ensure_ascii=False))


def test_parse_output_rejects_shot_field_types(facts: dict) -> None:
    payload = build_output(facts)
    payload["shots"][0]["duration_seconds"] = "6.4"
    with pytest.raises(ModelOutputError, match="duration_seconds"):
        parse_output(json.dumps(payload, ensure_ascii=False))
    payload = build_output(facts)
    payload["shots"][0].pop("visual")
    with pytest.raises(ModelOutputError, match="missing visual"):
        parse_output(json.dumps(payload, ensure_ascii=False))


def test_transport_requires_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("BASE_URL", "API_KEY", "MODEL"):
        monkeypatch.delenv(getattr(model, f"ENV_{name}"), raising=False)
    transport = model.HttpTransport()
    with pytest.raises(ModelConfigError, match="model not configured"):
        transport.ensure_ready()


def test_transport_calls_stub_once(stub, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(model.ENV_BASE_URL, stub.base_url)
    monkeypatch.setenv(model.ENV_API_KEY, "test-key")
    monkeypatch.setenv(model.ENV_MODEL, "stub-model")
    transport = model.HttpTransport(timeout=5)
    content = transport.complete([
        {"role": "system", "content": "stub"},
        {"role": "user", "content": "{}"},
    ])
    assert "choices" in json.loads(content) or content
    assert len(stub.requests) == 1
    assert stub.requests[0]["model"] == "stub-model"


def test_transport_maps_http_error(stub, monkeypatch: pytest.MonkeyPatch) -> None:
    stub.fail_status = 500
    monkeypatch.setenv(model.ENV_BASE_URL, stub.base_url)
    monkeypatch.setenv(model.ENV_API_KEY, "test-key")
    monkeypatch.setenv(model.ENV_MODEL, "stub-model")
    with pytest.raises(ModelHTTPError, match="500"):
        model.HttpTransport(timeout=5).complete([{"role": "user", "content": "{}"}])


def test_transport_maps_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(model.ENV_BASE_URL, "http://127.0.0.1:1/v1")
    monkeypatch.setenv(model.ENV_API_KEY, "test-key")
    monkeypatch.setenv(model.ENV_MODEL, "stub-model")

    def fake_urlopen(*_: object, **__: object) -> None:
        raise urllib.error.URLError(TimeoutError("timed out"))

    monkeypatch.setattr(model.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(ModelTimeoutError, match="timeout"):
        model.HttpTransport(timeout=1).complete([{"role": "user", "content": "{}"}])


def test_transport_rejects_bad_envelope(stub, monkeypatch: pytest.MonkeyPatch) -> None:
    stub.raw_content = "null"
    monkeypatch.setenv(model.ENV_BASE_URL, stub.base_url)
    monkeypatch.setenv(model.ENV_API_KEY, "test-key")
    monkeypatch.setenv(model.ENV_MODEL, "stub-model")
    content = model.HttpTransport(timeout=5).complete([{"role": "user", "content": "{}"}])
    assert content == "null"
    with pytest.raises(ModelOutputError, match="object"):
        parse_output(content)


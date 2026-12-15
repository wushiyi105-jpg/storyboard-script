"""Single-row BYOK settings with per-operation effective configuration.

External environment values win over saved SQLite values field by field. Saved
values are never copied into ``os.environ``: a run reads one immutable snapshot
and passes it to the transport, so a later settings change cannot mutate an
in-flight request or leak a saved key into an explicitly supplied environment.
"""

from __future__ import annotations

import base64
import contextlib
import datetime
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from storyboard_script.domain.model import (
    ENV_API_KEY,
    ENV_BASE_URL,
    ENV_MODEL,
    ENV_TIMEOUT,
    ModelConfig,
    ModelConfigError,
    ModelTimeoutError,
    probe_model,
)

MASK = 0x5A
SECRET = "storyboard-script-local-settings-v1"
DEFAULT_TIMEOUT = 20.0

SCHEMA = """
CREATE TABLE IF NOT EXISTS storyboard_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    base_url TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    api_key TEXT NOT NULL DEFAULT '',
    timeout REAL NOT NULL DEFAULT 20.0,
    updated_at TEXT NOT NULL
);
"""


def settings_path() -> Path:
    return Path(os.environ.get("STORYBOARD_SCRIPT_DB", "build/storyboard-script.sqlite3"))


def _db_path() -> Path:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _encrypt(value: str) -> str:
    if not value:
        return ""
    key = hashlib.sha256(SECRET.encode("utf-8")).digest()
    raw = bytes(
        byte ^ key[index % len(key)] ^ MASK for index, byte in enumerate(value.encode("utf-8"))
    )
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decrypt(value: str) -> str:
    if not value:
        return ""
    key = hashlib.sha256(SECRET.encode("utf-8")).digest()
    raw = base64.urlsafe_b64decode(value.encode("ascii"))
    return bytes(byte ^ key[index % len(key)] ^ MASK for index, byte in enumerate(raw)).decode(
        "utf-8"
    )


def _mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 4:
        return "****"
    return f"****{key[-4:]}"


@contextlib.contextmanager
def _connect():
    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(storyboard_settings)")}
        if "timeout" not in existing:
            conn.execute(
                "ALTER TABLE storyboard_settings ADD COLUMN timeout REAL NOT NULL DEFAULT 20.0"
            )
        yield conn
        conn.commit()
    finally:
        conn.close()


def _stored() -> dict[str, Any]:
    """Raw saved values; no environment fallback."""
    with _connect() as conn:
        row = conn.execute("SELECT * FROM storyboard_settings WHERE id = 1").fetchone()
    if row is None:
        return {
        "base_url": "",
        "model": "",
        "api_key": "",
        "timeout": DEFAULT_TIMEOUT,
        "updated_at": "",
    }
    return {
        "base_url": row["base_url"],
        "model": row["model"],
        "api_key": _decrypt(row["api_key"]),
        "timeout": float(row["timeout"] or DEFAULT_TIMEOUT),
        "updated_at": row["updated_at"],
    }


def _env_timeout() -> float | None:
    raw = os.environ.get(ENV_TIMEOUT, "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise ModelConfigError(f"{ENV_TIMEOUT} must be numeric") from exc
    if value <= 0:
        raise ModelConfigError(f"{ENV_TIMEOUT} must be positive")
    return value


def effective_config() -> ModelConfig:
    """Resolve one immutable configuration; external env wins over SQLite per field."""
    stored = _stored()
    env_url = os.environ.get(ENV_BASE_URL, "").strip()
    env_model = os.environ.get(ENV_MODEL, "").strip()
    env_key = os.environ.get(ENV_API_KEY, "").strip()
    env_timeout = _env_timeout()

    base_url = env_url or stored["base_url"]
    model = env_model or stored["model"]
    api_key = env_key or stored["api_key"]
    timeout = env_timeout if env_timeout is not None else stored["timeout"]
    return ModelConfig(
        base_url=base_url.rstrip("/"),
        model=model,
        api_key=api_key,
        timeout=timeout,
        sources={
            "base_url": "env" if env_url else ("sqlite" if stored["base_url"] else "none"),
            "model": "env" if env_model else ("sqlite" if stored["model"] else "none"),
            "api_key": "env" if env_key else ("sqlite" if stored["api_key"] else "none"),
            "timeout": (
                "env"
                if env_timeout is not None
                else ("sqlite" if stored["updated_at"] else "default")
            ),
        },
    )


def load_settings() -> dict[str, Any]:
    """Effective view including the full key, for runtime callers and tests."""
    current = effective_config()
    stored = _stored()
    return {
        "base_url": current.base_url,
        "model": current.model,
        "api_key": current.api_key,
        "timeout": current.timeout,
        "key_masked": _mask(current.api_key),
        "source": current.sources["api_key"],
        "updated_at": stored["updated_at"],
    }


def settings_view() -> dict[str, Any]:
    current = effective_config()
    stored = _stored()
    return {
        "base_url": current.base_url,
        "model": current.model,
        "timeout": current.timeout,
        "key_masked": _mask(current.api_key),
        "has_key": bool(current.api_key),
        "has_api_key": bool(current.api_key),
        "source": current.sources["api_key"],
        "fields": dict(current.sources),
        "updated_at": stored["updated_at"],
    }


def apply_env() -> dict[str, Any]:
    """Compatibility no-op: saved settings are never written into the process env."""
    return settings_view()


def save_settings(
    base_url: str,
    model: str,
    api_key: str,
    timeout: float | None = None,
) -> dict[str, Any]:
    base_url = (base_url or "").strip().rstrip("/")
    model = (model or "").strip()
    api_key = (api_key or "").strip()
    if not base_url or not base_url.startswith(("http://", "https://")):
        raise ModelConfigError("base_url must start with http:// or https://")
    if not model:
        raise ModelConfigError("model name is required")
    stored = _stored()
    if not api_key:
        api_key = stored["api_key"]
    if not api_key:
        raise ModelConfigError("api_key is required on first save")
    if timeout is None:
        timeout = stored["timeout"] if stored["updated_at"] else DEFAULT_TIMEOUT
    if not isinstance(timeout, (int, float)) or float(timeout) <= 0:
        raise ModelConfigError("timeout must be a positive number")
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO storyboard_settings (id, base_url, model, api_key, timeout, updated_at)
            VALUES (1,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                base_url=excluded.base_url, model=excluded.model,
                api_key=excluded.api_key, timeout=excluded.timeout,
                updated_at=excluded.updated_at
            """,
            (base_url, model, _encrypt(api_key), float(timeout), now),
        )
    return settings_view()


def clear_key() -> dict[str, Any]:
    """Clear only the saved application key; keep address/model and any external key."""
    with _connect() as conn:
        conn.execute("UPDATE storyboard_settings SET api_key = '' WHERE id = 1")
    return settings_view()


def probe_saved() -> dict[str, Any]:
    try:
        result = probe_model()
    except ModelConfigError as exc:
        return {"status": "config", "detail": str(exc)}
    except ModelTimeoutError as exc:
        return {"status": "timeout", "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001 - surface transport errors to the UI
        return {"status": "error", "detail": f"{type(exc).__name__}: {exc}"}
    return {"status": "ok", "detail": result["detail"], "requests": result["requests"]}


def dump_view() -> str:
    return json.dumps(settings_view(), ensure_ascii=False, sort_keys=True)


__all__ = [
    "apply_env",
    "clear_key",
    "dump_view",
    "effective_config",
    "load_settings",
    "probe_saved",
    "save_settings",
    "settings_view",
]
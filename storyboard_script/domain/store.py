"""SQLite persistence for storyboard_script."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any

ENV_DB = "STORYBOARD_SCRIPT_DB"
DEFAULT_DB = Path("build") / "storyboard-script.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS storyboard_sheets (
    report_id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    title TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    shot_count INTEGER NOT NULL,
    total_seconds REAL NOT NULL,
    verdict TEXT NOT NULL,
    payload TEXT NOT NULL,
    facts TEXT NOT NULL,
    gates TEXT NOT NULL,
    storyboard TEXT NOT NULL,
    voiceover TEXT NOT NULL,
    proof TEXT NOT NULL,
    edits TEXT NOT NULL,
    agent_plan TEXT NOT NULL DEFAULT '{}',
    plan_sha256 TEXT NOT NULL DEFAULT '',
    final_sha256 TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
"""


def default_db_path() -> Path:
    return Path(os.environ.get(ENV_DB, str(DEFAULT_DB)))


class Store:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else default_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        existing = {
            row["name"] for row in self.conn.execute("PRAGMA table_info(storyboard_sheets)")
        }
        for column, ddl in (
            ("agent_plan", "TEXT NOT NULL DEFAULT '{}'"),
            ("plan_sha256", "TEXT NOT NULL DEFAULT ''"),
            ("final_sha256", "TEXT NOT NULL DEFAULT ''"),
        ):
            if column not in existing:
                self.conn.execute(f"ALTER TABLE storyboard_sheets ADD COLUMN {column} {ddl}")
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def save(self, record: dict[str, Any]) -> None:
        self.conn.execute(
            """
            INSERT INTO storyboard_sheets (
                report_id, case_id, title, input_sha256, version, status, shot_count,
                total_seconds, verdict, payload, facts, gates, storyboard, voiceover,
                proof, edits, agent_plan, plan_sha256, final_sha256, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(report_id) DO UPDATE SET
                title=excluded.title,
                version=excluded.version,
                status=excluded.status,
                shot_count=excluded.shot_count,
                total_seconds=excluded.total_seconds,
                verdict=excluded.verdict,
                payload=excluded.payload,
                gates=excluded.gates,
                storyboard=excluded.storyboard,
                voiceover=excluded.voiceover,
                proof=excluded.proof,
                edits=excluded.edits,
                agent_plan=excluded.agent_plan,
                plan_sha256=excluded.plan_sha256,
                final_sha256=excluded.final_sha256,
                updated_at=excluded.updated_at
            """,
            (
                record["report_id"],
                record["case_id"],
                record["title"],
                record["input_sha256"],
                record["version"],
                record["status"],
                record["shot_count"],
                record["total_seconds"],
                record["verdict"],
                json.dumps(record["payload"], ensure_ascii=False),
                json.dumps(record["facts"], ensure_ascii=False),
                json.dumps(record["gates"], ensure_ascii=False),
                record["storyboard"],
                record["voiceover"],
                record["proof"],
                json.dumps(record.get("edits", []), ensure_ascii=False),
                json.dumps(record.get("agent_plan", {}), ensure_ascii=False),
                record.get("plan_sha256", ""),
                record.get("final_sha256", ""),
                record["updated_at"],
            ),
        )
        self.conn.commit()

    def get(self, report_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM storyboard_sheets WHERE report_id = ?", (report_id,)
        ).fetchone()
        if row is None:
            return None
        return {
            "report_id": row["report_id"],
            "case_id": row["case_id"],
            "title": row["title"],
            "input_sha256": row["input_sha256"],
            "version": row["version"],
            "status": row["status"],
            "shot_count": row["shot_count"],
            "total_seconds": row["total_seconds"],
            "verdict": row["verdict"],
            "payload": json.loads(row["payload"]),
            "facts": json.loads(row["facts"]),
            "gates": json.loads(row["gates"]),
            "storyboard": row["storyboard"],
            "voiceover": row["voiceover"],
            "proof": row["proof"],
            "edits": json.loads(row["edits"]),
            "agent_plan": json.loads(row["agent_plan"] or "{}"),
            "plan_sha256": row["plan_sha256"],
            "final_sha256": row["final_sha256"],
            "updated_at": row["updated_at"],
        }

    def history(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT report_id, case_id, title, version, status, shot_count, total_seconds,
                   verdict, updated_at
            FROM storyboard_sheets ORDER BY updated_at DESC LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
        return [dict(row) for row in rows]

    def counts(self) -> dict[str, int]:
        total = self.conn.execute("SELECT COUNT(*) FROM storyboard_sheets").fetchone()[0]
        confirmed = self.conn.execute(
            "SELECT COUNT(*) FROM storyboard_sheets WHERE status = 'confirmed'"
        ).fetchone()[0]
        shots = self.conn.execute(
            "SELECT COALESCE(SUM(shot_count), 0) FROM storyboard_sheets"
        ).fetchone()[0]
        return {"sheets": int(total), "confirmed": int(confirmed), "shots": int(shots)}

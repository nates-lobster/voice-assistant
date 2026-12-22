"""Local single-file SQLite memory store using built-in `sqlite3`.

Design guarantees:
- Enables WAL mode and foreign keys so a future caregiver dashboard can read safely.
- Uses parameterized SQL queries everywhere.
- `patient_facts` can only be populated via explicit seeding/admin methods (`upsert_patient_fact`),
  never via live Gemini tool calls (see `care_assistant.memory.tools`).
- Zero external database servers, ORMs, or cloud dependencies.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from care_assistant.core.events import TranscriptTurn, utc_now_iso

SCHEMA_VERSION = 1

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS patient_facts (
    fact_key TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    fact_value TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'synthetic_seed',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    trigger_source TEXT NOT NULL,
    model_name TEXT,
    prompt_version TEXT,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transcript_turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    metadata_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_transcript_turns_session
    ON transcript_turns(session_id, id);

CREATE TABLE IF NOT EXISTS cognitive_checkins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    question_label TEXT NOT NULL,
    response_text TEXT NOT NULL,
    notes TEXT,
    recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cognitive_checkins_session
    ON cognitive_checkins(session_id, id);

CREATE TABLE IF NOT EXISTS session_summaries (
    session_id TEXT PRIMARY KEY REFERENCES sessions(session_id) ON DELETE CASCADE,
    summary_text TEXT NOT NULL,
    highlights_json TEXT,
    indicators_json TEXT,
    analyzer_model TEXT,
    created_at TEXT NOT NULL
);
"""


class SQLiteMemoryStore:
    """Single-file SQLite repository implementing `MemoryStore`."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def initialize(self) -> None:
        """Create database directory, enable WAL mode, and apply idempotent schema."""
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)
            conn.execute(
                """
                INSERT INTO schema_meta (key, value)
                VALUES ('schema_version', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (str(SCHEMA_VERSION),),
            )

    def get_schema_version(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM schema_meta WHERE key = 'schema_version'"
            ).fetchone()
        return int(row["value"]) if row else 0

    def upsert_patient_fact(
        self,
        fact_key: str,
        category: str,
        fact_value: str,
        *,
        source: str = "synthetic_seed",
    ) -> None:
        """Admin/seeding method only. NOT exposed as a live Gemini tool."""
        clean_key = fact_key.strip()
        clean_category = category.strip()
        clean_value = fact_value.strip()
        if not clean_key or not clean_category:
            raise ValueError("fact_key and category must be non-empty.")

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO patient_facts (fact_key, category, fact_value, source, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(fact_key) DO UPDATE SET
                    category = excluded.category,
                    fact_value = excluded.fact_value,
                    source = excluded.source,
                    updated_at = excluded.updated_at
                """,
                (clean_key, clean_category, clean_value, source.strip() or "synthetic_seed", utc_now_iso()),
            )

    def get_patient_fact(self, key: str) -> str | None:
        """Read a single verified static patient fact (read-only in live chat)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT fact_value FROM patient_facts WHERE fact_key = ?",
                (key.strip(),),
            ).fetchone()
        return str(row["fact_value"]) if row is not None else None

    def list_patient_facts(self, category: str | None = None) -> list[dict[str, Any]]:
        """List verified static patient facts optionally filtered by category."""
        with self._connect() as conn:
            if category is not None and category.strip():
                rows = conn.execute(
                    """
                    SELECT fact_key, category, fact_value, source, updated_at
                    FROM patient_facts
                    WHERE category = ?
                    ORDER BY fact_key ASC
                    """,
                    (category.strip(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT fact_key, category, fact_value, source, updated_at
                    FROM patient_facts
                    ORDER BY category ASC, fact_key ASC
                    """
                ).fetchall()
        return [dict(row) for row in rows]

    def start_session(
        self,
        session_id: str,
        trigger_source: str,
        model_name: str,
        prompt_version: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (
                    session_id, started_at, ended_at, trigger_source,
                    model_name, prompt_version, status
                )
                VALUES (?, ?, NULL, ?, ?, ?, 'active')
                """,
                (session_id, utc_now_iso(), trigger_source, model_name, prompt_version),
            )

    def end_session(self, session_id: str, status: str = "completed") -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET ended_at = ?, status = ?
                WHERE session_id = ?
                """,
                (utc_now_iso(), status, session_id),
            )

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT session_id, started_at, ended_at, trigger_source,
                       model_name, prompt_version, status
                FROM sessions
                WHERE session_id = ?
                """,
                (session_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def append_transcript(self, turn: TranscriptTurn) -> None:
        metadata_json = json.dumps(turn.metadata) if turn.metadata else None
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO transcript_turns (session_id, role, text, timestamp, metadata_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (turn.session_id, turn.role, turn.text, turn.timestamp, metadata_json),
            )

    def list_transcript_turns(self, session_id: str) -> list[TranscriptTurn]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT session_id, role, text, timestamp, metadata_json
                FROM transcript_turns
                WHERE session_id = ?
                ORDER BY id ASC
                """,
                (session_id,),
            ).fetchall()
        turns: list[TranscriptTurn] = []
        for row in rows:
            metadata = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
            turns.append(
                TranscriptTurn(
                    session_id=str(row["session_id"]),
                    role=str(row["role"]),
                    text=str(row["text"]),
                    timestamp=str(row["timestamp"]),
                    metadata=metadata,
                )
            )
        return turns

    def log_cognitive_checkin(
        self,
        session_id: str,
        category: str,
        question_label: str,
        response_text: str,
        notes: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cognitive_checkins (
                    session_id, category, question_label, response_text, notes, recorded_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    category.strip(),
                    question_label.strip(),
                    response_text.strip(),
                    notes.strip(),
                    utc_now_iso(),
                ),
            )

    def list_cognitive_checkins(self, session_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, session_id, category, question_label, response_text, notes, recorded_at
                FROM cognitive_checkins
                WHERE session_id = ?
                ORDER BY id ASC
                """,
                (session_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_session_summary(self, summary: dict[str, Any]) -> None:
        session_id = str(summary["session_id"])
        summary_text = str(summary.get("summary_text", ""))
        highlights_json = json.dumps(summary.get("highlights", []))
        indicators_json = json.dumps(summary.get("indicators", {}))
        analyzer_model = str(summary.get("analyzer_model", ""))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO session_summaries (
                    session_id, summary_text, highlights_json,
                    indicators_json, analyzer_model, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    summary_text = excluded.summary_text,
                    highlights_json = excluded.highlights_json,
                    indicators_json = excluded.indicators_json,
                    analyzer_model = excluded.analyzer_model,
                    created_at = excluded.created_at
                """,
                (
                    session_id,
                    summary_text,
                    highlights_json,
                    indicators_json,
                    analyzer_model,
                    utc_now_iso(),
                ),
            )

    def get_session_summary(self, session_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT session_id, summary_text, highlights_json,
                       indicators_json, analyzer_model, created_at
                FROM session_summaries
                WHERE session_id = ?
                """,
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "session_id": str(row["session_id"]),
            "summary_text": str(row["summary_text"]),
            "highlights": json.loads(row["highlights_json"]) if row["highlights_json"] else [],
            "indicators": json.loads(row["indicators_json"]) if row["indicators_json"] else {},
            "analyzer_model": str(row["analyzer_model"]),
            "created_at": str(row["created_at"]),
        }

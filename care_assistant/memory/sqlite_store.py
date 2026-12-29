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

SCHEMA_VERSION = 6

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

CREATE TABLE IF NOT EXISTS memory_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT REFERENCES sessions(session_id) ON DELETE SET NULL,
    proposed_key TEXT NOT NULL,
    category TEXT NOT NULL,
    proposed_value TEXT NOT NULL,
    confidence TEXT NOT NULL DEFAULT 'unverified',
    speaker_context TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    caregiver_note TEXT,
    created_at TEXT NOT NULL,
    reviewed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_memory_candidates_status
    ON memory_candidates(status, id);

CREATE TABLE IF NOT EXISTS assessment_runs (
    run_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    protocol_id TEXT NOT NULL,
    protocol_version TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    exchange_transcript_json TEXT,
    adherence_notes TEXT,
    current_phase_index INTEGER NOT NULL DEFAULT 0,
    phase_log_json TEXT NOT NULL DEFAULT '[]',
    resume_after TEXT
);

CREATE INDEX IF NOT EXISTS idx_assessment_runs_session
    ON assessment_runs(session_id, started_at);

CREATE INDEX IF NOT EXISTS idx_assessment_runs_protocol
    ON assessment_runs(protocol_id, started_at);

CREATE TABLE IF NOT EXISTS assessment_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES assessment_runs(run_id) ON DELETE CASCADE,
    protocol_id TEXT NOT NULL,
    protocol_version TEXT NOT NULL,
    scored_at TEXT NOT NULL,
    analyzer_model TEXT,
    metrics_json TEXT NOT NULL,
    rationale_json TEXT,
    summary_text TEXT
);

CREATE INDEX IF NOT EXISTS idx_assessment_scores_protocol
    ON assessment_scores(protocol_id, scored_at);

CREATE TABLE IF NOT EXISTS schedule_rules (
    rule_id TEXT PRIMARY KEY,
    task_type TEXT NOT NULL,
    protocol_id TEXT NOT NULL DEFAULT '',
    target_frequency TEXT NOT NULL DEFAULT '1/day',
    preferred_windows_json TEXT NOT NULL DEFAULT '[]',
    quiet_hours_json TEXT NOT NULL DEFAULT '{"start": "21:00", "end": "08:00"}',
    min_gap_minutes INTEGER NOT NULL DEFAULT 90,
    max_proactive_per_day INTEGER NOT NULL DEFAULT 3,
    priority INTEGER NOT NULL DEFAULT 50,
    enabled INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scheduled_jobs (
    job_id TEXT PRIMARY KEY,
    rule_id TEXT,
    task_type TEXT NOT NULL,
    protocol_id TEXT NOT NULL DEFAULT '',
    run_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempt_count INTEGER NOT NULL DEFAULT 0,
    priority INTEGER NOT NULL DEFAULT 50,
    context_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_scheduled_jobs_status_run
    ON scheduled_jobs(status, run_at);

CREATE TABLE IF NOT EXISTS interaction_preferences (
    pref_key TEXT PRIMARY KEY,
    pref_value_json TEXT NOT NULL DEFAULT '{}',
    rationale TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    acked_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_sync_outbox_pending
    ON sync_outbox(acked_at, id);

CREATE TABLE IF NOT EXISTS sync_state (
    device_id TEXT PRIMARY KEY,
    last_pulled_cursor TEXT NOT NULL DEFAULT '',
    last_synced_at TEXT
);

CREATE TABLE IF NOT EXISTS gallery_items (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    mime_type TEXT NOT NULL,
    file_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_gallery_items_kind
    ON gallery_items(kind, created_at);

CREATE TABLE IF NOT EXISTS caregiver_review_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT REFERENCES sessions(session_id) ON DELETE SET NULL,
    kind TEXT NOT NULL,
    urgency TEXT NOT NULL DEFAULT 'medium',
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    suggested_action TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'post_session',
    status TEXT NOT NULL DEFAULT 'pending',
    caregiver_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    reviewed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_caregiver_review_items_status
    ON caregiver_review_items(status, urgency, id);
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
        """Create database directory, enable WAL mode, and apply idempotent schema/migrations."""
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)
            self._migrate_assessment_runs_v3(conn)
            conn.execute(
                """
                INSERT INTO schema_meta (key, value)
                VALUES ('schema_version', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (str(SCHEMA_VERSION),),
            )

    @staticmethod
    def _migrate_assessment_runs_v3(conn: sqlite3.Connection) -> None:
        """Idempotently add v3 phase-tracking columns to pre-existing v2 databases."""
        existing_cols = {
            str(row["name"])
            for row in conn.execute("PRAGMA table_info(assessment_runs)").fetchall()
        }
        migrations = (
            ("current_phase_index", "INTEGER NOT NULL DEFAULT 0"),
            ("phase_log_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("resume_after", "TEXT"),
        )
        for col_name, col_def in migrations:
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE assessment_runs ADD COLUMN {col_name} {col_def}")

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

    def list_sessions(self, limit: int = 50) -> list[dict[str, Any]]:
        """List recent sessions ordered newest-first for caregiver review."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT session_id, started_at, ended_at, trigger_source,
                       model_name, prompt_version, status
                FROM sessions
                ORDER BY started_at DESC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
        return [dict(row) for row in rows]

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

    def list_session_summaries(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT session_id, summary_text, highlights_json,
                       indicators_json, analyzer_model, created_at
                FROM session_summaries
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
        return [
            {
                "session_id": str(row["session_id"]),
                "summary_text": str(row["summary_text"]),
                "highlights": json.loads(row["highlights_json"]) if row["highlights_json"] else [],
                "indicators": json.loads(row["indicators_json"]) if row["indicators_json"] else {},
                "analyzer_model": str(row["analyzer_model"]),
                "created_at": str(row["created_at"]),
            }
            for row in rows
        ]

    # --- Caregiver-reviewed memory candidates (supports unverified claims & delusions safely) ---

    def add_memory_candidate(
        self,
        *,
        session_id: str | None,
        proposed_key: str,
        category: str,
        proposed_value: str,
        confidence: str = "unverified",
        speaker_context: str = "",
    ) -> int:
        """Append an unverified memory candidate. Never modifies `patient_facts`."""
        clean_key = proposed_key.strip()
        clean_cat = category.strip() or "other"
        clean_val = proposed_value.strip()
        clean_conf = confidence.strip().lower() or "unverified"
        if clean_conf not in {"unverified", "low", "needs_context"}:
            clean_conf = "unverified"
        if not clean_key or not clean_val:
            raise ValueError("proposed_key and proposed_value must be non-empty.")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO memory_candidates (
                    session_id, proposed_key, category, proposed_value,
                    confidence, speaker_context, status, caregiver_note,
                    created_at, reviewed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 'pending', '', ?, NULL)
                """,
                (
                    session_id,
                    clean_key,
                    clean_cat,
                    clean_val,
                    clean_conf,
                    speaker_context.strip(),
                    utc_now_iso(),
                ),
            )
            return int(cur.lastrowid or 0)

    def list_memory_candidates(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status is not None and status.strip():
                rows = conn.execute(
                    """
                    SELECT id, session_id, proposed_key, category, proposed_value,
                           confidence, speaker_context, status, caregiver_note,
                           created_at, reviewed_at
                    FROM memory_candidates
                    WHERE status = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (status.strip().lower(), max(1, int(limit))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, session_id, proposed_key, category, proposed_value,
                           confidence, speaker_context, status, caregiver_note,
                           created_at, reviewed_at
                    FROM memory_candidates
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (max(1, int(limit)),),
                ).fetchall()
        return [dict(row) for row in rows]

    def review_memory_candidate(
        self,
        candidate_id: int,
        decision: str,
        *,
        caregiver_note: str = "",
        promote_to_fact: bool = False,
    ) -> None:
        """Caregiver-only review method. NOT exposed as a live Gemini tool."""
        clean_decision = decision.strip().lower()
        if clean_decision not in {"approved", "rejected", "contextualized"}:
            raise ValueError(
                f"Invalid review decision: {decision!r} (expected 'approved', 'rejected', or 'contextualized')."
            )
        now = utc_now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT proposed_key, category, proposed_value FROM memory_candidates WHERE id = ?",
                (int(candidate_id),),
            ).fetchone()
            if row is None:
                raise ValueError(f"Memory candidate {candidate_id} not found.")
            conn.execute(
                """
                UPDATE memory_candidates
                SET status = ?, caregiver_note = ?, reviewed_at = ?
                WHERE id = ?
                """,
                (clean_decision, caregiver_note.strip(), now, int(candidate_id)),
            )
            if clean_decision == "approved" and promote_to_fact:
                conn.execute(
                    """
                    INSERT INTO patient_facts (fact_key, category, fact_value, source, updated_at)
                    VALUES (?, ?, ?, 'caregiver_approved', ?)
                    ON CONFLICT(fact_key) DO UPDATE SET
                        category = excluded.category,
                        fact_value = excluded.fact_value,
                        source = excluded.source,
                        updated_at = excluded.updated_at
                    """,
                    (str(row["proposed_key"]), str(row["category"]), str(row["proposed_value"]), now),
                )

    # --- Protocol-agnostic cognitive/verbal assessment runs & longitudinal scores ---

    def start_assessment_run(
        self,
        *,
        run_id: str,
        session_id: str,
        protocol_id: str,
        protocol_version: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO assessment_runs (
                    run_id, session_id, protocol_id, protocol_version,
                    status, started_at, ended_at, exchange_transcript_json, adherence_notes
                )
                VALUES (?, ?, ?, ?, 'in_progress', ?, NULL, '[]', '')
                """,
                (run_id, session_id, protocol_id.strip(), protocol_version.strip(), utc_now_iso()),
            )

    def finish_assessment_run(
        self,
        *,
        run_id: str,
        status: str,
        exchange_transcript: list[dict[str, Any]],
        adherence_notes: str = "",
        phase_log: list[dict[str, Any]] | None = None,
        current_phase_index: int | None = None,
    ) -> None:
        clean_status = status.strip().lower()
        if clean_status not in {"completed", "aborted", "scored", "paused_for_delay"}:
            clean_status = "completed"
        sets = [
            "status = ?",
            "ended_at = ?",
            "exchange_transcript_json = ?",
            "adherence_notes = ?",
        ]
        params: list[Any] = [
            clean_status,
            utc_now_iso(),
            json.dumps(exchange_transcript),
            adherence_notes.strip(),
        ]
        if phase_log is not None:
            sets.append("phase_log_json = ?")
            params.append(json.dumps(phase_log))
        if current_phase_index is not None:
            sets.append("current_phase_index = ?")
            params.append(max(0, int(current_phase_index)))
        params.append(run_id)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE assessment_runs SET {', '.join(sets)} WHERE run_id = ?",
                params,
            )

    def update_assessment_run_phase(
        self,
        *,
        run_id: str,
        current_phase_index: int,
        phase_log: list[dict[str, Any]],
        status: str | None = None,
        resume_after: str | None = None,
        exchange_transcript: list[dict[str, Any]] | None = None,
        adherence_notes: str | None = None,
    ) -> None:
        sets = ["current_phase_index = ?", "phase_log_json = ?"]
        params: list[Any] = [max(0, int(current_phase_index)), json.dumps(phase_log)]
        if status is not None:
            clean_status = status.strip().lower()
            if clean_status not in {
                "in_progress",
                "paused_for_delay",
                "completed",
                "aborted",
                "scored",
            }:
                clean_status = "in_progress"
            sets.append("status = ?")
            params.append(clean_status)
        if resume_after is not None:
            sets.append("resume_after = ?")
            params.append(resume_after)
        if exchange_transcript is not None:
            sets.append("exchange_transcript_json = ?")
            params.append(json.dumps(exchange_transcript))
        if adherence_notes is not None:
            sets.append("adherence_notes = ?")
            params.append(adherence_notes.strip())
        params.append(run_id)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE assessment_runs SET {', '.join(sets)} WHERE run_id = ?",
                params,
            )

    @staticmethod
    def _row_to_assessment_run(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "run_id": str(row["run_id"]),
            "session_id": str(row["session_id"]),
            "protocol_id": str(row["protocol_id"]),
            "protocol_version": str(row["protocol_version"]),
            "status": str(row["status"]),
            "started_at": str(row["started_at"]),
            "ended_at": row["ended_at"],
            "exchange_transcript": json.loads(row["exchange_transcript_json"])
            if row["exchange_transcript_json"]
            else [],
            "adherence_notes": str(row["adherence_notes"] or ""),
            "current_phase_index": int(row["current_phase_index"] or 0),
            "phase_log": json.loads(row["phase_log_json"]) if row["phase_log_json"] else [],
            "resume_after": row["resume_after"],
        }

    def get_assessment_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT run_id, session_id, protocol_id, protocol_version,
                       status, started_at, ended_at, exchange_transcript_json,
                       adherence_notes, current_phase_index, phase_log_json, resume_after
                FROM assessment_runs
                WHERE run_id = ?
                """,
                (run_id.strip(),),
            ).fetchone()
        return self._row_to_assessment_run(row) if row is not None else None

    def list_assessment_runs(
        self,
        *,
        session_id: str | None = None,
        protocol_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if session_id is not None and session_id.strip():
            clauses.append("session_id = ?")
            params.append(session_id.strip())
        if protocol_id is not None and protocol_id.strip():
            clauses.append("protocol_id = ?")
            params.append(protocol_id.strip())
        if status is not None and status.strip():
            clauses.append("status = ?")
            params.append(status.strip().lower())
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT run_id, session_id, protocol_id, protocol_version,
                       status, started_at, ended_at, exchange_transcript_json,
                       adherence_notes, current_phase_index, phase_log_json, resume_after
                FROM assessment_runs
                {where_sql}
                ORDER BY started_at DESC
                """,
                params,
            ).fetchall()
        return [self._row_to_assessment_run(row) for row in rows]

    def save_assessment_score(self, score: dict[str, Any]) -> int:
        run_id = str(score["run_id"])
        protocol_id = str(score["protocol_id"])
        protocol_version = str(score.get("protocol_version", "1"))
        analyzer_model = str(score.get("analyzer_model", ""))
        metrics_json = json.dumps(score.get("metrics", {}))
        rationale_json = json.dumps(score.get("rationale", {}))
        summary_text = str(score.get("summary_text", ""))
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO assessment_scores (
                    run_id, protocol_id, protocol_version, scored_at,
                    analyzer_model, metrics_json, rationale_json, summary_text
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    protocol_id,
                    protocol_version,
                    utc_now_iso(),
                    analyzer_model,
                    metrics_json,
                    rationale_json,
                    summary_text,
                ),
            )
            conn.execute(
                "UPDATE assessment_runs SET status = 'scored' WHERE run_id = ?",
                (run_id,),
            )
            return int(cur.lastrowid or 0)

    def list_assessment_scores(
        self,
        *,
        protocol_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if protocol_id is not None and protocol_id.strip():
                rows = conn.execute(
                    """
                    SELECT id, run_id, protocol_id, protocol_version, scored_at,
                           analyzer_model, metrics_json, rationale_json, summary_text
                    FROM assessment_scores
                    WHERE protocol_id = ?
                    ORDER BY scored_at DESC, id DESC
                    LIMIT ?
                    """,
                    (protocol_id.strip(), max(1, int(limit))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, run_id, protocol_id, protocol_version, scored_at,
                           analyzer_model, metrics_json, rationale_json, summary_text
                    FROM assessment_scores
                    ORDER BY scored_at DESC, id DESC
                    LIMIT ?
                    """,
                    (max(1, int(limit)),),
                ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "run_id": str(row["run_id"]),
                "protocol_id": str(row["protocol_id"]),
                "protocol_version": str(row["protocol_version"]),
                "scored_at": str(row["scored_at"]),
                "analyzer_model": str(row["analyzer_model"] or ""),
                "metrics": json.loads(row["metrics_json"]) if row["metrics_json"] else {},
                "rationale": json.loads(row["rationale_json"]) if row["rationale_json"] else {},
                "summary_text": str(row["summary_text"] or ""),
            }
            for row in rows
        ]

    # --- Phase 4C: Schedule rules, scheduled jobs & adaptive interaction preferences ---

    def upsert_schedule_rule(self, rule: dict[str, Any]) -> None:
        """Create or update a caregiver-configured proactive schedule rule."""
        rule_id = str(rule["rule_id"]).strip()
        task_type = str(rule["task_type"]).strip()
        if not rule_id or not task_type:
            raise ValueError("rule_id and task_type must be non-empty.")
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO schedule_rules (
                    rule_id, task_type, protocol_id, target_frequency,
                    preferred_windows_json, quiet_hours_json, min_gap_minutes,
                    max_proactive_per_day, priority, enabled, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rule_id) DO UPDATE SET
                    task_type = excluded.task_type,
                    protocol_id = excluded.protocol_id,
                    target_frequency = excluded.target_frequency,
                    preferred_windows_json = excluded.preferred_windows_json,
                    quiet_hours_json = excluded.quiet_hours_json,
                    min_gap_minutes = excluded.min_gap_minutes,
                    max_proactive_per_day = excluded.max_proactive_per_day,
                    priority = excluded.priority,
                    enabled = excluded.enabled,
                    updated_at = excluded.updated_at
                """,
                (
                    rule_id,
                    task_type,
                    str(rule.get("protocol_id", "")).strip(),
                    str(rule.get("target_frequency", "1/day")).strip(),
                    json.dumps(rule.get("preferred_windows", [])),
                    json.dumps(rule.get("quiet_hours", {"start": "21:00", "end": "08:00"})),
                    max(0, int(rule.get("min_gap_minutes", 90))),
                    max(0, int(rule.get("max_proactive_per_day", 3))),
                    int(rule.get("priority", 50)),
                    1 if rule.get("enabled", True) else 0,
                    now,
                ),
            )

    def list_schedule_rules(self, *, enabled_only: bool = False) -> list[dict[str, Any]]:
        where_sql = "WHERE enabled = 1" if enabled_only else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT rule_id, task_type, protocol_id, target_frequency,
                       preferred_windows_json, quiet_hours_json, min_gap_minutes,
                       max_proactive_per_day, priority, enabled, updated_at
                FROM schedule_rules
                {where_sql}
                ORDER BY priority DESC, rule_id ASC
                """
            ).fetchall()
        return [
            {
                "rule_id": str(row["rule_id"]),
                "task_type": str(row["task_type"]),
                "protocol_id": str(row["protocol_id"] or ""),
                "target_frequency": str(row["target_frequency"]),
                "preferred_windows": json.loads(row["preferred_windows_json"] or "[]"),
                "quiet_hours": json.loads(row["quiet_hours_json"] or "{}"),
                "min_gap_minutes": int(row["min_gap_minutes"]),
                "max_proactive_per_day": int(row["max_proactive_per_day"]),
                "priority": int(row["priority"]),
                "enabled": bool(row["enabled"]),
                "updated_at": str(row["updated_at"]),
            }
            for row in rows
        ]

    def enqueue_scheduled_job(self, job: dict[str, Any]) -> None:
        job_id = str(job["job_id"]).strip()
        task_type = str(job["task_type"]).strip()
        if not job_id or not task_type:
            raise ValueError("job_id and task_type must be non-empty.")
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO scheduled_jobs (
                    job_id, rule_id, task_type, protocol_id, run_at, expires_at,
                    status, attempt_count, priority, context_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO NOTHING
                """,
                (
                    job_id,
                    job.get("rule_id"),
                    task_type,
                    str(job.get("protocol_id", "")).strip(),
                    str(job["run_at"]),
                    str(job["expires_at"]),
                    str(job.get("status", "pending")).strip().lower(),
                    max(0, int(job.get("attempt_count", 0))),
                    int(job.get("priority", 50)),
                    json.dumps(job.get("context", {})),
                    now,
                    now,
                ),
            )

    def update_scheduled_job(
        self,
        job_id: str,
        *,
        status: str | None = None,
        attempt_count: int | None = None,
        run_at: str | None = None,
        expires_at: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        sets = ["updated_at = ?"]
        params: list[Any] = [utc_now_iso()]
        if status is not None:
            clean = status.strip().lower()
            if clean not in {
                "pending",
                "triggered",
                "completed",
                "declined",
                "deferred",
                "no_answer",
                "expired",
            }:
                raise ValueError(f"Invalid scheduled job status: {status!r}")
            sets.append("status = ?")
            params.append(clean)
        if attempt_count is not None:
            sets.append("attempt_count = ?")
            params.append(max(0, int(attempt_count)))
        if run_at is not None:
            sets.append("run_at = ?")
            params.append(run_at)
        if expires_at is not None:
            sets.append("expires_at = ?")
            params.append(expires_at)
        if context is not None:
            sets.append("context_json = ?")
            params.append(json.dumps(context))
        params.append(job_id.strip())
        with self._connect() as conn:
            conn.execute(
                f"UPDATE scheduled_jobs SET {', '.join(sets)} WHERE job_id = ?",
                params,
            )

    def list_scheduled_jobs(
        self,
        *,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if status is not None and status.strip():
            query = """
                SELECT job_id, rule_id, task_type, protocol_id, run_at, expires_at,
                       status, attempt_count, priority, context_json, created_at, updated_at
                FROM scheduled_jobs
                WHERE status = ?
                ORDER BY priority DESC, run_at ASC
                LIMIT ?
            """
            params: tuple[Any, ...] = (status.strip().lower(), max(1, int(limit)))
        else:
            query = """
                SELECT job_id, rule_id, task_type, protocol_id, run_at, expires_at,
                       status, attempt_count, priority, context_json, created_at, updated_at
                FROM scheduled_jobs
                ORDER BY run_at DESC
                LIMIT ?
            """
            params = (max(1, int(limit)),)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            {
                "job_id": str(row["job_id"]),
                "rule_id": row["rule_id"],
                "task_type": str(row["task_type"]),
                "protocol_id": str(row["protocol_id"] or ""),
                "run_at": str(row["run_at"]),
                "expires_at": str(row["expires_at"]),
                "status": str(row["status"]),
                "attempt_count": int(row["attempt_count"] or 0),
                "priority": int(row["priority"] or 50),
                "context": json.loads(row["context_json"] or "{}"),
                "created_at": str(row["created_at"]),
                "updated_at": str(row["updated_at"]),
            }
            for row in rows
        ]

    def set_interaction_preference(
        self,
        pref_key: str,
        pref_value: dict[str, Any],
        *,
        rationale: str = "",
    ) -> None:
        clean_key = pref_key.strip()
        if not clean_key:
            raise ValueError("pref_key must be non-empty.")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO interaction_preferences (pref_key, pref_value_json, rationale, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(pref_key) DO UPDATE SET
                    pref_value_json = excluded.pref_value_json,
                    rationale = excluded.rationale,
                    updated_at = excluded.updated_at
                """,
                (clean_key, json.dumps(pref_value), rationale.strip(), utc_now_iso()),
            )

    def get_interaction_preference(self, pref_key: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT pref_key, pref_value_json, rationale, updated_at
                FROM interaction_preferences
                WHERE pref_key = ?
                """,
                (pref_key.strip(),),
            ).fetchone()
        if row is None:
            return None
        return {
            "pref_key": str(row["pref_key"]),
            "pref_value": json.loads(row["pref_value_json"] or "{}"),
            "rationale": str(row["rationale"] or ""),
            "updated_at": str(row["updated_at"]),
        }

    def list_interaction_preferences(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT pref_key, pref_value_json, rationale, updated_at
                FROM interaction_preferences
                ORDER BY pref_key ASC
                """
            ).fetchall()
        return [
            {
                "pref_key": str(row["pref_key"]),
                "pref_value": json.loads(row["pref_value_json"] or "{}"),
                "rationale": str(row["rationale"] or ""),
                "updated_at": str(row["updated_at"]),
            }
            for row in rows
        ]

    # --- Phase 5B: Append-only sync_outbox & sync_state cursor ---

    def enqueue_sync_event(
        self,
        entity_type: str,
        entity_id: str,
        payload: dict[str, Any],
    ) -> int:
        """Append an outbound record mutation for asynchronous HTTPS hub sync."""
        clean_type = entity_type.strip()
        clean_id = entity_id.strip()
        if not clean_type or not clean_id:
            raise ValueError("entity_type and entity_id must be non-empty.")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO sync_outbox (entity_type, entity_id, payload_json, created_at, acked_at)
                VALUES (?, ?, ?, ?, NULL)
                """,
                (clean_type, clean_id, json.dumps(payload), utc_now_iso()),
            )
            return int(cur.lastrowid or 0)

    def list_pending_sync_events(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return unacknowledged outbound sync events in FIFO order."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, entity_type, entity_id, payload_json, created_at, acked_at
                FROM sync_outbox
                WHERE acked_at IS NULL
                ORDER BY id ASC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "entity_type": str(row["entity_type"]),
                "entity_id": str(row["entity_id"]),
                "payload": json.loads(row["payload_json"] or "{}"),
                "created_at": str(row["created_at"]),
                "acked_at": row["acked_at"],
            }
            for row in rows
        ]

    def ack_sync_events(self, event_ids: list[int]) -> int:
        """Mark outbound sync events as acknowledged by the remote hub."""
        clean_ids = [int(eid) for eid in event_ids]
        if not clean_ids:
            return 0
        placeholders = ", ".join("?" for _ in clean_ids)
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE sync_outbox SET acked_at = ? WHERE id IN ({placeholders}) AND acked_at IS NULL",
                [utc_now_iso(), *clean_ids],
            )
            return int(cur.rowcount or 0)

    def get_sync_state(self, device_id: str) -> dict[str, Any]:
        """Fetch sync cursor state for a device (returns empty cursor if unseen)."""
        clean_id = device_id.strip()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT device_id, last_pulled_cursor, last_synced_at
                FROM sync_state
                WHERE device_id = ?
                """,
                (clean_id,),
            ).fetchone()
        if row is None:
            return {
                "device_id": clean_id,
                "last_pulled_cursor": "",
                "last_synced_at": None,
            }
        return {
            "device_id": str(row["device_id"]),
            "last_pulled_cursor": str(row["last_pulled_cursor"] or ""),
            "last_synced_at": row["last_synced_at"],
        }

    def update_sync_state(
        self,
        device_id: str,
        *,
        last_pulled_cursor: str | None = None,
        last_synced_at: str | None = None,
    ) -> None:
        """Persist updated remote pull cursor and last successful sync timestamp."""
        clean_id = device_id.strip()
        if not clean_id:
            raise ValueError("device_id must be non-empty.")
        current = self.get_sync_state(clean_id)
        cursor_val = (
            current["last_pulled_cursor"]
            if last_pulled_cursor is None
            else str(last_pulled_cursor)
        )
        synced_val = last_synced_at if last_synced_at is not None else utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_state (device_id, last_pulled_cursor, last_synced_at)
                VALUES (?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    last_pulled_cursor = excluded.last_pulled_cursor,
                    last_synced_at = excluded.last_synced_at
                """,
                (clean_id, cursor_val, synced_val),
            )

    def apply_remote_sync_pull(
        self,
        *,
        patient_facts: list[dict[str, Any]] | None = None,
        candidate_notes: list[dict[str, Any]] | None = None,
        schedule_rules: list[dict[str, Any]] | None = None,
    ) -> dict[str, int]:
        """Apply caregiver-approved updates pulled from the optional HTTPS sync hub."""
        counts = {"patient_facts": 0, "candidate_notes": 0, "schedule_rules": 0}
        now = utc_now_iso()
        with self._connect() as conn:
            for fact in patient_facts or []:
                key = str(fact.get("fact_key", "")).strip()
                category = str(fact.get("category", "")).strip()
                value = str(fact.get("fact_value", "")).strip()
                if not key or not category:
                    continue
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
                    (
                        key,
                        category,
                        value,
                        str(fact.get("source", "sync_hub")).strip() or "sync_hub",
                        str(fact.get("updated_at", now)),
                    ),
                )
                counts["patient_facts"] += 1

            for note in candidate_notes or []:
                cid = note.get("id")
                decision = str(note.get("status", "")).strip().lower()
                if cid is None or decision not in {"approved", "rejected", "contextualized"}:
                    continue
                cur = conn.execute(
                    """
                    UPDATE memory_candidates
                    SET status = ?, caregiver_note = ?, reviewed_at = ?
                    WHERE id = ?
                    """,
                    (
                        decision,
                        str(note.get("caregiver_note", "")).strip(),
                        str(note.get("reviewed_at", now)),
                        int(cid),
                    ),
                )
                counts["candidate_notes"] += int(cur.rowcount or 0)

            for rule in schedule_rules or []:
                rule_id = str(rule.get("rule_id", "")).strip()
                task_type = str(rule.get("task_type", "")).strip()
                if not rule_id or not task_type:
                    continue
                conn.execute(
                    """
                    INSERT INTO schedule_rules (
                        rule_id, task_type, protocol_id, target_frequency,
                        preferred_windows_json, quiet_hours_json, min_gap_minutes,
                        max_proactive_per_day, priority, enabled, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(rule_id) DO UPDATE SET
                        task_type = excluded.task_type,
                        protocol_id = excluded.protocol_id,
                        target_frequency = excluded.target_frequency,
                        preferred_windows_json = excluded.preferred_windows_json,
                        quiet_hours_json = excluded.quiet_hours_json,
                        min_gap_minutes = excluded.min_gap_minutes,
                        max_proactive_per_day = excluded.max_proactive_per_day,
                        priority = excluded.priority,
                        enabled = excluded.enabled,
                        updated_at = excluded.updated_at
                    """,
                    (
                        rule_id,
                        task_type,
                        str(rule.get("protocol_id", "")).strip(),
                        str(rule.get("target_frequency", "1/day")).strip(),
                        json.dumps(rule.get("preferred_windows", [])),
                        json.dumps(rule.get("quiet_hours", {"start": "21:00", "end": "08:00"})),
                        max(0, int(rule.get("min_gap_minutes", 90))),
                        max(0, int(rule.get("max_proactive_per_day", 3))),
                        int(rule.get("priority", 50)),
                        1 if rule.get("enabled", True) else 0,
                        str(rule.get("updated_at", now)),
                    ),
                )
                counts["schedule_rules"] += 1
        return counts

    # --- Caregiver gallery (local pictures, videos, and music uploaded for direct playback) ---

    def add_gallery_item(
        self,
        *,
        item_id: str,
        kind: str,
        title: str,
        description: str = "",
        tags: str = "",
        mime_type: str,
        file_name: str,
        stored_name: str,
        size_bytes: int,
    ) -> dict[str, Any]:
        clean_kind = kind.strip().lower()
        if clean_kind not in {"image", "video", "music"}:
            raise ValueError(f"Invalid gallery kind: {kind!r} (expected image, video, or music).")
        clean_title = title.strip() or Path(file_name).stem or "Untitled"
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO gallery_items (
                    id, kind, title, description, tags, mime_type,
                    file_name, stored_name, size_bytes, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id.strip(),
                    clean_kind,
                    clean_title,
                    description.strip(),
                    tags.strip(),
                    mime_type.strip() or "application/octet-stream",
                    file_name.strip(),
                    stored_name.strip(),
                    max(0, int(size_bytes)),
                    now,
                ),
            )
        return {
            "id": item_id.strip(),
            "kind": clean_kind,
            "title": clean_title,
            "description": description.strip(),
            "tags": tags.strip(),
            "mime_type": mime_type.strip() or "application/octet-stream",
            "file_name": file_name.strip(),
            "stored_name": stored_name.strip(),
            "size_bytes": max(0, int(size_bytes)),
            "created_at": now,
            "media_url": f"/api/gallery/{item_id.strip()}/media",
        }

    def get_gallery_item(self, item_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, kind, title, description, tags, mime_type,
                       file_name, stored_name, size_bytes, created_at
                FROM gallery_items
                WHERE id = ?
                """,
                (item_id.strip(),),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["media_url"] = f"/api/gallery/{d['id']}/media"
        return d

    def list_gallery_items(
        self,
        *,
        kind: str | None = None,
        query: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if kind is not None and kind.strip():
            clauses.append("kind = ?")
            params.append(kind.strip().lower())
        if query is not None and query.strip():
            pattern = f"%{query.strip().lower()}%"
            clauses.append(
                "(LOWER(title) LIKE ? OR LOWER(description) LIKE ? OR LOWER(tags) LIKE ? OR LOWER(file_name) LIKE ?)"
            )
            params.extend([pattern, pattern, pattern, pattern])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, int(limit)))
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT id, kind, title, description, tags, mime_type,
                       file_name, stored_name, size_bytes, created_at
                FROM gallery_items
                {where_sql}
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            d = dict(row)
            d["media_url"] = f"/api/gallery/{d['id']}/media"
            items.append(d)
        return items

    def delete_gallery_item(self, item_id: str) -> dict[str, Any] | None:
        item = self.get_gallery_item(item_id)
        if item is None:
            return None
        with self._connect() as conn:
            conn.execute("DELETE FROM gallery_items WHERE id = ?", (item_id.strip(),))
        return item

    # --- Prioritized caregiver review prompts / cards (urgent first) ---

    def add_review_item(
        self,
        *,
        session_id: str | None,
        kind: str,
        urgency: str = "medium",
        title: str,
        detail: str,
        suggested_action: str = "",
        source: str = "post_session",
    ) -> int:
        clean_kind = kind.strip().lower() or "follow_up"
        if clean_kind not in {"concern", "fact_review", "follow_up", "wellness_note"}:
            clean_kind = "follow_up"
        clean_urgency = urgency.strip().lower() or "medium"
        if clean_urgency not in {"urgent", "high", "medium", "low"}:
            clean_urgency = "medium"
        clean_title = title.strip()
        clean_detail = detail.strip()
        if not clean_title or not clean_detail:
            raise ValueError("title and detail must be non-empty.")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO caregiver_review_items (
                    session_id, kind, urgency, title, detail,
                    suggested_action, source, status, caregiver_note,
                    created_at, reviewed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', '', ?, NULL)
                """,
                (
                    session_id,
                    clean_kind,
                    clean_urgency,
                    clean_title,
                    clean_detail,
                    suggested_action.strip(),
                    source.strip() or "post_session",
                    utc_now_iso(),
                ),
            )
            return int(cur.lastrowid or 0)

    def list_review_items(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        where_sql = ""
        params: list[Any] = []
        if status is not None and status.strip():
            where_sql = "WHERE status = ?"
            params.append(status.strip().lower())
        params.append(max(1, int(limit)))
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT id, session_id, kind, urgency, title, detail,
                       suggested_action, source, status, caregiver_note,
                       created_at, reviewed_at
                FROM caregiver_review_items
                {where_sql}
                ORDER BY
                    CASE urgency
                        WHEN 'urgent' THEN 0
                        WHEN 'high' THEN 1
                        WHEN 'medium' THEN 2
                        WHEN 'low' THEN 3
                        ELSE 4
                    END ASC,
                    id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _clean_review_detail(detail: str) -> str:
        text = detail.strip()
        for prefix in ('Speaker said: "', 'Speaker mentioned: "', 'Companion noted: "'):
            if text.startswith(prefix) and text.endswith('"') and len(text) > len(prefix) + 1:
                return text[len(prefix) : -1].strip()
        return text

    @staticmethod
    def _slug_review_key(title: str, item_id: int) -> str:
        import re as _re

        slug = _re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:36]
        return f"{slug or 'reviewed_note'}_{int(item_id)}"

    def review_item_action(
        self,
        item_id: int,
        status: str,
        *,
        caregiver_note: str = "",
        fact_key: str = "",
        fact_value: str = "",
        category: str = "personal",
    ) -> dict[str, Any]:
        clean_status = status.strip().lower()
        allowed = {
            "pending",
            "acknowledged",
            "resolved",
            "dismissed",
            "verified",
            "contextualized",
            "rejected",
        }
        if clean_status not in allowed:
            raise ValueError(
                f"Invalid review item status: {status!r} "
                f"(expected one of {', '.join(sorted(allowed))})."
            )
        now = utc_now_iso()
        clean_note = caregiver_note.strip()
        promoted = False
        candidate_id: int | None = None

        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, session_id, kind, title, detail
                FROM caregiver_review_items
                WHERE id = ?
                """,
                (int(item_id),),
            ).fetchone()
            if row is None:
                raise ValueError(f"Review item {item_id} not found.")

            conn.execute(
                """
                UPDATE caregiver_review_items
                SET status = ?, caregiver_note = ?, reviewed_at = ?
                WHERE id = ?
                """,
                (clean_status, clean_note, now, int(item_id)),
            )

            cleaned_detail = self._clean_review_detail(str(row["detail"] or ""))
            resolved_key = fact_key.strip() or self._slug_review_key(
                str(row["title"] or ""), int(item_id)
            )
            resolved_category = category.strip() or (
                "personal" if str(row["kind"]) == "fact_review" else "caregiver_guidance"
            )

            if clean_status == "verified":
                resolved_val = fact_value.strip() or cleaned_detail or str(row["title"] or "")
                if clean_note and not fact_value.strip() and clean_note.lower() not in resolved_val.lower():
                    resolved_val = f"{resolved_val} ({clean_note})"
                conn.execute(
                    """
                    INSERT INTO patient_facts (fact_key, category, fact_value, source, updated_at)
                    VALUES (?, ?, ?, 'caregiver_verified', ?)
                    ON CONFLICT(fact_key) DO UPDATE SET
                        category = excluded.category,
                        fact_value = excluded.fact_value,
                        source = excluded.source,
                        updated_at = excluded.updated_at
                    """,
                    (resolved_key, resolved_category, resolved_val, now),
                )
                promoted = True

            elif clean_status == "contextualized":
                proposed_val = fact_value.strip() or cleaned_detail or str(row["title"] or "")
                cand_category = (
                    "unverified_belief"
                    if str(row["kind"]) == "fact_review"
                    else "caregiver_guidance"
                )
                cur = conn.execute(
                    """
                    INSERT INTO memory_candidates (
                        session_id, proposed_key, category, proposed_value,
                        confidence, speaker_context, status, caregiver_note,
                        created_at, reviewed_at
                    )
                    VALUES (?, ?, ?, ?, 'needs_context', ?, 'contextualized', ?, ?, ?)
                    """,
                    (
                        row["session_id"],
                        resolved_key,
                        cand_category,
                        proposed_val,
                        str(row["detail"] or ""),
                        clean_note,
                        now,
                        now,
                    ),
                )
                candidate_id = int(cur.lastrowid or 0)

        return {
            "item_id": int(item_id),
            "status": clean_status,
            "promoted": promoted,
            "candidate_id": candidate_id,
        }




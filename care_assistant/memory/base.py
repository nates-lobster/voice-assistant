"""Abstract local memory store contract.

Phase 2 implements this contract with built-in `sqlite3` (WAL mode, single file
under `data/`). Static `patient_facts` are strictly read-only during live chat.
"""

from __future__ import annotations

from typing import Any, Protocol

from care_assistant.core.events import TranscriptTurn


class MemoryStore(Protocol):
    """Local persistence interface shared read-only with future caregiver dashboards."""

    def initialize(self) -> None:
        """Ensure database file, WAL pragma, and schema tables exist."""
        ...

    def get_patient_fact(self, key: str) -> str | None:
        """Read a single verified static patient fact (read-only in live chat)."""
        ...

    def list_patient_facts(self, category: str | None = None) -> list[dict[str, Any]]:
        """List verified static patient facts optionally filtered by category."""
        ...

    def start_session(
        self,
        session_id: str,
        trigger_source: str,
        model_name: str,
        prompt_version: str = "",
    ) -> None:
        """Create a session record."""
        ...

    def end_session(self, session_id: str, status: str = "completed") -> None:
        """Mark a session finished."""
        ...

    def append_transcript(self, turn: TranscriptTurn) -> None:
        """Append a side-channel transcript utterance."""
        ...

    def list_transcript_turns(self, session_id: str) -> list[TranscriptTurn]:
        """Return ordered transcript turns recorded for a session."""
        ...

    def log_cognitive_checkin(
        self,
        session_id: str,
        category: str,
        question_label: str,
        response_text: str,
        notes: str = "",
    ) -> None:
        """Record a non-diagnostic cognitive check-in observation."""
        ...

    def list_cognitive_checkins(self, session_id: str) -> list[dict[str, Any]]:
        """Return cognitive check-in entries recorded for a session."""
        ...

    def save_session_summary(self, summary: dict[str, Any]) -> None:
        """Persist a post-session summary written by the optional async analyzer."""
        ...

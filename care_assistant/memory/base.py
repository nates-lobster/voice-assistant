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

    def list_session_summaries(self, limit: int = 20) -> list[dict[str, Any]]:
        """List recent post-session summaries for caregiver review."""
        ...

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
        """Append an unverified memory candidate (never modifies `patient_facts`)."""
        ...

    def list_memory_candidates(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List memory candidates (including unverified beliefs) for context or review."""
        ...

    def review_memory_candidate(
        self,
        candidate_id: int,
        decision: str,
        *,
        caregiver_note: str = "",
        promote_to_fact: bool = False,
    ) -> None:
        """Caregiver-only review action (never exposed to live voice tools)."""
        ...

    def start_assessment_run(
        self,
        *,
        run_id: str,
        session_id: str,
        protocol_id: str,
        protocol_version: str,
    ) -> None:
        """Open an assessment administration run linked to the active session."""
        ...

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
        """Finalize an assessment run with its captured exchange transcript slice."""
        ...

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
        """Persist phase progress for stateful, cross-session (delayed) assessment runs."""
        ...

    def get_assessment_run(self, run_id: str) -> dict[str, Any] | None:
        """Fetch a single assessment run by ID, or None if not found."""
        ...

    def list_assessment_runs(
        self,
        *,
        session_id: str | None = None,
        protocol_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        """List saved assessment runs for post-session scoring, resumption, or review."""
        ...

    def save_assessment_score(self, score: dict[str, Any]) -> int:
        """Persist a structured post-session rubric evaluation for longitudinal tracking."""
        ...

    def list_assessment_scores(
        self,
        *,
        protocol_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List longitudinal rubric scores optionally filtered by protocol ID."""
        ...


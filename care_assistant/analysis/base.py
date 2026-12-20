"""Abstract post-session analyzer contract.

Runs strictly AFTER `end_session` completes—never inside the live audio loop.
Example future provider: Claude Haiku 5.5 (configured via `POST_SESSION_*` env vars).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from care_assistant.core.events import TranscriptTurn


class PostSessionAnalyzer(Protocol):
    """Analyzes finished session transcripts and drafts non-diagnostic summaries."""

    async def analyze(
        self,
        session_id: str,
        turns: Sequence[TranscriptTurn],
        checkins: Sequence[dict[str, Any]],
    ) -> dict[str, Any]:
        """Return a structured summary payload for `session_summaries`."""
        ...


class NoOpPostSessionAnalyzer:
    """Default safe fallback when `ENABLE_POST_SESSION_ANALYSIS=false`."""

    async def analyze(
        self,
        session_id: str,
        turns: Sequence[TranscriptTurn],
        checkins: Sequence[dict[str, Any]],
    ) -> dict[str, Any]:
        return {
            "session_id": session_id,
            "summary_text": "",
            "highlights": [],
            "indicators": {},
            "analyzer_model": "noop",
        }

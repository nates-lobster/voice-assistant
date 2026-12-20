"""Abstract display adapter contract."""

from __future__ import annotations

from typing import Protocol

from care_assistant.core.events import SessionState, TranscriptTurn


class DisplayAdapter(Protocol):
    """Renders runtime status and transcripts without coupling to the voice engine."""

    async def show_status(self, state: SessionState, message: str = "") -> None:
        """Display the current session lifecycle state."""
        ...

    async def show_transcript(self, turn: TranscriptTurn) -> None:
        """Display a speaker-labeled transcript turn."""
        ...

    async def show_notice(self, message: str) -> None:
        """Display a calm, non-technical status notice or error message."""
        ...

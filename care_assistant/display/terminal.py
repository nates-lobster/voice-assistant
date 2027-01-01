"""Terminal and no-op display adapters for Phase 1."""

from __future__ import annotations

from collections.abc import Callable

from care_assistant.core.events import SessionState, TranscriptTurn

_ROLE_LABELS = {
    "user": "USER",
    "assistant": "ASSISTANT",
    "system": "SYSTEM",
}


class TerminalDisplayAdapter:
    """Prints calm session status lines and speaker-labeled transcripts."""

    def __init__(self, *, output: Callable[[str], None] = print) -> None:
        self._output = output

    async def show_status(self, state: SessionState, message: str = "") -> None:
        suffix = f" — {message}" if message else ""
        self._output(f"[{state.value.upper()}]{suffix}")

    async def show_transcript(self, turn: TranscriptTurn) -> None:
        if turn.metadata.get("streaming"):
            return
        label = _ROLE_LABELS.get(turn.role.lower(), turn.role.upper())
        self._output(f"  {label}: {turn.text}")

    async def show_notice(self, message: str) -> None:
        self._output(f"[NOTICE] {message}")


class NoOpDisplayAdapter:
    """Used when `ENABLE_DISPLAY_ADAPTER=false`."""

    async def show_status(self, state: SessionState, message: str = "") -> None:
        return None

    async def show_transcript(self, turn: TranscriptTurn) -> None:
        return None

    async def show_notice(self, message: str) -> None:
        return None

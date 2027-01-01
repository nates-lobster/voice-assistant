"""Session lifecycle event and transcript data contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class SessionEventType(str, Enum):
    """Events emitted by any TriggerAdapter implementation."""

    START_SESSION = "start_session"
    PAUSE_AUDIO = "pause_audio"
    END_SESSION = "end_session"


class SessionState(str, Enum):
    """High-level runtime states reported to any DisplayAdapter."""

    IDLE = "idle"
    CONNECTING = "connecting"
    LISTENING = "listening"
    HEARING = "hearing"
    PROCESSING = "processing"
    RESPONDING = "responding"
    PAUSED = "paused"
    ENDED = "ended"


def utc_now_iso() -> str:
    """Return current UTC time in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class SessionEvent:
    """Event emitted by a trigger (keyboard fallback or hardware sensor)."""

    event_type: SessionEventType
    source: str
    timestamp: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TranscriptTurn:
    """Single side-channel transcript utterance logged during a session."""

    session_id: str
    role: str
    text: str
    timestamp: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)


def same_dialog_turn(previous: TranscriptTurn, current: TranscriptTurn) -> bool:
    """True when ``current`` is another chunk of the same streamed dialog turn.

    Streamed turns carry a ``turn_id`` in their metadata, so a growing utterance
    always collapses into one row. Turns without ids (legacy producers) still
    merge while either side is flagged as streaming.
    """
    if previous.role != current.role or previous.session_id != current.session_id:
        return False
    prev_id = previous.metadata.get("turn_id")
    turn_id = current.metadata.get("turn_id")
    if prev_id is not None and turn_id is not None:
        return prev_id == turn_id
    return bool(previous.metadata.get("streaming")) or bool(current.metadata.get("streaming"))

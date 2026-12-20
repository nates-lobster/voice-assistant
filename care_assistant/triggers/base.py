"""Abstract trigger adapter contract.

Hardware sensors (GPIO/PIR/ultrasound on Raspberry Pi 4B) and the Phase 1
keyboard/terminal fallback both implement this interface.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Protocol

from care_assistant.core.events import SessionEvent

EventEmitter = Callable[[SessionEvent], Awaitable[None]]


class TriggerAdapter(Protocol):
    """Emits `start_session`, `pause_audio`, and `end_session` events."""

    async def start(self, emit: EventEmitter) -> None:
        """Begin listening for trigger inputs and forwarding events."""
        ...

    async def stop(self) -> None:
        """Release keyboard hooks or hardware sensor resources."""
        ...

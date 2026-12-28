"""Reserved Protocol and signaling envelope for Phase 6 caregiver–patient calling.

No media transport (WebRTC/LiveKit/Daily) is implemented yet. Defining this
boundary now ensures future calling reuses the exact same trigger pause,
voice stop, and kiosk scene (`incoming_call` / `in_call`) ownership flow.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from care_assistant.core.events import utc_now_iso

CALL_SIGNAL_TYPES = frozenset(
    {
        "call.offer",
        "call.answer",
        "call.ice",
        "call.end",
        "call.decline",
    }
)


@dataclass(frozen=True)
class CallSignalEnvelope:
    """Provider-agnostic signaling message carried over sync/kiosk transport."""

    signal_type: str
    call_id: str
    device_id: str
    caller: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=utc_now_iso)

    def __post_init__(self) -> None:
        if self.signal_type not in CALL_SIGNAL_TYPES:
            raise ValueError(
                f"Unsupported call signal_type {self.signal_type!r}. "
                f"Expected one of {sorted(CALL_SIGNAL_TYPES)}."
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.signal_type,
            "call_id": self.call_id,
            "device_id": self.device_id,
            "caller": self.caller,
            "payload": dict(self.payload),
            "timestamp": self.timestamp,
        }


CallSignalHandler = Callable[[CallSignalEnvelope], Awaitable[None]]


class CallAdapter(Protocol):
    """Future human caregiver–patient calling boundary (Phase 6)."""

    async def start(self, on_signal: CallSignalHandler) -> None:
        """Listen for incoming call signaling events."""
        ...

    async def answer(self, call_id: str) -> None:
        """Accept an incoming call after pausing wakeword and stopping AI voice."""
        ...

    async def decline(self, call_id: str, *, reason: str = "") -> None:
        """Decline an incoming call and return device to idle/standby."""
        ...

    async def end(self, call_id: str) -> None:
        """Terminate an active call and release camera/mic/speaker."""
        ...

    async def stop(self) -> None:
        """Tear down signaling listener cleanly."""
        ...


class NoOpCallAdapter:
    """Default no-op implementation while Phase 6 calling remains disabled."""

    async def start(self, on_signal: CallSignalHandler) -> None:
        del on_signal

    async def answer(self, call_id: str) -> None:
        del call_id

    async def decline(self, call_id: str, *, reason: str = "") -> None:
        del call_id, reason

    async def end(self, call_id: str) -> None:
        del call_id

    async def stop(self) -> None:
        return None

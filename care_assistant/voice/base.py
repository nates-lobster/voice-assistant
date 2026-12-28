"""Abstract voice session contract.

Implementation target (Phase 1): single-stream Pipecat `LocalAudioTransport` +
`GeminiLiveLLMService`. Do NOT implement a cascaded VAD -> STT -> LLM -> TTS pipeline.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol


class VoiceSessionAdapter(Protocol):
    """Lifecycle contract for a real-time speech-to-speech session."""

    async def start(
        self,
        session_id: str,
        system_prompt: str,
        tools: Sequence[Any] = (),
    ) -> None:
        """Open audio streams and start the live speech-to-speech session."""
        ...

    async def set_paused(self, paused: bool) -> None:
        """Pause or resume microphone audio forwarding."""
        ...

    async def stop(self) -> None:
        """Close the live session and release audio devices cleanly."""
        ...

    async def speak_timed_sequence(
        self,
        words: Sequence[str],
        gap_s: float = 1.0,
    ) -> None:
        """Optional standardized timed word delivery (supported by cascaded mode)."""
        ...

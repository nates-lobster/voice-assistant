"""No-hardware mock voice adapter for unit tests and local lifecycle dry runs."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

from care_assistant.core.events import TranscriptTurn
from care_assistant.voice.pipecat_gemini import TranscriptCallback
from care_assistant.voice.timed_sequence import clean_word_sequence


class MockVoiceSessionAdapter:
    """Simulates a live voice session without audio devices or API keys."""

    def __init__(self, *, on_transcript: TranscriptCallback | None = None) -> None:
        self.on_transcript = on_transcript
        self.started = False
        self.paused = False
        self.stopped = False
        self.last_session_id: str | None = None
        self.last_system_prompt: str = ""
        self.last_tools: tuple[Any, ...] = ()
        self.spoken_sequences: list[tuple[tuple[str, ...], float]] = []

    async def start(
        self,
        session_id: str,
        system_prompt: str,
        tools: Sequence[Any] = (),
    ) -> None:
        self.started = True
        self.stopped = False
        self.paused = False
        self.last_session_id = session_id
        self.last_system_prompt = system_prompt
        self.last_tools = tuple(tools)
        if self.on_transcript is not None:
            await self.on_transcript(
                TranscriptTurn(
                    session_id=session_id,
                    role="assistant",
                    text="(dry-run) Hello! Simulated voice session is active.",
                )
            )

    async def set_paused(self, paused: bool) -> None:
        self.paused = paused

    async def stop(self) -> None:
        self.stopped = True
        self.started = False
        self.paused = False

    async def speak_timed_sequence(
        self,
        words: Sequence[str],
        gap_s: float = 1.0,
    ) -> None:
        cleaned = clean_word_sequence(words)
        self.spoken_sequences.append((tuple(cleaned), float(gap_s)))
        if gap_s > 0:
            for _ in range(max(0, len(cleaned) - 1)):
                await asyncio.sleep(gap_s)

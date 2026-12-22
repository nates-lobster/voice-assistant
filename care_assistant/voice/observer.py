"""Framework-agnostic transcript buffering and live audio diagnostics.

Keeps frame parsing/buffering logic pure Python so it can be unit-tested
without Pipecat or audio hardware installed.
"""

from __future__ import annotations

import array
import math
from collections.abc import Awaitable, Callable

from care_assistant.core.events import TranscriptTurn

TranscriptCallback = Callable[[TranscriptTurn], Awaitable[None]]
NoticeCallback = Callable[[str], Awaitable[None]]


def compute_pcm16_rms(pcm_bytes: bytes) -> float:
    """Compute root-mean-square amplitude for little-endian 16-bit PCM audio."""
    sample_count = len(pcm_bytes) // 2
    if sample_count == 0:
        return 0.0
    samples = array.array("h")
    samples.frombytes(pcm_bytes[: sample_count * 2])
    sum_squares = sum(sample * sample for sample in samples)
    return math.sqrt(sum_squares / sample_count)


def _join_text_delta(buffer: str, chunk: str) -> str:
    if not buffer:
        return chunk.lstrip()
    if not chunk:
        return buffer
    if buffer.endswith((" ", "\n")) or chunk.startswith((" ", "\n", ".", ",", "!", "?", ";", ":", "'")):
        return buffer + chunk
    return buffer + chunk


class TranscriptAndAudioTracker:
    """Buffers streaming transcript chunks and emits low-noise audio diagnostics."""

    def __init__(
        self,
        session_id: str,
        *,
        on_transcript: TranscriptCallback | None = None,
        on_notice: NoticeCallback | None = None,
    ) -> None:
        self.session_id = session_id
        self.on_transcript = on_transcript
        self.on_notice = on_notice

        self.input_audio_chunks = 0
        self.input_audio_bytes = 0
        self.input_peak_rms = 0.0
        self.output_audio_chunks = 0
        self.output_audio_bytes = 0
        self.output_audio_chunks_in_turn = 0

        self._reported_input_active = False
        self._reported_input_signal = False
        self._reported_output_active = False
        self._assistant_buffer = ""
        self._last_user_text = ""

    async def record_input_audio(
        self,
        pcm_bytes: bytes,
        *,
        sample_rate: int = 16000,
        paused: bool = False,
    ) -> None:
        if paused or not pcm_bytes:
            return
        self.input_audio_chunks += 1
        self.input_audio_bytes += len(pcm_bytes)
        rms = compute_pcm16_rms(pcm_bytes)
        if rms > self.input_peak_rms:
            self.input_peak_rms = rms

        if not self._reported_input_active:
            self._reported_input_active = True
            await self._emit_notice(
                f"Mic stream active ({sample_rate} Hz, {len(pcm_bytes)} B/chunk) — speak normally."
            )
        if not self._reported_input_signal and rms >= 80.0:
            self._reported_input_signal = True
            await self._emit_notice(f"Mic speech signal detected (RMS {rms:.0f}).")

    async def record_output_audio(
        self,
        pcm_bytes: bytes,
        *,
        sample_rate: int = 24000,
        num_channels: int = 1,
    ) -> None:
        if not pcm_bytes:
            return
        self.output_audio_chunks += 1
        self.output_audio_chunks_in_turn += 1
        self.output_audio_bytes += len(pcm_bytes)

        if not self._reported_output_active:
            self._reported_output_active = True
            await self._emit_notice(
                f"Model audio received ({sample_rate} Hz, {num_channels} ch, {len(pcm_bytes)} B/chunk). "
                "If you hear nothing, check OUTPUT_DEVICE_INDEX / speaker mute / PipeWire routing."
            )

    async def record_user_transcript(self, text: str) -> None:
        cleaned = text.strip()
        if not cleaned or cleaned == self._last_user_text:
            return
        self._last_user_text = cleaned
        if self.on_transcript is not None:
            await self.on_transcript(
                TranscriptTurn(session_id=self.session_id, role="user", text=cleaned)
            )

    async def record_assistant_text(self, text: str) -> None:
        if not text:
            return
        self._assistant_buffer = _join_text_delta(self._assistant_buffer, text)

    async def flush_assistant_turn(self) -> None:
        """Emit any buffered assistant text and warn if a turn produced zero audio."""
        text = self._assistant_buffer.strip()
        audio_in_turn = self.output_audio_chunks_in_turn
        self._assistant_buffer = ""
        self.output_audio_chunks_in_turn = 0

        if text and self.on_transcript is not None:
            await self.on_transcript(
                TranscriptTurn(session_id=self.session_id, role="assistant", text=text)
            )
        if text and audio_in_turn == 0:
            await self._emit_notice(
                "Model sent text with 0 audio chunks in this turn — check Gemini Live audio modality/model config."
            )

    async def report_summary(self) -> None:
        """Emit concise session audio summary on teardown."""
        await self._emit_notice(
            f"Audio summary: mic_chunks={self.input_audio_chunks} "
            f"(peak_rms={self.input_peak_rms:.0f}), "
            f"out_chunks={self.output_audio_chunks} ({self.output_audio_bytes} B)."
        )

    async def report_error(self, message: str) -> None:
        cleaned = message.strip()
        if cleaned:
            await self._emit_notice(f"Pipeline error: {cleaned}")

    async def _emit_notice(self, message: str) -> None:
        if self.on_notice is not None:
            await self.on_notice(message)

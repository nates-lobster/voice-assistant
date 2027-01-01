"""Framework-agnostic transcript buffering, live status tracking, and audio diagnostics.

Keeps frame parsing, anti-noise gating, and half-duplex barge-in buffering pure
Python so they can be unit-tested without Pipecat or audio hardware installed.
"""

from __future__ import annotations

import array
import asyncio
import logging
import math
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

from care_assistant.core.events import SessionState, TranscriptTurn
from care_assistant.voice.speech_text import normalize_for_speech

logger = logging.getLogger(__name__)

TranscriptCallback = Callable[[TranscriptTurn], Awaitable[None]]
NoticeCallback = Callable[[str], Awaitable[None]]
StatusCallback = Callable[[SessionState, str], Awaitable[None]]
AudioLevelCallback = Callable[[float], Awaitable[None]]
ErrorCallback = Callable[[str], Awaitable[None]]


def compute_pcm16_rms(pcm_bytes: bytes) -> float:
    """Compute root-mean-square amplitude for little-endian 16-bit PCM audio."""
    sample_count = len(pcm_bytes) // 2
    if sample_count == 0:
        return 0.0
    samples = array.array("h")
    samples.frombytes(pcm_bytes[: sample_count * 2])
    sum_squares = sum(sample * sample for sample in samples)
    return math.sqrt(sum_squares / sample_count)


def pcm16_to_normalized_level(pcm_bytes: bytes) -> float:
    """Normalize 16-bit PCM speech RMS into a 0.0-1.0 mouth-sync level."""
    rms = compute_pcm16_rms(pcm_bytes)
    if rms <= 80.0:
        return 0.0
    normalized = (rms - 80.0) / 5200.0
    return min(1.0, max(0.0, normalized**0.62))


# Scripts written without inter-word spaces (CJK, kana, Hangul, Thai, Lao, Khmer, Myanmar).
_UNSPACED_SCRIPT_RANGES: tuple[tuple[int, int], ...] = (
    (0x0E00, 0x0E7F),  # Thai
    (0x0E80, 0x0EFF),  # Lao
    (0x1000, 0x109F),  # Myanmar
    (0x1780, 0x17FF),  # Khmer
    (0x2E80, 0x2FFF),  # CJK radicals & Kangxi
    (0x3040, 0x30FF),  # Hiragana & Katakana
    (0x3400, 0x4DBF),  # CJK Unified Ideographs Extension A
    (0x4E00, 0x9FFF),  # CJK Unified Ideographs
    (0xAC00, 0xD7AF),  # Hangul syllables
    (0xF900, 0xFAFF),  # CJK Compatibility Ideographs
)

# Chunks starting with these attach to the previous word with no space in between.
_NO_SPACE_BEFORE_CHARS = frozenset(".,;:!?…)]}%’”'")
# Chunks ending with these expect the next chunk to continue the same word/phrase.
_NO_SPACE_AFTER_CHARS = frozenset("([{')")


def _is_unspaced_script_char(char: str) -> bool:
    code = ord(char)
    return any(start <= code <= end for start, end in _UNSPACED_SCRIPT_RANGES)


def _is_word_char(char: str) -> bool:
    """True for letters/digits of scripts that separate words with spaces."""
    if not char or not char.isalnum():
        return False
    return not _is_unspaced_script_char(char)


def _join_text_delta(buffer: str, chunk: str, *, insert_spaces: bool = True) -> str:
    """Append a streaming transcript chunk, restoring spaces at word seams.

    Gemini Live (and a few other streaming providers) emit word-sized chunks that
    sometimes omit the leading space (``"I’m"``, ``"a"``, ``"calm"``). Joining those
    verbatim produces ``"I’macalm"`` — the classic "agent responds without spaces"
    symptom. Chunks that already carry their own boundary whitespace, punctuation,
    contractions, decimals, or unspaced-script characters (CJK/Thai) are joined
    verbatim so token-level LLM streams keep their exact spacing.
    """
    if not buffer:
        return chunk.lstrip()
    if not chunk:
        return buffer
    # Cumulative snapshot from providers that resend the whole turn so far.
    if len(chunk) > len(buffer) and chunk.startswith(buffer):
        return chunk

    last = buffer[-1]
    first = chunk[0]

    if last.isspace() or first.isspace():
        return buffer + chunk
    if not insert_spaces:
        return buffer + chunk

    # Punctuation that binds to the preceding word ("chat," + "share" -> "chat, share").
    if first in _NO_SPACE_BEFORE_CHARS or last in _NO_SPACE_AFTER_CHARS:
        return buffer + chunk
    # Decimals stay glued: "3." + "5" -> "3.5".
    if last == "." and first.isdigit() and len(buffer) >= 2 and buffer[-2].isdigit():
        return buffer + chunk
    # Hyphenated compounds stay glued: "well-" + "known" -> "well-known".
    if last in "-–—/" and _is_word_char(first):
        return buffer + chunk
    # Scripts written without spaces between words (CJK, Thai, ...).
    if _is_unspaced_script_char(last) and _is_unspaced_script_char(first):
        return buffer + chunk
    # Every other seam needs a separating space (word+word, punctuation+word,
    # word+opening quote/bracket, CJK<->Latin, ...).
    return buffer + " " + chunk


_WHISPER_TRAILING_GHOST_RE = re.compile(
    r"(?:^|(?<=[.!?…])\s+|(?<=,)\s+)\s*"
    r"(?:thank\s+you(?:\s+so\s+much|\s+very\s+much)?(?:\s+for\s+(?:watching|listening))?|"
    r"thanks\s+for\s+(?:watching|listening)|"
    r"subtitles?\s+by\s+[^.!?]+|"
    r"please\s+subscribe)"
    r"[.!?…]*\s*$",
    re.IGNORECASE,
)


def clean_whisper_transcript(text: str) -> str:
    """Strip Whisper silence hallucinations, including a trailing "thank you".

    The trailing ghost phrase is always removed, in any message and in any
    position of the sentence: ``"I like tea. Thank you."`` becomes
    ``"I like tea."`` and a bare ``"Thank you."`` becomes ``""`` (the whole
    utterance is dropped so it never reaches the model or the transcript).
    Repeated ghosts are stripped until nothing is left, and phrases that merely
    *contain* the words (``"Thank you for the soup"``) are preserved.
    """
    cleaned = " ".join(text.split())
    if not cleaned:
        return ""
    while True:
        match = _WHISPER_TRAILING_GHOST_RE.search(cleaned)
        if not match:
            break
        cleaned = cleaned[: match.start()].strip().rstrip(",; ")
        if not cleaned:
            return ""
    return cleaned


def _normalize_transcript_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


class HalfDuplexAudioGate:
    """Buffers sustained speech spoken overtop the assistant when barge-in is disabled.

    Single clicks/bumps are ignored because buffering only latches after
    `min_speech_chunks` consecutive frames exceed `barge_in_rms_threshold`.
    Once the assistant finishes speaking and `echo_tail_ms` elapses, buffered
    frames are flushed forward so Gemini Live hears what the user said.
    """

    def __init__(
        self,
        *,
        allow_barge_in: bool = False,
        noise_gate_rms: float = 0.0,
        barge_in_rms_threshold: float = 550.0,
        min_speech_chunks: int = 3,
        echo_tail_ms: int = 300,
        max_buffer_chunks: int = 300,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.allow_barge_in = allow_barge_in
        self.noise_gate_rms = max(0.0, noise_gate_rms)
        self.barge_in_rms_threshold = barge_in_rms_threshold
        self.min_speech_chunks = max(1, min_speech_chunks)
        self.echo_tail_s = max(0.0, echo_tail_ms / 1000.0)
        self._clock = clock

        self._buffer: deque[Any] = deque(maxlen=max(1, max_buffer_chunks))
        self._consecutive_loud = 0
        self._latched_speech = False
        self._echo_cooldown_until = 0.0
        self.buffered_dropped_chunks = 0
        self.buffered_replayed_chunks = 0

    def notify_bot_stopped_speaking(self) -> None:
        """Start the brief echo tail cooldown when the assistant finishes speaking."""
        self._echo_cooldown_until = self._clock() + self.echo_tail_s
        self._consecutive_loud = 0

    def has_pending_audio(self) -> bool:
        return bool(self._buffer)

    def clear(self) -> None:
        self._buffer.clear()
        self._consecutive_loud = 0
        self._latched_speech = False
        self._echo_cooldown_until = 0.0

    def process_chunk(
        self,
        frame: Any,
        pcm_bytes: bytes,
        *,
        bot_speaking: bool,
    ) -> tuple[list[Any], bool]:
        """Decide which frames to forward to Gemini Live right now.

        Returns:
            (frames_to_forward, is_muted_noise)
        """
        rms = compute_pcm16_rms(pcm_bytes)

        if self.allow_barge_in:
            if self.noise_gate_rms > 0 and rms < self.noise_gate_rms:
                return [], True
            return [frame], False

        now = self._clock()
        in_echo_tail = (not bot_speaking) and (now < self._echo_cooldown_until)

        if bot_speaking or in_echo_tail:
            # Ignore single short bumps/clicks; only buffer sustained speech.
            if rms >= self.barge_in_rms_threshold:
                self._consecutive_loud += 1
                if self._consecutive_loud >= self.min_speech_chunks:
                    self._latched_speech = True
            else:
                self._consecutive_loud = 0

            if self._latched_speech and (bot_speaking or rms >= self.barge_in_rms_threshold):
                self._buffer.append(frame)
            else:
                self.buffered_dropped_chunks += 1
            return [], True

        # Bot finished and echo tail expired: replay remembered speech first.
        out: list[Any] = []
        if self._buffer:
            out.extend(self._buffer)
            self.buffered_replayed_chunks += len(self._buffer)
            self._buffer.clear()
            self._latched_speech = False
            self._consecutive_loud = 0

        if self.noise_gate_rms > 0 and rms < self.noise_gate_rms:
            return out, (len(out) == 0)

        out.append(frame)
        return out, False


class TranscriptAndAudioTracker:
    """Buffers streaming transcript chunks and emits debounced live status updates."""

    def __init__(
        self,
        session_id: str,
        *,
        on_transcript: TranscriptCallback | None = None,
        on_notice: NoticeCallback | None = None,
        on_status: StatusCallback | None = None,
        on_audio_level: AudioLevelCallback | None = None,
        on_error: ErrorCallback | None = None,
        audio_level_interval_s: float = 0.04,
        silence_timeout_ms: int = 1800,
        speech_rms_threshold: float = 350.0,
        response_warn_s: float = 8.0,
        debug_frames: bool = False,
        provider_label: str = "voice model",
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.session_id = session_id
        self.on_transcript = on_transcript
        self.on_notice = on_notice
        self.on_status = on_status
        self.on_audio_level = on_audio_level
        self.on_error = on_error
        self.audio_level_interval_s = max(0.01, float(audio_level_interval_s))
        self.silence_timeout_s = max(0.2, silence_timeout_ms / 1000.0)
        self.speech_rms_threshold = speech_rms_threshold
        self.response_warn_s = response_warn_s
        self.debug_frames = debug_frames
        self.provider_label = provider_label.strip() or "voice model"
        self._clock = clock

        self.input_audio_chunks = 0
        self.input_audio_bytes = 0
        self.input_peak_rms = 0.0
        self.output_audio_chunks = 0
        self.output_audio_bytes = 0
        self.output_audio_chunks_in_turn = 0
        self.current_state: SessionState = SessionState.CONNECTING
        self.current_audio_level: float = 0.0

        self._reported_input_active = False
        self._reported_input_signal = False
        self._reported_output_active = False
        self._reported_no_response = False
        self._assistant_buffer = ""
        self._assistant_turn_id: str | None = None
        self._last_assistant_chunk = ""
        self._last_assistant_chunk_at = 0.0
        self._last_emitted_assistant_key = ""
        self._recent_assistant_keys: deque[tuple[str, float]] = deque(maxlen=16)
        self._user_buffer = ""
        self._user_turn_id: str | None = None
        self._last_user_chunk = ""
        self._last_user_chunk_at = 0.0
        self._last_user_text = ""
        self._turn_seq = 0
        self._last_speech_at: float | None = None
        self._processing_started_at: float | None = None
        self.last_output_audio_at: float | None = None
        self.last_turn_ended_at: float | None = None
        self._last_audio_level_emit_at: float = -1.0
        self._seen_frame_types: set[str] = set()

    def clock_now(self) -> float:
        return self._clock()

    @property
    def is_bot_speaking(self) -> bool:
        return self.current_state is SessionState.RESPONDING

    async def emit_audio_level(self, level: float, *, force: bool = False) -> None:
        """Emit throttled normalized output waveform level (0.0-1.0) for mouth sync."""
        clamped = 0.0 if level <= 0.01 else round(min(1.0, max(0.0, float(level))), 3)
        now = self._clock()
        if not force:
            if clamped == 0.0 and self.current_audio_level == 0.0:
                return
            is_boundary = (clamped == 0.0) != (self.current_audio_level == 0.0)
            if (
                not is_boundary
                and self._last_audio_level_emit_at >= 0.0
                and (now - self._last_audio_level_emit_at) < self.audio_level_interval_s
            ):
                return
        elif clamped == self.current_audio_level and self._last_audio_level_emit_at >= 0.0:
            return
        self.current_audio_level = clamped
        self._last_audio_level_emit_at = now
        if self.on_audio_level is not None:
            await self.on_audio_level(clamped)

    async def set_state(self, state: SessionState, message: str = "") -> None:
        """Emit a status transition only when the state actually changes."""
        if state == self.current_state:
            return
        if state in {SessionState.IDLE, SessionState.ENDED, SessionState.PAUSED} and self._user_buffer:
            # The turn is over (chat ended/paused) even if no assistant text arrived.
            await self.flush_user_turn()
        self.current_state = state
        if state is SessionState.PROCESSING:
            self._processing_started_at = self._clock()
            self._reported_no_response = False
        else:
            self._processing_started_at = None
        if state is not SessionState.RESPONDING and self.current_audio_level > 0.0:
            await self.emit_audio_level(0.0, force=True)
        if self.on_status is not None:
            await self.on_status(state, message)

    async def record_input_audio(
        self,
        pcm_bytes: bytes,
        *,
        sample_rate: int = 16000,
        paused: bool = False,
    ) -> None:
        if paused or not pcm_bytes:
            return
        now = self._clock()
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
            if self.current_state is SessionState.CONNECTING:
                await self.set_state(SessionState.LISTENING, "Mic ready — listening.")

        if rms >= self.speech_rms_threshold:
            if not self._reported_input_signal:
                self._reported_input_signal = True
                await self._emit_notice(f"Mic speech signal detected (RMS {rms:.0f}).")
            self._last_speech_at = now
            if self.current_state in {
                SessionState.LISTENING,
                SessionState.PROCESSING,
                SessionState.CONNECTING,
            }:
                await self.set_state(SessionState.HEARING, f"Voice detected (RMS {rms:.0f}).")
            return

        # Approximate local turn end when server-side VAD doesn't emit turn frames.
        if (
            self.current_state is SessionState.HEARING
            and self._last_speech_at is not None
            and (now - self._last_speech_at) >= self.silence_timeout_s
        ):
            await self.set_state(
                SessionState.PROCESSING,
                "Pause detected — waiting for Gemini Live response...",
            )

        if (
            self.current_state is SessionState.PROCESSING
            and self._processing_started_at is not None
            and not self._reported_no_response
            and (now - self._processing_started_at) >= self.response_warn_s
        ):
            self._reported_no_response = True
            stall_s = int(self.response_warn_s)
            await self._emit_notice(
                f"Still waiting after {stall_s}s with 0 output chunks from {self.provider_label}. "
                "Try running with `--greet` and/or `--debug-frames` to check the response path."
            )
            # Never leave the speaker in dead air: the adapter either speaks a short
            # apology or nudges the model to keep the conversation going.
            if self.on_error is not None:
                try:
                    await self.on_error(
                        f"No response from {self.provider_label} within {stall_s}s."
                    )
                except Exception:
                    logger.exception("on_error callback failed")
            # Also stop showing PROCESSING forever — the UI should offer the mic again.
            await self.set_state(SessionState.LISTENING, "Still listening — say that again?")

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
        self._last_speech_at = None
        self.last_output_audio_at = self._clock()

        await self.set_state(SessionState.RESPONDING, "Model speaking...")
        await self.emit_audio_level(pcm16_to_normalized_level(pcm_bytes))

        if not self._reported_output_active:
            self._reported_output_active = True
            await self._emit_notice(
                f"Model audio received ({sample_rate} Hz, {num_channels} ch, {len(pcm_bytes)} B/chunk). "
                "If you hear nothing, check OUTPUT_DEVICE_INDEX / speaker mute / PipeWire routing."
            )

    def _was_recently_emitted_assistant(self, norm: str, *, window_s: float = 20.0) -> bool:
        if not norm:
            return False
        now = self._clock()
        for prev_key, emitted_at in self._recent_assistant_keys:
            if (now - emitted_at) > window_s:
                continue
            if prev_key == norm:
                return True
        return False

    def _record_emitted_assistant(self, norm: str) -> None:
        if not norm:
            return
        self._last_emitted_assistant_key = norm
        self._recent_assistant_keys.append((norm, self._clock()))

    async def record_response_started(self, *, is_speaking: bool = False) -> None:
        # Keep _recent_assistant_keys intact so a second BotStartedSpeakingFrame
        # cannot wipe dedup state before on_assistant_turn_stopped arrives.
        self._last_assistant_chunk = ""
        self._last_assistant_chunk_at = 0.0
        if self._user_buffer:
            # The model started its turn, so the user's utterance is complete.
            await self.flush_user_turn()
        if self.current_state is SessionState.PAUSED:
            return
        if is_speaking:
            await self.set_state(SessionState.RESPONDING, "Model speaking...")
            return
        recently_spoke = (
            self.last_output_audio_at is not None
            and (self._clock() - self.last_output_audio_at) < 0.35
        )
        if self.current_state is SessionState.RESPONDING or recently_spoke:
            return
        await self.set_state(SessionState.PROCESSING, "Model preparing response...")

    def _next_turn_id(self, role: str) -> str:
        self._turn_seq += 1
        return f"{role}-{self._turn_seq}"

    async def record_user_transcript(self, text: str) -> None:
        """Record a user speech chunk, merging it into one live user turn.

        Speech-to-text providers stream user speech word by word. Every chunk is
        appended to the current utterance buffer and re-emitted as the same
        ``streaming`` turn, so the UI renders one line that grows in place
        instead of one row per word.
        """
        cleaned = clean_whisper_transcript(text)
        if not cleaned:
            return
        now = time.monotonic()
        # Guard against the same chunk arriving twice from parallel hooks (they
        # arrive back-to-back, unlike genuinely repeated words such as "no no").
        if cleaned == self._last_user_chunk and (now - self._last_user_chunk_at) < 0.05:
            return
        self._last_user_chunk = cleaned
        self._last_user_chunk_at = now

        buffer = _join_text_delta(self._user_buffer, cleaned)
        if not buffer or buffer == self._user_buffer:
            return
        if buffer == self._last_user_text:
            return
        self._user_buffer = buffer
        turn_id = self._user_turn_id or self._next_turn_id("user")
        self._user_turn_id = turn_id
        if self.on_transcript is not None:
            await self.on_transcript(
                TranscriptTurn(
                    session_id=self.session_id,
                    role="user",
                    text=buffer,
                    metadata={"streaming": True, "turn_id": turn_id},
                )
            )
        recently_spoke = (
            self.last_output_audio_at is not None
            and (self._clock() - self.last_output_audio_at) < 0.35
        )
        if self.current_state in {SessionState.LISTENING, SessionState.HEARING} and not recently_spoke:
            await self.set_state(SessionState.PROCESSING, "Transcript received — waiting for reply...")

    async def flush_user_turn(self) -> str:
        """Finalize the buffered user utterance and clear it.

        Called when the user's turn ends (assistant starts responding, the turn
        aggregator reports the final user message, the session pauses or ends).
        """
        text = self._user_buffer.strip()
        turn_id = self._user_turn_id
        self._user_buffer = ""
        self._user_turn_id = None
        self._last_user_chunk = ""
        self._last_user_chunk_at = 0.0
        if not text:
            return ""
        self._last_user_text = text
        # The turn id lets the UI merge this finalized row into the streaming one,
        # so a repeated utterance still gets its own turn without duplicating rows.
        if self.on_transcript is not None:
            await self.on_transcript(
                TranscriptTurn(
                    session_id=self.session_id,
                    role="user",
                    text=text,
                    metadata={"streaming": False, "turn_id": turn_id or self._next_turn_id("user")},
                )
            )
        return text

    async def record_user_turn_final(self, text: str) -> None:
        """Accept the aggregated final user message (aggregator hook)."""
        cleaned = clean_whisper_transcript(text)
        if not cleaned:
            await self.flush_user_turn()
            return
        buffer = self._user_buffer
        if buffer:
            norm_buffer = _normalize_transcript_key(buffer)
            norm_cleaned = _normalize_transcript_key(cleaned)
            if norm_cleaned == norm_buffer or norm_cleaned.endswith(norm_buffer):
                # The aggregated message only completes what we already streamed.
                self._user_buffer = cleaned if norm_cleaned != norm_buffer else buffer
                await self.flush_user_turn()
                return
            await self.flush_user_turn()
            buffer = ""
        if not buffer and cleaned == self._last_user_text:
            return
        self._last_user_text = cleaned
        if self.on_transcript is not None:
            await self.on_transcript(
                TranscriptTurn(
                    session_id=self.session_id,
                    role="user",
                    text=cleaned,
                    metadata={"streaming": False, "turn_id": self._next_turn_id("user")},
                )
            )

    async def record_assistant_text(self, text: str, *, insert_spaces: bool = True) -> None:
        """Buffer a streaming assistant transcript chunk and emit the live turn text.

        ``insert_spaces`` restores word boundaries dropped by word-sized chunk
        providers such as Gemini Live's output transcription. Token-level LLM
        streams (which already carry their own leading spaces) pass ``False``.
        """
        if not text:
            return
        if self._user_buffer:
            # The assistant starts responding: the user's turn is over.
            await self.flush_user_turn()
        if not text.strip():
            # Whitespace-only chunk: still matters for joining ("Hello" + " " + "world"),
            # but there is nothing new to show on screen yet.
            self._assistant_buffer = _join_text_delta(
                self._assistant_buffer, text, insert_spaces=insert_spaces
            )
            return
        now = time.monotonic()
        # Guard against duplicate consecutive chunks emitted by parallel hooks/frame types
        # (they arrive back-to-back, unlike genuinely repeated words such as "no no").
        if text == self._last_assistant_chunk and (now - self._last_assistant_chunk_at) < 0.05:
            return
        self._last_assistant_chunk = text
        self._last_assistant_chunk_at = now
        self._assistant_buffer = _join_text_delta(
            self._assistant_buffer, text, insert_spaces=insert_spaces
        )
        await self.set_state(SessionState.RESPONDING, "Model responding...")
        clean_stream = normalize_for_speech(self._assistant_buffer)
        if clean_stream and self.on_transcript is not None:
            turn_id = self._assistant_turn_id or self._next_turn_id("assistant")
            self._assistant_turn_id = turn_id
            await self.on_transcript(
                TranscriptTurn(
                    session_id=self.session_id,
                    role="assistant",
                    text=clean_stream,
                    metadata={"streaming": True, "turn_id": turn_id},
                )
            )

    async def record_assistant_turn_final(self, text: str) -> None:
        """Accept a finalized assistant message (e.g. aggregator hook) without duplicating."""
        cleaned = normalize_for_speech(text)
        if not cleaned:
            return
        if self._assistant_buffer.strip():
            # Streaming buffer is already populated for this turn; flush that instead.
            await self.flush_assistant_turn()
            return
        norm = _normalize_transcript_key(cleaned)
        if self._was_recently_emitted_assistant(norm):
            # The streaming row for this turn is already on screen: close it out with the
            # same turn id instead of appending a duplicate row.
            if self._assistant_turn_id is not None and self.on_transcript is not None:
                turn_id = self._assistant_turn_id
                self._assistant_turn_id = None
                await self.on_transcript(
                    TranscriptTurn(
                        session_id=self.session_id,
                        role="assistant",
                        text=cleaned,
                        metadata={"streaming": False, "turn_id": turn_id},
                    )
                )
            return
        self._record_emitted_assistant(norm)
        self._last_user_text = ""
        if self.on_transcript is not None:
            await self.on_transcript(
                TranscriptTurn(
                    session_id=self.session_id,
                    role="assistant",
                    text=cleaned,
                    metadata={"streaming": False, "turn_id": self._next_turn_id("assistant")},
                )
            )

    async def flush_assistant_turn(self, *, return_to_listening: bool = True) -> None:
        """Emit any buffered assistant text and warn if a turn produced zero audio."""
        text = normalize_for_speech(self._assistant_buffer)
        audio_in_turn = self.output_audio_chunks_in_turn
        turn_id = self._assistant_turn_id
        self._assistant_buffer = ""
        self._assistant_turn_id = None
        self._last_assistant_chunk = ""
        self._last_assistant_chunk_at = 0.0
        self._last_speech_at = None

        if text:
            norm = _normalize_transcript_key(text)
            if not self._was_recently_emitted_assistant(norm):
                self._record_emitted_assistant(norm)
                self._last_user_text = ""
                if self.on_transcript is not None:
                    await self.on_transcript(
                        TranscriptTurn(
                            session_id=self.session_id,
                            role="assistant",
                            text=text,
                            metadata={
                                "streaming": False,
                                "turn_id": turn_id or self._next_turn_id("assistant"),
                            },
                        )
                    )
        # A user utterance that never got a reply still belongs to its own turn.
        if self._user_buffer:
            await self.flush_user_turn()
        if text and audio_in_turn == 0:
            await self._emit_notice(
                f"Model sent text with 0 audio chunks in this turn — check {self.provider_label} audio/TTS configuration."
            )
        if return_to_listening:
            self.output_audio_chunks_in_turn = 0
            self.last_turn_ended_at = self._clock()
            await self.emit_audio_level(0.0, force=True)
            if self.current_state in {
                SessionState.RESPONDING,
                SessionState.PROCESSING,
            }:
                await self.set_state(SessionState.LISTENING, "Listening...")
        elif audio_in_turn == 0:
            self.output_audio_chunks_in_turn = 0
            self.last_turn_ended_at = self._clock()

    async def record_observed_frame(self, frame_name: str) -> None:
        """Log each unique frame class name emitted after the LLM once when debug_frames=True."""
        if not self.debug_frames or frame_name in self._seen_frame_types:
            return
        self._seen_frame_types.add(frame_name)
        await self._emit_notice(f"[frame] {frame_name}")

    async def report_summary(self, *, replayed_chunks: int = 0) -> None:
        """Emit concise session audio summary on teardown."""
        extra = f", replayed_chunks={replayed_chunks}" if replayed_chunks else ""
        await self._emit_notice(
            f"Audio summary: mic_chunks={self.input_audio_chunks} "
            f"(peak_rms={self.input_peak_rms:.0f}), "
            f"out_chunks={self.output_audio_chunks} ({self.output_audio_bytes} B{extra})."
        )

    async def report_error(self, message: str) -> None:
        cleaned = message.strip()
        if not cleaned:
            return
        hint = ""
        lowered = cleaned.lower()
        if "tool call validation failed" in lowered or "not in request.tools" in lowered:
            hint = (
                " The model called a tool name that is not available in this session; "
                "only the tools listed in the 'Available tools' section of the system "
                "prompt can be called."
            )
        await self._emit_notice(f"Pipeline error: {cleaned}{hint}")
        # Never leave the speaker in silence after a failed turn: the adapter decides
        # how to speak or nudge (TTS fallback / model nudge).
        if self.on_error is not None:
            try:
                await self.on_error(cleaned)
            except Exception:
                logger.exception("on_error callback failed")

    async def _emit_notice(self, message: str) -> None:
        if self.on_notice is not None:
            await self.on_notice(message)


async def wait_for_tracker_speech_end(
    tracker: TranscriptAndAudioTracker,
    *,
    pre_speech_timeout_s: float = 4.0,
    drain_s: float = 1.2,
    silence_fallback_s: float = 2.0,
    max_wait_s: float = 25.0,
    poll_interval_s: float = 0.1,
    should_abort: Callable[[], bool] | None = None,
) -> None:
    """Wait until the assistant finishes speaking its closing reply and playback drains.

    Handles both cases cleanly:
    - Model already speaking when `end_conversation` fires: waits for turn end + drain.
    - Model invokes `end_conversation` first, then speaks its goodbye: waits up to
      `pre_speech_timeout_s` for new audio/speech, then waits for turn end + drain.
    - Missing turn-end frame fallback: treats `silence_fallback_s` without new output
      audio chunks as finished so teardown never hangs until `max_wait_s`.
    """
    start = tracker.clock_now()
    baseline_chunks = tracker.output_audio_chunks
    baseline_turn_end = tracker.last_turn_ended_at
    saw_activity = tracker.current_state is SessionState.RESPONDING
    fallback_s = max(drain_s, silence_fallback_s)
    processing_timeout_s = max(pre_speech_timeout_s, 6.0)

    while True:
        if should_abort is not None and should_abort():
            return

        now = tracker.clock_now()
        elapsed = now - start
        if elapsed >= max_wait_s:
            return

        has_new_audio = tracker.output_audio_chunks > baseline_chunks
        turn_ended_since_start = (
            tracker.last_turn_ended_at is not None
            and tracker.last_turn_ended_at != baseline_turn_end
        )
        if has_new_audio or turn_ended_since_start or tracker.current_state is SessionState.RESPONDING:
            saw_activity = True

        last_audio_at = tracker.last_output_audio_at
        since_last_audio = (now - last_audio_at) if last_audio_at is not None else None

        if saw_activity:
            if tracker.current_state not in {SessionState.RESPONDING, SessionState.PROCESSING}:
                if since_last_audio is None or since_last_audio >= drain_s:
                    return
            elif (
                tracker.current_state is SessionState.RESPONDING
                and since_last_audio is not None
                and since_last_audio >= fallback_s
            ):
                return
            elif (
                tracker.current_state is SessionState.PROCESSING
                and not has_new_audio
                and elapsed >= processing_timeout_s
            ):
                return
        elif tracker.current_state is SessionState.PROCESSING:
            if elapsed >= processing_timeout_s:
                return
        elif elapsed >= pre_speech_timeout_s:
            if since_last_audio is None or since_last_audio >= drain_s:
                return

        await asyncio.sleep(poll_interval_s)

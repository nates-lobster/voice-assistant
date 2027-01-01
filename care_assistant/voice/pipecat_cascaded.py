"""Optional segmented STT -> LLM -> TTS Pipecat adapter (Phase 4E).

Selected only when `VOICE_PIPELINE_MODE=segmented`; unified speech-to-speech
(Gemini Live) remains the default mode. All provider and Pipecat imports
are deferred to `start()` so config checks, unit tests, and hardware-free
environments run without optional voice extras installed.

Pipeline topology:
    transport.input()
      -> pause_gate (half-duplex gate + mic pause/timed-sequence mute)
      -> STT service
      -> user_aggregator (Silero VAD + silence or Smart Turn endpointing)
      -> LLM service
      -> TTS service
      -> output_observer
      -> transport.output()
      -> assistant_aggregator
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from care_assistant.core.config import Settings
from care_assistant.core.events import SessionState
from care_assistant.voice.observer import (
    AudioLevelCallback,
    HalfDuplexAudioGate,
    NoticeCallback,
    StatusCallback,
    TranscriptAndAudioTracker,
    wait_for_tracker_speech_end,
)
from care_assistant.voice.pipecat_gemini import (
    TranscriptCallback,
    VoiceDependencyError,
    _build_output_observer,
    _build_pause_gate,
    _build_pipeline_params,
    _extract_transcript_text,
    _format_tools_for_pipecat,
    _optional_frame_types,
    _register_tool_handlers,
)
from care_assistant.voice.piper_runtime import (
    DEFAULT_PIPER_VOICE,
    FillerAudioBank,
    PiperVoiceRegistry,
    build_piper_tts_service,
    get_default_piper_registry,
)
from care_assistant.voice.speech_text import normalize_for_speech
from care_assistant.voice.timed_sequence import clean_word_sequence, run_timed_word_sequence

logger = logging.getLogger(__name__)

DEFAULT_GROQ_STT_MODEL = "whisper-large-v3-turbo"
DEFAULT_GROQ_LLM_MODEL = "openai/gpt-oss-20b"

# Applied strictly inside segmented Groq mode so Gemini Live prompts remain untouched.
CASCADED_RESPONSE_STYLE_INSTRUCTION = (
    "## Voice Response Pacing\n\n"
    "- Speak in a relaxed, natural rhythm: usually 1 to 3 complete sentences, and "
    "longer when telling a story, reminiscing, or guiding an activity.\n"
    "- Use clear punctuation and avoid tiny clipped one- or two-word filler fragments "
    "so spoken pace and tone stay calm and consistent.\n"
    "- Output plain spoken words only: no emojis, markdown, or abbreviations "
    "(spell out degrees Fahrenheit, miles per hour, and percent)."
)


def append_cascaded_response_style(system_prompt: str) -> str:
    """Append concise sentence-opener pacing guidance for cascaded TTS pipelines."""
    base = system_prompt.strip()
    if CASCADED_RESPONSE_STYLE_INSTRUCTION in base:
        return base
    if not base:
        return CASCADED_RESPONSE_STYLE_INSTRUCTION
    return f"{base}\n\n---\n\n{CASCADED_RESPONSE_STYLE_INSTRUCTION}"


def build_word_list_text(
    words: Sequence[str],
    gap_s: float,
    *,
    mode: str = "list",
    tts_provider: str = "",
) -> str:
    """Render a word list as ONE piece of text with pauses between the words.

    Per-word synthesis slurs words together; one synthesis with separators keeps every
    word clear. ``mode``: "list" (commas), "list_pauses" (provider pause tags), and
    anything else falls back to commas.
    """
    cleaned = clean_word_sequence(words)
    if not cleaned:
        return ""
    pause = max(0.2, min(3.0, float(gap_s)))
    if str(mode).strip().lower() == "list_pauses" and str(tts_provider).strip().lower() == "deepgram":
        # Deepgram Aura voices understand <#seconds#> pause tags.
        return f"<#{pause:.2f}#>".join(cleaned)
    return ", ".join(cleaned) + "."


class PipecatCascadedAdapter:
    """Streaming cascaded voice pipeline conforming to `VoiceSessionAdapter`."""

    def __init__(
        self,
        settings: Settings,
        *,
        on_transcript: TranscriptCallback | None = None,
        on_notice: NoticeCallback | None = None,
        on_status: StatusCallback | None = None,
        on_audio_level: AudioLevelCallback | None = None,
        debug_frames: bool = False,
        piper_registry: PiperVoiceRegistry | None = None,
        filler_bank: FillerAudioBank | None = None,
    ) -> None:
        self.settings = settings
        self.on_transcript = on_transcript
        self.on_notice = on_notice
        self.on_status = on_status
        self.on_audio_level = on_audio_level
        self.debug_frames = debug_frames
        self._piper_registry = piper_registry or get_default_piper_registry()
        self._filler_bank: FillerAudioBank | None = filler_bank
        self._paused = False
        self._timed_sequence_active = False
        self._assessment_hold = False
        self._media_playing = False
        self._stopping = False
        self._last_error_fallback_at = float("-inf")
        self._session_id: str | None = None
        self._task: Any | None = None
        self._runner_task: asyncio.Task[None] | None = None
        self._tracker: TranscriptAndAudioTracker | None = None
        self._audio_gate: HalfDuplexAudioGate | None = None
        self._stt: Any | None = None
        self._llm: Any | None = None
        self._tts: Any | None = None
        self._context: Any | None = None
        self._mods: dict[str, Any] | None = None
        self._sequence_baseline: tuple[int, float | None] | None = None

    async def start(
        self,
        session_id: str,
        system_prompt: str,
        tools: Sequence[Any] = (),
    ) -> None:
        """Open local audio I/O and start the cascaded speech pipeline."""
        self.settings.validate_for_live_voice()
        mods = _import_cascaded_pipecat()
        self._mods = mods
        self._session_id = session_id
        self._paused = False
        self._timed_sequence_active = False
        self._assessment_hold = False
        self._media_playing = False
        self._stopping = False
        self._sequence_baseline = None

        async def _guarded_status(state: SessionState, message: str) -> None:
            if self._paused or self._timed_sequence_active or self.on_status is None:
                return
            await self.on_status(state, message)

        async def _guarded_audio_level(level: float) -> None:
            if self.on_audio_level is None:
                return
            suppressed = self._paused or self._stopping
            await self.on_audio_level(0.0 if suppressed else level)

        async def _guarded_transcript(turn: Any) -> None:
            await self.on_transcript(turn)  # type: ignore[misc]
            # Keep the context from growing without bound during long runs: once it is
            # large enough, condense the oldest turns into a short recap message.
            if getattr(turn, "role", "") == "user":
                await self._maybe_trim_context()

        self._tracker = TranscriptAndAudioTracker(
            session_id,
            on_transcript=_guarded_transcript if self.on_transcript is not None else None,
            on_notice=self.on_notice,
            on_status=_guarded_status if self.on_status is not None else None,
            on_audio_level=_guarded_audio_level if self.on_audio_level is not None else None,
            on_error=self._on_tracker_error,
            silence_timeout_ms=self.settings.silence_timeout_ms,
            debug_frames=self.debug_frames,
            provider_label=f"{self.settings.cascade_llm_provider} segmented pipeline",
        )

        if self.on_status is not None:
            await self.on_status(
                SessionState.CONNECTING,
                f"Connecting segmented pipeline ({self.settings.stt_provider} -> "
                f"{self.settings.cascade_llm_provider} -> {self.settings.tts_provider})...",
            )

        half_duplex_gate = HalfDuplexAudioGate(
            allow_barge_in=self.settings.allow_barge_in,
            noise_gate_rms=float(self.settings.noise_gate_rms),
            echo_tail_ms=self.settings.echo_tail_ms,
        )
        self._audio_gate = half_duplex_gate

        pause_gate = _build_pause_gate(
            mods["FrameProcessor"],
            mods["InputAudioRawFrame"],
            mods["TranscriptionFrameTypes"],
            is_paused=lambda: (
                self._paused
                or self._timed_sequence_active
                or self._media_playing
                or self._stopping
            ),
            tracker=self._tracker,
            audio_gate=half_duplex_gate,
            sample_rate=self.settings.audio_input_sample_rate,
        )
        transport = mods["LocalAudioTransport"](
            mods["LocalAudioTransportParams"](
                audio_in_enabled=True,
                audio_out_enabled=True,
                audio_in_sample_rate=self.settings.audio_input_sample_rate,
                audio_out_sample_rate=self.settings.audio_output_sample_rate,
                input_device_index=self.settings.input_device_index,
                output_device_index=self.settings.output_device_index,
            )
        )

        # Pre-load resident Piper ONNX voice & optional filler clips once off the event loop.
        if self.settings.tts_provider == "piper":
            await self._warmup_piper_assets()

        stt = _build_stt_service(self.settings)
        llm = _build_llm_service(self.settings)
        tts = _build_tts_service(self.settings, piper_registry=self._piper_registry)
        self._stt = stt
        self._llm = llm
        self._tts = tts
        _register_tool_handlers(llm, tools)

        vad_analyzer = _build_silero_vad_analyzer(mods, self.settings)
        vad_processor_cls = mods.get("VADProcessor")
        vad_processor: Any | None = None
        attach_vad_to_aggregator = True
        if vad_analyzer is not None and vad_processor_cls is not None:
            try:
                vad_processor = vad_processor_cls(vad_analyzer=vad_analyzer)
                attach_vad_to_aggregator = False
            except TypeError:
                vad_processor = None
                attach_vad_to_aggregator = True

        effective_prompt = (
            append_cascaded_response_style(system_prompt)
            if self.settings.cascade_llm_provider == "groq"
            else system_prompt
        )
        user_agg, assistant_agg, context = _build_cascaded_aggregators(
            mods,
            llm=llm,
            system_prompt=effective_prompt,
            tools=tools,
            settings=self.settings,
            vad_analyzer=vad_analyzer if attach_vad_to_aggregator else None,
        )
        self._context = context
        _register_aggregator_transcript_handlers(user_agg, assistant_agg, self._tracker)

        assessment_hold_gate = _build_assessment_hold_gate(
            mods,
            is_held=lambda: self._assessment_hold,
        )

        whole_turn_buffer: Any | None = None
        speech_text_sanitizer: Any | None = None
        if (
            self.settings.tts_provider == "piper"
            and self.settings.piper_synthesis_mode == "turn"
        ):
            whole_turn_buffer = _build_whole_turn_text_buffer(mods, tracker=self._tracker)
        if whole_turn_buffer is None:
            speech_text_sanitizer = _build_speech_text_sanitizer(mods, tracker=self._tracker)

        # The upstream text processors above already feed the tracker from the raw LLM
        # token stream; TTS re-emits the same sentences as TTSTextFrame downstream, so
        # only let the output observer record text when no processor did it.
        output_observer = _build_output_observer(
            mods,
            tracker=self._tracker,
            audio_gate=half_duplex_gate,
            is_timed_sequence_active=lambda: self._timed_sequence_active,
            record_text_frames=(whole_turn_buffer is None and speech_text_sanitizer is None),
        )

        filler_processor: Any | None = None
        if (
            self.settings.enable_filler_audio
            and self._filler_bank is not None
            and self._filler_bank.is_ready
        ):
            filler_processor = _build_filler_processor(
                mods,
                filler_bank=self._filler_bank,
                tracker=self._tracker,
                is_suppressed=lambda: (
                    self._paused
                    or self._timed_sequence_active
                    or self._assessment_hold
                    or self._stopping
                ),
            )

        transport_input = transport.input()
        transport_output = transport.output()
        stages: list[Any] = [transport_input, pause_gate]
        if vad_processor is not None:
            stages.append(vad_processor)
        stages.append(stt)
        if user_agg is not None:
            stages.append(user_agg)
        if assessment_hold_gate is not None:
            stages.append(assessment_hold_gate)
        stages.append(llm)
        if whole_turn_buffer is not None:
            stages.append(whole_turn_buffer)
        elif speech_text_sanitizer is not None:
            stages.append(speech_text_sanitizer)
        stages.append(tts)
        if filler_processor is not None:
            stages.append(filler_processor)
        stages.extend([output_observer, transport_output])
        if assistant_agg is not None:
            stages.append(assistant_agg)

        pipeline = mods["Pipeline"](stages)
        pipeline_params = _build_pipeline_params(
            mods["PipelineParams"],
            allow_interruptions=self.settings.allow_barge_in,
            audio_in_sample_rate=self.settings.audio_input_sample_rate,
            audio_out_sample_rate=self.settings.audio_output_sample_rate,
        )
        task = mods["PipelineTask"](pipeline, params=pipeline_params)
        try:
            runner = mods["PipelineRunner"](handle_sigint=False)
        except TypeError:
            runner = mods["PipelineRunner"]()

        self._task = task
        self._runner_task = asyncio.create_task(runner.run(task))
        logger.info(
            "Started segmented voice session %s (stt=%s, llm=%s, tts=%s, "
            "turn_detection=%s, vad_stop=%.2fs, vad_processor=%s, filler=%s, "
            "in=%dHz, out=%dHz, silence=%dms, barge_in=%s, debug_frames=%s)",
            session_id,
            self.settings.stt_provider,
            self.settings.cascade_llm_provider,
            self.settings.tts_provider,
            self.settings.turn_detection_mode,
            self.settings.vad_stop_secs,
            vad_processor is not None,
            filler_processor is not None,
            self.settings.audio_input_sample_rate,
            self.settings.audio_output_sample_rate,
            self.settings.silence_timeout_ms,
            self.settings.allow_barge_in,
            self.debug_frames,
        )

    async def _warmup_piper_assets(self) -> None:
        """Load the resident Piper ONNX voice and optional filler WAV bank once."""
        voice = self.settings.tts_voice.strip() or DEFAULT_PIPER_VOICE
        model_dir = Path(self.settings.piper_model_dir) if self.settings.piper_model_dir else None
        try:
            voice_obj = await asyncio.to_thread(
                self._piper_registry.load_voice,
                voice,
                model_dir=model_dir,
                use_cuda=False,
            )
        except Exception as exc:
            logger.warning("Could not pre-load Piper voice '%s': %s", voice, exc)
            return

        if (
            voice_obj is not None
            and self.settings.enable_filler_audio
            and (self._filler_bank is None or not self._filler_bank.is_ready)
        ):
            try:
                self._filler_bank = await asyncio.to_thread(
                    FillerAudioBank.prerender,
                    self.settings.filler_phrases,
                    voice_obj=voice_obj,
                    registry=self._piper_registry,
                )
            except Exception as exc:
                logger.warning("Could not pre-render Piper filler clips: %s", exc)

    async def set_paused(self, paused: bool) -> None:
        """Gate incoming microphone audio frames without tearing down the session."""
        if not paused and self._media_playing:
            # The user explicitly tapped Resume — that wins over the media mute.
            self._media_playing = False
            logger.info("Cascaded voice session %s media mute cleared by explicit resume", self._session_id)
        self._paused = paused
        if self._tracker is not None:
            if paused:
                await self._tracker.emit_audio_level(0.0, force=True)
            else:
                await self._tracker.set_state(
                    SessionState.LISTENING, "Audio resumed — listening."
                )
        logger.info("Cascaded voice session %s paused=%s", self._session_id, paused)

    def set_assessment_hold(self, enabled: bool) -> None:
        """Suppress automatic LLM turn generation until the speaker taps Continue."""
        self._assessment_hold = bool(enabled)
        logger.info("Cascaded voice session %s assessment_hold=%s", self._session_id, self._assessment_hold)

    def set_media_playing(self, playing: bool) -> None:
        """Mute the microphone while media (video/music) is playing.

        Otherwise the mic hears the video, turn detection fires, and the model answers
        the TV. Output audio keeps flowing so the assistant can still be heard.
        """
        playing = bool(playing)
        if playing == self._media_playing:
            return
        self._media_playing = playing
        logger.info(
            "Cascaded voice session %s media_playing=%s (microphone %s)",
            self._session_id,
            playing,
            "muted" if playing else "live",
        )
        if self._audio_gate is not None:
            self._audio_gate.clear()
        if self._tracker is not None:
            message = (
                "Mic muted while media plays — tap to talk when you need to."
                if playing
                else "Listening again."
            )
            try:
                asyncio.get_running_loop().create_task(self._tracker.emit_notice(message))
            except RuntimeError:
                pass

    def _context_messages(self) -> list[dict[str, Any]] | None:
        context = self._context
        if context is None:
            return None
        messages = getattr(context, "messages", None)
        if not isinstance(messages, list):
            return None
        return messages

    async def reset_conversation_context(self, note: str = "") -> None:
        """Drop the accumulated conversation and keep only the system prompt (+ recap).

        A long assessment run otherwise grows a huge verbatim transcript that the model
        keeps re-reading; that is what produced "Failed to parse tool call arguments as
        JSON" (a malformed tool call after a very long context).
        """
        messages = self._context_messages()
        if messages is None:
            return
        system = next(
            (m for m in messages if isinstance(m, dict) and m.get("role") == "system"),
            None,
        )
        kept: list[dict[str, Any]] = [system] if system is not None else []
        if note.strip():
            kept.append({"role": "system", "content": note.strip()})
        messages[:] = kept
        logger.info(
            "Cascaded voice session %s context reset (%d messages kept)",
            self._session_id,
            len(kept),
        )

    async def _maybe_trim_context(self, *, threshold: int = 36, keep_turns: int = 20) -> None:
        """Condense the oldest turns once the conversation grows past ``threshold``."""
        if self._assessment_hold or self._timed_sequence_active or self._stopping:
            return
        messages = self._context_messages()
        if messages is None or len(messages) <= threshold:
            return
        try:
            await self.trim_conversation_context(keep_turns=keep_turns)
        except Exception:
            logger.debug("context trim failed", exc_info=True)

    async def trim_conversation_context(self, keep_turns: int = 12) -> int:
        """Keep the newest ``keep_turns`` messages and replace the rest with a short recap."""
        messages = self._context_messages()
        if messages is None:
            return 0
        system = [m for m in messages if isinstance(m, dict) and m.get("role") == "system"]
        body = [m for m in messages if isinstance(m, dict) and m.get("role") != "system"]
        keep = max(2, int(keep_turns))
        if len(body) <= keep:
            return 0
        dropped, kept = body[:-keep], body[-keep:]
        recap_lines: list[str] = []
        for message in dropped:
            role = str(message.get("role", "user"))
            content = str(message.get("content", ""))
            recap_lines.append(f"- {role}: {' '.join(content.split())[:160]}")
        recap = (
            "Earlier in this session (condensed log of what happened so far; "
            "the full wording is not repeated):\n" + "\n".join(recap_lines[-12:])
        )
        messages[:] = [*(system or []), {"role": "system", "content": recap}, *kept]
        logger.info(
            "Cascaded voice session %s context trimmed: dropped %d messages",
            self._session_id,
            len(dropped),
        )
        return len(dropped)

    async def _on_tracker_error(self, message: str) -> None:
        """Speak a short apology instead of leaving the speaker in silence.

        A failed tool call or provider error would otherwise abort the turn with no
        audio at all, which feels like the assistant simply stopped responding.
        """
        if self._stopping or self._paused or self._timed_sequence_active:
            return
        tts = self._tts
        mods = self._mods or {}
        tts_speak_cls = mods.get("TTSSpeakFrame")
        if tts is None or tts_speak_cls is None:
            return
        now = time.monotonic()
        if now - self._last_error_fallback_at < 20.0:
            return
        self._last_error_fallback_at = now
        lowered = message.lower()
        if "tool" in lowered:
            text = "Sorry, that tool did not work just now. Could you say that again?"
        else:
            text = "Sorry, something went wrong on my side. Could you say that again?"
        try:
            try:
                frame = tts_speak_cls(text, append_to_context=False)
            except TypeError:
                frame = tts_speak_cls(text)
            await tts.queue_frame(frame)
        except Exception:
            logger.exception("Could not speak the tool-error fallback")

    async def release_assessment_turn(
        self,
        prompt_text: str = "I am finished with my answer. Please continue.",
    ) -> None:
        """Release assessment hold and trigger the LLM to advance once the user clicks Continue."""
        self._assessment_hold = False
        task = self._task
        mods = self._mods or {}
        if task is None:
            return
        append_cls = mods.get("LLMMessagesAppendFrame")
        run_cls = mods.get("LLMRunFrame")
        try:
            if append_cls is not None:
                await task.queue_frames(
                    [append_cls(messages=[{"role": "user", "content": prompt_text}], run_llm=True)]
                )
                return
            if self._context is not None and run_cls is not None and hasattr(self._context, "add_message"):
                self._context.add_message({"role": "user", "content": prompt_text})
                await task.queue_frames([run_cls()])
        except Exception:
            logger.debug("Could not enqueue manual assessment continue frame", exc_info=True)

    async def wait_for_speech_end(
        self,
        *,
        pre_speech_timeout_s: float = 4.0,
        drain_s: float = 1.2,
        max_wait_s: float = 25.0,
    ) -> None:
        """Wait until any active or imminent closing speech finishes playing."""
        tracker = self._tracker
        session_id = self._session_id
        if tracker is None or session_id is None:
            return
        await wait_for_tracker_speech_end(
            tracker,
            pre_speech_timeout_s=pre_speech_timeout_s,
            drain_s=drain_s,
            max_wait_s=max_wait_s,
            should_abort=lambda: self._tracker is not tracker or self._session_id != session_id,
        )

    async def stop(self) -> None:
        """Cancel background tasks and Pipecat pipeline, flush transcripts, report stats."""
        self._stopping = True
        task = self._task
        runner_task = self._runner_task
        tracker = self._tracker
        audio_gate = self._audio_gate
        self._task = None
        self._runner_task = None
        self._tracker = None
        self._audio_gate = None
        self._stt = None
        self._llm = None
        self._tts = None
        self._context = None
        self._mods = None
        self._paused = False
        self._timed_sequence_active = False
        self._assessment_hold = False
        self._sequence_baseline = None

        if task is not None and hasattr(task, "cancel"):
            try:
                await task.cancel()
            except Exception:
                logger.exception("Error while cancelling segmented Pipecat task")

        if runner_task is not None and not runner_task.done():
            try:
                await asyncio.wait_for(asyncio.shield(runner_task), timeout=3.0)
            except asyncio.TimeoutError:
                runner_task.cancel()
                try:
                    await runner_task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    logger.exception("Pipecat runner exited with error during stop")
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.exception("Pipecat runner exited with error during stop")

        if tracker is not None:
            await tracker.flush_user_turn()
            await tracker.flush_assistant_turn(return_to_listening=False)
            await tracker.report_summary(
                replayed_chunks=audio_gate.buffered_replayed_chunks
                if audio_gate is not None
                else 0
            )

        self._session_id = None
        self._stopping = False

    async def speak_word_list(
        self,
        words: Sequence[str],
        gap_s: float = 1.0,
    ) -> None:
        """Speak a whole word list in ONE synthesis, with pauses between the words.

        Per-word synthesis slurs words together (each word is a separate TTS request and
        the boundary is lost). Speaking the list as a single sentence keeps every word
        clear and still paces it. ``gap_s`` becomes the pause between words.

        ``ASSESSMENT_WORD_PACING`` selects the style: ``list`` (commas), ``list_pauses``
        (provider pause tags, e.g. Deepgram ``<#0.7#>``), or ``timed`` (old per-word
        hardware-timed mode).
        """
        cleaned = clean_word_sequence(words)
        if not cleaned:
            return
        mode = str(getattr(self.settings, "assessment_word_pacing", "list") or "list").strip().lower()
        if mode == "timed":
            await self.speak_timed_sequence(cleaned, gap_s=gap_s)
            return
        pause = max(0.2, min(3.0, float(gap_s)))
        text = build_word_list_text(
            cleaned,
            pause,
            mode=mode,
            tts_provider=str(getattr(self.settings, "tts_provider", "")),
        )

        tts = self._tts
        tracker = self._tracker
        session_id = self._session_id
        mods = self._mods or {}
        tts_speak_cls = mods.get("TTSSpeakFrame")
        if tts is None or tracker is None or session_id is None or tts_speak_cls is None:
            logger.warning("speak_word_list called without an active segmented voice session")
            return

        self._timed_sequence_active = True

        def _should_abort() -> bool:
            return (
                self._stopping
                or self._session_id != session_id
                or self._tts is not tts
                or self._tracker is not tracker
            )

        self._sequence_baseline = (tracker.output_audio_chunks, tracker.last_turn_ended_at)
        try:
            try:
                frame = tts_speak_cls(text, append_to_context=False)
            except TypeError:
                frame = tts_speak_cls(text)
            await tts.queue_frame(frame)
            await self._wait_for_sequence_word_end(
                session_id=session_id,
                timeout_s=max(10.0, 2.0 + len(cleaned) * (pause + 1.0)),
                should_abort=_should_abort,
            )
        finally:
            self._timed_sequence_active = False
            self._sequence_baseline = None

    async def speak_timed_sequence(
        self,
        words: Sequence[str],
        gap_s: float = 1.0,
    ) -> None:
        """Speak words directly through TTS with exact gaps, bypassing the LLM.

        Used for standardized list presentation (e.g. CVLT trials). Microphone
        audio is muted and assistant transcript capture is suppressed while
        the sequence is playing.
        """
        tts = self._tts
        tracker = self._tracker
        session_id = self._session_id
        mods = self._mods or {}
        tts_speak_cls = mods.get("TTSSpeakFrame")
        if tts is None or tracker is None or session_id is None or tts_speak_cls is None:
            logger.warning("speak_timed_sequence called without an active segmented voice session")
            return

        self._timed_sequence_active = True

        def _should_abort() -> bool:
            return (
                self._stopping
                or self._session_id != session_id
                or self._tts is not tts
                or self._tracker is not tracker
            )

        async def _speak_word(word: str) -> None:
            self._sequence_baseline = (
                tracker.output_audio_chunks,
                tracker.last_turn_ended_at,
            )
            try:
                frame = tts_speak_cls(word, append_to_context=False)
            except TypeError:
                frame = tts_speak_cls(word)
            await tts.queue_frame(frame)

        async def _wait_word_end(word: str, _index: int) -> None:
            timeout_s = max(4.0, 3.0 + len(word) * 0.25)
            await self._wait_for_sequence_word_end(
                session_id=session_id,
                timeout_s=timeout_s,
                should_abort=_should_abort,
            )

        async def _sleep(seconds: float) -> None:
            await self._abortable_sleep(seconds, _should_abort)

        try:
            await run_timed_word_sequence(
                words,
                gap_s=gap_s,
                speak_word=_speak_word,
                wait_for_word_end=_wait_word_end,
                sleep=_sleep,
                should_abort=_should_abort,
            )
        finally:
            self._timed_sequence_active = False
            self._sequence_baseline = None

    async def _wait_for_sequence_word_end(
        self,
        *,
        session_id: str,
        timeout_s: float,
        should_abort: Callable[[], bool],
    ) -> None:
        tracker = self._tracker
        if tracker is None:
            return
        baseline = self._sequence_baseline
        self._sequence_baseline = None
        baseline_chunks, baseline_turn_end = (
            baseline
            if baseline is not None
            else (tracker.output_audio_chunks, tracker.last_turn_ended_at)
        )
        start = tracker.clock_now()
        while True:
            if should_abort() or self._session_id != session_id:
                return
            tracker = self._tracker
            if tracker is None:
                return
            now = tracker.clock_now()
            if now - start >= timeout_s:
                return
            audio_started = tracker.output_audio_chunks > baseline_chunks
            turn_ended = (
                tracker.last_turn_ended_at is not None
                and tracker.last_turn_ended_at != baseline_turn_end
            )
            if turn_ended:
                return
            if audio_started and tracker.last_output_audio_at is not None:
                since_audio = now - tracker.last_output_audio_at
                if tracker.current_state not in {
                    SessionState.RESPONDING,
                    SessionState.PROCESSING,
                }:
                    if since_audio >= 0.15:
                        return
                elif since_audio >= 1.0:
                    return
            await asyncio.sleep(0.02)

    async def _abortable_sleep(
        self,
        seconds: float,
        should_abort: Callable[[], bool],
    ) -> None:
        if seconds <= 0:
            return
        loop = asyncio.get_running_loop()
        deadline = loop.time() + seconds
        while True:
            if should_abort():
                return
            remaining = deadline - loop.time()
            if remaining <= 0:
                return
            await asyncio.sleep(min(0.05, remaining))


def _register_aggregator_transcript_handlers(
    user_agg: Any | None,
    assistant_agg: Any | None,
    tracker: TranscriptAndAudioTracker,
) -> None:
    """Hook universal LLMContextAggregatorPair turn events for cascade transcripts."""
    if user_agg is not None and hasattr(user_agg, "event_handler"):
        try:

            @user_agg.event_handler("on_user_turn_stopped")
            async def _on_user_turn(_agg: Any, _strategy: Any, message: Any) -> None:
                text = _extract_transcript_text(message)
                if text:
                    await tracker.record_user_turn_final(text)

        except Exception:
            logger.debug("on_user_turn_stopped hook unavailable")

    if assistant_agg is not None and hasattr(assistant_agg, "event_handler"):
        try:

            @assistant_agg.event_handler("on_assistant_turn_stopped")
            async def _on_assistant_turn(_agg: Any, message: Any) -> None:
                text = _extract_transcript_text(message)
                if text:
                    await tracker.record_assistant_turn_final(text)

        except Exception:
            logger.debug("on_assistant_turn_stopped hook unavailable")


def _import_cascaded_pipecat() -> dict[str, Any]:
    """Import shared Pipecat primitives for cascaded mode (no provider imports)."""
    try:
        from pipecat.frames import frames as frames_mod
        from pipecat.pipeline.pipeline import Pipeline
        from pipecat.pipeline.runner import PipelineRunner
        from pipecat.pipeline.task import PipelineParams, PipelineTask
        from pipecat.processors.frame_processor import FrameProcessor
        from pipecat.transports.local.audio import (
            LocalAudioTransport,
            LocalAudioTransportParams,
        )
    except ImportError as exc:
        raise VoiceDependencyError(
            "Missing voice dependencies. Install PortAudio and run `uv sync --extra voice`."
        ) from exc

    try:
        from pipecat.processors.aggregators.llm_context import LLMContext
        from pipecat.processors.aggregators.llm_response_universal import (
            LLMContextAggregatorPair,
            LLMUserAggregatorParams,
        )
    except ImportError as exc:
        raise VoiceDependencyError(
            "Cascaded voice mode requires the Pipecat LLMContextAggregatorPair. "
            "Upgrade pipecat-ai or run `uv sync --extra cascaded`."
        ) from exc

    try:
        from pipecat.audio.vad.silero import SileroVADAnalyzer
        from pipecat.audio.vad.vad_analyzer import VADParams
    except ImportError as exc:
        raise VoiceDependencyError(
            "Cascaded voice mode requires local Silero VAD. "
            "Run `uv sync --extra cascaded` (or `uv sync --extra voice --extra cascaded`)."
        ) from exc

    user_turn_strategies_cls: Any | None = None
    vad_user_start_cls: Any | None = None
    transcription_user_start_cls: Any | None = None
    speech_timeout_stop_cls: Any | None = None
    try:
        from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import (
            SpeechTimeoutUserTurnStopStrategy,
        )
        from pipecat.turns.user_turn_strategies import (
            TranscriptionUserTurnStartStrategy,
            UserTurnStrategies,
            VADUserTurnStartStrategy,
        )

        user_turn_strategies_cls = UserTurnStrategies
        vad_user_start_cls = VADUserTurnStartStrategy
        transcription_user_start_cls = TranscriptionUserTurnStartStrategy
        speech_timeout_stop_cls = SpeechTimeoutUserTurnStopStrategy
    except ImportError:
        logger.debug("Cascaded turn strategy classes not available in this Pipecat version")

    smart_turn_stop_cls: Any | None = None
    local_smart_turn_cls: Any | None = None
    try:
        from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import (
            LocalSmartTurnAnalyzerV3,
        )
        from pipecat.turns.user_stop.turn_analyzer_user_turn_stop_strategy import (
            TurnAnalyzerUserTurnStopStrategy,
        )

        local_smart_turn_cls = LocalSmartTurnAnalyzerV3
        smart_turn_stop_cls = TurnAnalyzerUserTurnStopStrategy
    except ImportError:
        logger.debug("Local Smart Turn classes not available in this Pipecat version")

    vad_processor_cls: Any | None = None
    try:
        from pipecat.processors.audio.vad_processor import VADProcessor

        vad_processor_cls = VADProcessor
    except ImportError:
        logger.debug("VADProcessor not available in this Pipecat version")

    return {
        "FrameProcessor": FrameProcessor,
        "InputAudioRawFrame": frames_mod.InputAudioRawFrame,
        "OutputAudioRawFrame": getattr(frames_mod, "OutputAudioRawFrame", None),
        "OutputAudioFrameTypes": _optional_frame_types(
            frames_mod, ("OutputAudioRawFrame", "TTSAudioRawFrame")
        ),
        "TranscriptionFrameTypes": _optional_frame_types(
            frames_mod, ("TranscriptionFrame",)
        ),
        "UserStartedSpeakingFrameTypes": _optional_frame_types(
            frames_mod, ("VADUserStartedSpeakingFrame", "UserStartedSpeakingFrame")
        ),
        "UserStoppedSpeakingFrameTypes": _optional_frame_types(
            frames_mod, ("VADUserStoppedSpeakingFrame", "UserStoppedSpeakingFrame")
        ),
        "AssistantTextFrameTypes": _optional_frame_types(
            frames_mod, ("TTSTextFrame", "LLMTextFrame", "TextFrame")
        )[:1],
        "LLMTextFrameTypes": _optional_frame_types(
            frames_mod, ("LLMTextFrame", "TextFrame")
        ),
        "TextFrame": getattr(frames_mod, "TextFrame", None)
        or getattr(frames_mod, "LLMTextFrame", None),
        "LLMResponseStartFrameTypes": _optional_frame_types(
            frames_mod, ("LLMFullResponseStartFrame",)
        ),
        "LLMResponseEndFrameTypes": _optional_frame_types(
            frames_mod, ("LLMFullResponseEndFrame",)
        ),
        "EndFrameTypes": _optional_frame_types(frames_mod, ("EndFrame",)),
        "CancelFrameTypes": _optional_frame_types(frames_mod, ("CancelFrame",)),
        "BotSpeakingFrameTypes": _optional_frame_types(
            frames_mod, ("BotStartedSpeakingFrame",)
        ),
        "ResponseStartFrameTypes": _optional_frame_types(
            frames_mod, ("LLMFullResponseStartFrame", "BotStartedSpeakingFrame")
        ),
        "TurnEndFrameTypes": (
            _optional_frame_types(frames_mod, ("BotStoppedSpeakingFrame",))
            or _optional_frame_types(frames_mod, ("TTSStoppedFrame",))
            or _optional_frame_types(frames_mod, ("LLMFullResponseEndFrame",))
        ),
        "ToolCallStartFrameTypes": _optional_frame_types(
            frames_mod, ("FunctionCallsStartedFrame", "FunctionCallInProgressFrame")
        ),
        "ErrorFrameTypes": _optional_frame_types(frames_mod, ("ErrorFrame",)),
        "TTSSpeakFrame": getattr(frames_mod, "TTSSpeakFrame", None),
        "LLMMessagesAppendFrame": getattr(frames_mod, "LLMMessagesAppendFrame", None),
        "LLMRunFrame": getattr(frames_mod, "LLMRunFrame", None),
        "LLMContextFrameTypes": _optional_frame_types(
            frames_mod, ("LLMContextFrame", "OpenAILLMContextFrame", "LLMMessagesFrame")
        ),
        "LLMContext": LLMContext,
        "LLMContextAggregatorPair": LLMContextAggregatorPair,
        "LLMUserAggregatorParams": LLMUserAggregatorParams,
        "SileroVADAnalyzer": SileroVADAnalyzer,
        "VADParams": VADParams,
        "VADProcessor": vad_processor_cls,
        "UserTurnStrategies": user_turn_strategies_cls,
        "VADUserTurnStartStrategy": vad_user_start_cls,
        "TranscriptionUserTurnStartStrategy": transcription_user_start_cls,
        "SpeechTimeoutUserTurnStopStrategy": speech_timeout_stop_cls,
        "TurnAnalyzerUserTurnStopStrategy": smart_turn_stop_cls,
        "LocalSmartTurnAnalyzerV3": local_smart_turn_cls,
        "Pipeline": Pipeline,
        "PipelineParams": PipelineParams,
        "PipelineRunner": PipelineRunner,
        "PipelineTask": PipelineTask,
        "LocalAudioTransport": LocalAudioTransport,
        "LocalAudioTransportParams": LocalAudioTransportParams,
    }


def _build_silero_vad_analyzer(mods: dict[str, Any], settings: Settings) -> Any | None:
    """Create a local Silero VAD analyzer using `settings.vad_stop_secs`."""
    confidence = 0.7 if settings.vad_start_sensitivity.upper() == "LOW" else 0.5
    vad_params_cls = mods.get("VADParams")
    vad_params: Any | None = None
    if vad_params_cls is not None:
        try:
            vad_params = vad_params_cls(
                confidence=confidence,
                stop_secs=settings.vad_stop_secs,
            )
        except TypeError:
            vad_params = None

    vad_analyzer_cls = mods.get("SileroVADAnalyzer")
    if vad_analyzer_cls is None:
        return None
    try:
        return vad_analyzer_cls(
            sample_rate=settings.audio_input_sample_rate,
            params=vad_params,
        )
    except TypeError:
        try:
            return vad_analyzer_cls(sample_rate=settings.audio_input_sample_rate)
        except TypeError:
            return vad_analyzer_cls()


def _build_user_aggregator_params(
    mods: dict[str, Any],
    settings: Settings,
    *,
    vad_analyzer: Any | None = None,
    include_vad: bool = True,
) -> Any:
    """Configure optional Silero VAD plus silence-timeout or local Smart Turn endpointing."""
    resolved_vad = (
        (vad_analyzer if vad_analyzer is not None else _build_silero_vad_analyzer(mods, settings))
        if include_vad
        else None
    )

    strategies: Any | None = None
    strategies_cls = mods.get("UserTurnStrategies")
    start_vad_cls = mods.get("VADUserTurnStartStrategy")
    start_transcript_cls = mods.get("TranscriptionUserTurnStartStrategy")
    if (
        strategies_cls is not None
        and start_vad_cls is not None
        and start_transcript_cls is not None
    ):
        start_strategies = [start_vad_cls(), start_transcript_cls()]
        stop_strategies: list[Any] = []
        if settings.turn_detection_mode == "smart_turn":
            stop_cls = mods.get("TurnAnalyzerUserTurnStopStrategy")
            analyzer_cls = mods.get("LocalSmartTurnAnalyzerV3")
            if stop_cls is None or analyzer_cls is None:
                raise VoiceDependencyError(
                    "TURN_DETECTION_MODE=smart_turn requires Pipecat local Smart Turn "
                    "support (`uv sync --extra cascaded` or `pipecat-ai[local-smart-turn]`)."
                )
            try:
                stop_strategies = [stop_cls(turn_analyzer=analyzer_cls())]
            except Exception as exc:
                raise VoiceDependencyError(
                    "Could not initialize local Smart Turn analyzer. "
                    "Install its optional dependencies or use TURN_DETECTION_MODE=silence."
                ) from exc
        else:
            stop_cls = mods.get("SpeechTimeoutUserTurnStopStrategy")
            if stop_cls is not None:
                stop_strategies = [
                    stop_cls(
                        user_speech_timeout=max(0.2, settings.silence_timeout_ms / 1000.0)
                    )
                ]
        if stop_strategies:
            try:
                strategies = strategies_cls(
                    start=start_strategies,
                    stop=stop_strategies,
                )
            except TypeError:
                strategies = None

    params_cls = mods.get("LLMUserAggregatorParams")
    if params_cls is None:
        return None

    kwargs: dict[str, Any] = {}
    if resolved_vad is not None:
        kwargs["vad_analyzer"] = resolved_vad
    if strategies is not None:
        kwargs["user_turn_strategies"] = strategies
    try:
        return params_cls(**kwargs)
    except TypeError:
        fallback: dict[str, Any] = {}
        if resolved_vad is not None:
            fallback["vad_analyzer"] = resolved_vad
        if not fallback:
            return params_cls()
        try:
            return params_cls(**fallback)
        except TypeError:
            return params_cls()


def _build_whole_turn_text_buffer(
    mods: dict[str, Any],
    *,
    tracker: TranscriptAndAudioTracker | None = None,
) -> Any | None:
    """Buffer LLM text deltas until response end so TTS synthesizes one full turn.

    Eliminates per-sentence pitch/tone shifts on local Piper when the upstream LLM
    streams quickly enough that waiting for the full reply adds minimal latency.
    ``TTSSpeakFrame`` (used by hardware-timed word lists) bypasses the buffer.
    """
    frame_processor_cls = mods.get("FrameProcessor")
    text_cls = mods.get("TextFrame")
    llm_text_types = mods.get("LLMTextFrameTypes") or ()
    llm_start_types = mods.get("LLMResponseStartFrameTypes") or ()
    llm_end_types = mods.get("LLMResponseEndFrameTypes") or ()
    end_types = mods.get("EndFrameTypes") or ()
    cancel_types = mods.get("CancelFrameTypes") or ()
    tts_speak_cls = mods.get("TTSSpeakFrame")
    if (
        frame_processor_cls is None
        or text_cls is None
        or not llm_text_types
        or not llm_start_types
        or not llm_end_types
    ):
        return None

    class _WholeTurnTextBufferProcessor(frame_processor_cls):  # type: ignore[misc,valid-type]
        def __init__(self) -> None:
            super().__init__()
            self._buffering = False
            self._chunks: list[str] = []

        def _flush_text(self) -> str:
            if not self._chunks:
                return ""
            combined = "".join(self._chunks).strip()
            self._chunks.clear()
            return normalize_for_speech(combined)

        async def process_frame(self, frame: Any, direction: Any) -> None:
            await super().process_frame(frame, direction)

            if tts_speak_cls is not None and isinstance(frame, tts_speak_cls):
                await self.push_frame(frame, direction)
                return

            if cancel_types and isinstance(frame, cancel_types):
                self._buffering = False
                self._chunks.clear()
                await self.push_frame(frame, direction)
                return

            if end_types and isinstance(frame, end_types):
                combined = self._flush_text()
                self._buffering = False
                if combined:
                    await self.push_frame(text_cls(combined), direction)
                await self.push_frame(frame, direction)
                return

            if isinstance(frame, llm_start_types):
                self._buffering = True
                self._chunks.clear()
                await self.push_frame(frame, direction)
                return

            if isinstance(frame, llm_end_types):
                combined = self._flush_text()
                self._buffering = False
                if combined:
                    await self.push_frame(text_cls(combined), direction)
                await self.push_frame(frame, direction)
                return

            if self._buffering and isinstance(frame, llm_text_types):
                chunk_text = getattr(frame, "text", None)
                if isinstance(chunk_text, str):
                    self._chunks.append(chunk_text)
                    if tracker is not None:
                        await tracker.record_assistant_text(chunk_text, insert_spaces=False)
                    return

            await self.push_frame(frame, direction)

    return _WholeTurnTextBufferProcessor()


def _build_assessment_hold_gate(
    mods: dict[str, Any],
    *,
    is_held: Callable[[], bool],
) -> Any | None:
    """Pause automatic LLM triggers while capturing live transcripts during recall.

    While a phase is on screen the speaker must be able to talk for as long as they
    want: no turn detection, no barge-in, no model reply. The user aggregator still
    runs upstream (so the live transcript keeps updating), but every frame that could
    start/stop a turn or run the model is dropped until the speaker presses Done.
    """
    frame_processor_cls = mods.get("FrameProcessor")
    run_cls = mods.get("LLMRunFrame")
    ctx_types = tuple(mods.get("LLMContextFrameTypes") or ())
    if run_cls is not None:
        ctx_types = ctx_types + (run_cls,)
    if frame_processor_cls is None or not ctx_types:
        return None

    # Turn-detection frames: dropping these disables turn detection entirely during an
    # assessment — the speaker talks as long as they like, then presses Done.
    turn_types: tuple[type[Any], ...] = tuple(mods.get("UserStartedSpeakingFrameTypes") or ())
    turn_types += tuple(mods.get("UserStoppedSpeakingFrameTypes") or ())
    blocked_types = ctx_types + turn_types

    class _AssessmentHoldGate(frame_processor_cls):  # type: ignore[misc,valid-type]
        async def process_frame(self, frame: Any, direction: Any) -> None:
            await super().process_frame(frame, direction)
            if is_held() and isinstance(frame, blocked_types):
                # User turns remain saved via STT + aggregator context/callbacks; wait for Done button.
                return
            await self.push_frame(frame, direction)

    return _AssessmentHoldGate()


def _build_speech_text_sanitizer(
    mods: dict[str, Any],
    *,
    tracker: TranscriptAndAudioTracker | None = None,
) -> Any | None:
    """Sanitize streaming LLM text frames for spoken-only TTS output."""
    frame_processor_cls = mods.get("FrameProcessor")
    text_cls = mods.get("TextFrame")
    llm_text_types = mods.get("LLMTextFrameTypes") or ()
    tts_speak_cls = mods.get("TTSSpeakFrame")
    if frame_processor_cls is None or not llm_text_types:
        return None

    class _SpeechTextSanitizerProcessor(frame_processor_cls):  # type: ignore[misc,valid-type]
        async def process_frame(self, frame: Any, direction: Any) -> None:
            await super().process_frame(frame, direction)
            if tts_speak_cls is not None and isinstance(frame, tts_speak_cls):
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, llm_text_types):
                raw_text = getattr(frame, "text", None)
                if isinstance(raw_text, str) and raw_text:
                    cleaned = normalize_for_speech(raw_text, preserve_boundaries=True)
                    if not cleaned:
                        # Chunk was only emoji/markdown/whitespace: never speak it.
                        return
                    if cleaned != raw_text:
                        try:
                            frame.text = cleaned
                        except Exception:
                            if text_cls is not None:
                                frame = text_cls(cleaned)
                    if tracker is not None:
                        await tracker.record_assistant_text(cleaned, insert_spaces=False)
                    await self.push_frame(frame, direction)
                    return
            await self.push_frame(frame, direction)

    return _SpeechTextSanitizerProcessor()


def _build_filler_processor(
    mods: dict[str, Any],
    *,
    filler_bank: FillerAudioBank,
    tracker: TranscriptAndAudioTracker,
    is_suppressed: Callable[[], bool],
    min_interval_s: float = 1.5,
    min_reply_gap_s: float = 0.5,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Any] = asyncio.sleep,
) -> Any | None:
    """Create a processor that emits a pre-rendered filler clip on speech stop or tool start.

    After emitting a filler clip, holds back the first frame of the real reply audio
    until ``clip_duration + min_reply_gap_s`` has elapsed so the filler is never cut
    off and generation has an extra breathing window to finish cleanly.
    """
    frame_processor_cls = mods.get("FrameProcessor")
    output_audio_cls = mods.get("OutputAudioRawFrame")
    output_audio_types = mods.get("OutputAudioFrameTypes") or (
        (output_audio_cls,) if output_audio_cls is not None else ()
    )
    started_types = mods.get("UserStartedSpeakingFrameTypes") or ()
    stopped_types = mods.get("UserStoppedSpeakingFrameTypes") or ()
    tool_call_start_types = mods.get("ToolCallStartFrameTypes") or ()
    if frame_processor_cls is None or output_audio_cls is None or (
        not stopped_types and not tool_call_start_types
    ):
        return None

    class _FillerAudioProcessor(frame_processor_cls):  # type: ignore[misc,valid-type]
        def __init__(self) -> None:
            super().__init__()
            self._fired_for_turn = False
            self._last_fired_at = 0.0
            self._waiting_for_reply_audio = False
            self._reply_earliest_at = 0.0

        async def _maybe_emit_filler(
            self,
            direction: Any,
            *,
            allow_repeat_turn: bool = False,
        ) -> None:
            now = clock()
            if (
                (not allow_repeat_turn and self._fired_for_turn)
                or (now - self._last_fired_at) < min_interval_s
                or is_suppressed()
                or tracker.is_bot_speaking
            ):
                return
            clip = filler_bank.next_clip()
            if clip is None:
                return
            self._fired_for_turn = True
            self._last_fired_at = now
            bytes_per_sec = max(1, clip.sample_rate * 2 * clip.num_channels)
            clip_duration_s = len(clip.pcm_bytes) / bytes_per_sec
            self._reply_earliest_at = now + clip_duration_s + max(0.0, min_reply_gap_s)
            self._waiting_for_reply_audio = True
            filler_frame = output_audio_cls(
                audio=clip.pcm_bytes,
                sample_rate=clip.sample_rate,
                num_channels=clip.num_channels,
            )
            await self.push_frame(filler_frame, direction)

        async def process_frame(self, frame: Any, direction: Any) -> None:
            await super().process_frame(frame, direction)
            if started_types and isinstance(frame, started_types):
                self._fired_for_turn = False
                self._waiting_for_reply_audio = False
                self._reply_earliest_at = 0.0
                await self.push_frame(frame, direction)
                return

            if stopped_types and isinstance(frame, stopped_types):
                await self.push_frame(frame, direction)
                await self._maybe_emit_filler(direction)
                return

            if tool_call_start_types and isinstance(frame, tool_call_start_types):
                await self.push_frame(frame, direction)
                await self._maybe_emit_filler(direction, allow_repeat_turn=True)
                return

            if (
                self._waiting_for_reply_audio
                and output_audio_types
                and isinstance(frame, output_audio_types)
            ):
                remaining = self._reply_earliest_at - clock()
                self._waiting_for_reply_audio = False
                self._reply_earliest_at = 0.0
                if remaining > 0:
                    await sleep(remaining)
                await self.push_frame(frame, direction)
                return

            await self.push_frame(frame, direction)

    return _FillerAudioProcessor()


def _build_cascaded_aggregators(
    mods: dict[str, Any],
    *,
    llm: Any,
    system_prompt: str,
    tools: Sequence[Any],
    settings: Settings,
    vad_analyzer: Any | None = None,
) -> tuple[Any | None, Any | None, Any | None]:
    """Create shared LLMContext and user/assistant aggregators for cascade mode."""
    del llm
    context_cls = mods.get("LLMContext")
    pair_cls = mods.get("LLMContextAggregatorPair")
    if context_cls is None or pair_cls is None:
        return None, None, None

    messages = [{"role": "system", "content": system_prompt}]
    formatted_tools = _format_tools_for_pipecat(tools) if tools else None
    try:
        if formatted_tools is not None:
            context = context_cls(messages=messages, tools=formatted_tools)
        else:
            context = context_cls(messages=messages)
    except TypeError:
        try:
            context = context_cls(messages)
        except Exception as exc:
            logger.warning("Could not create LLMContext: %s", exc)
            return None, None, None

    user_params = _build_user_aggregator_params(
        mods,
        settings,
        vad_analyzer=vad_analyzer,
        include_vad=(vad_analyzer is not None),
    )
    pair: Any | None = None
    if user_params is not None:
        try:
            pair = pair_cls(context, user_params=user_params)
        except TypeError:
            pair = None
    if pair is None:
        try:
            pair = pair_cls(context)
        except Exception as exc:
            logger.warning("Could not create LLMContextAggregatorPair: %s", exc)
            return None, None, context

    if hasattr(pair, "user") and hasattr(pair, "assistant"):
        return pair.user(), pair.assistant(), context
    if isinstance(pair, tuple) and len(pair) == 2:
        return pair[0], pair[1], context
    return None, None, context


def _load_service_class(
    module_path: str,
    class_name: str,
    *,
    role: str,
    provider: str,
) -> type[Any]:
    try:
        module = __import__(module_path, fromlist=[class_name])
        service_cls = getattr(module, class_name, None)
        if service_cls is None:
            raise ImportError(f"{class_name} not found in {module_path}")
        return service_cls
    except ImportError as exc:
        raise VoiceDependencyError(
            f"Missing {role} provider '{provider}' dependencies: {exc}. "
            "Install optional cascaded voice extras with `uv sync --extra cascaded` "
            "or the matching pipecat-ai extra."
        ) from exc


def _build_pipecat_service(
    service_cls: type[Any],
    *,
    base_kwargs: dict[str, Any],
    settings_fields: dict[str, Any] | None = None,
    optional_settings_keys: Sequence[str] = (),
    legacy_kwargs: dict[str, Any] | None = None,
) -> Any:
    """Construct a Pipecat service preferring the 1.x Settings API with legacy fallback."""
    settings_cls = getattr(service_cls, "Settings", None)
    if settings_fields and settings_cls is not None:
        candidate_fields = dict(settings_fields)
        attempts: list[dict[str, Any]] = [candidate_fields]
        for drop_key in optional_settings_keys:
            if drop_key in candidate_fields:
                trimmed = dict(candidate_fields)
                trimmed.pop(drop_key, None)
                if trimmed:
                    attempts.append(trimmed)
        for fields in attempts:
            try:
                settings_obj = settings_cls(**fields)
            except Exception as exc:
                logger.debug(
                    "Settings construction failed for %s (keys=%s, err=%s); retrying.",
                    service_cls.__name__,
                    sorted(fields.keys()),
                    exc,
                )
                continue
            try:
                return service_cls(**base_kwargs, settings=settings_obj)
            except TypeError:
                logger.debug(
                    "%s did not accept settings=; trying legacy kwargs.",
                    service_cls.__name__,
                )
                break
    kwargs = dict(base_kwargs)
    if legacy_kwargs is not None:
        kwargs.update(legacy_kwargs)
    elif settings_fields:
        kwargs.update(settings_fields)
    return service_cls(**kwargs)


def _build_stt_service(settings: Settings) -> Any:
    provider = settings.stt_provider
    sample_rate = settings.audio_input_sample_rate
    resolved_key = settings.resolve_stt_api_key()
    if provider == "deepgram":
        service_cls = _load_service_class(
            "pipecat.services.deepgram.stt",
            "DeepgramSTTService",
            role="STT",
            provider=provider,
        )
        fields = {"model": settings.stt_model} if settings.stt_model else {}
        return _build_pipecat_service(
            service_cls,
            base_kwargs={"api_key": resolved_key, "sample_rate": sample_rate},
            settings_fields=fields,
            legacy_kwargs=fields,
        )
    if provider == "assemblyai":
        service_cls = _load_service_class(
            "pipecat.services.assemblyai.stt",
            "AssemblyAISTTService",
            role="STT",
            provider=provider,
        )
        fields = {"model": settings.stt_model} if settings.stt_model else {}
        return _build_pipecat_service(
            service_cls,
            base_kwargs={"api_key": resolved_key, "sample_rate": sample_rate},
            settings_fields=fields,
            legacy_kwargs=fields,
        )
    if provider == "faster_whisper":
        service_cls = _load_service_class(
            "pipecat.services.whisper.stt",
            "WhisperSTTService",
            role="STT",
            provider=provider,
        )
        fields = {"model": settings.stt_model} if settings.stt_model else {}
        return _build_pipecat_service(
            service_cls,
            base_kwargs={"sample_rate": sample_rate},
            settings_fields=fields,
            legacy_kwargs=fields,
        )
    if provider == "groq":
        service_cls = _load_service_class(
            "pipecat.services.groq.stt",
            "GroqSTTService",
            role="STT",
            provider=provider,
        )
        model = settings.stt_model or DEFAULT_GROQ_STT_MODEL
        fields = {"model": model, "language": "en"}
        return _build_pipecat_service(
            service_cls,
            base_kwargs={"api_key": resolved_key},
            settings_fields=fields,
            optional_settings_keys=("language",),
            legacy_kwargs={"model": model},
        )
    raise VoiceDependencyError(f"Unsupported STT_PROVIDER: {provider!r}")


def _build_llm_service(settings: Settings) -> Any:
    provider = settings.cascade_llm_provider
    api_key = settings.resolve_cascade_llm_api_key()
    model = settings.cascade_llm_model
    fields = {"model": model} if model else {}
    legacy = {"model": model} if model else {}
    if provider == "gemini":
        service_cls = _load_service_class(
            "pipecat.services.google.llm",
            "GoogleLLMService",
            role="LLM",
            provider=provider,
        )
        return _build_pipecat_service(
            service_cls,
            base_kwargs={"api_key": api_key},
            settings_fields=fields,
            legacy_kwargs=legacy,
        )
    if provider == "anthropic":
        service_cls = _load_service_class(
            "pipecat.services.anthropic.llm",
            "AnthropicLLMService",
            role="LLM",
            provider=provider,
        )
        return _build_pipecat_service(
            service_cls,
            base_kwargs={"api_key": api_key},
            settings_fields=fields,
            legacy_kwargs=legacy,
        )
    if provider == "openai_compat":
        service_cls = _load_service_class(
            "pipecat.services.openai.llm",
            "OpenAILLMService",
            role="LLM",
            provider=provider,
        )
        base_kwargs: dict[str, Any] = {"api_key": api_key or "local"}
        if settings.cascade_llm_base_url:
            base_kwargs["base_url"] = settings.cascade_llm_base_url
        return _build_pipecat_service(
            service_cls,
            base_kwargs=base_kwargs,
            settings_fields=fields,
            legacy_kwargs=legacy,
        )
    if provider == "groq":
        service_cls = _load_service_class(
            "pipecat.services.groq.llm",
            "GroqLLMService",
            role="LLM",
            provider=provider,
        )
        resolved_model = model or DEFAULT_GROQ_LLM_MODEL
        groq_fields: dict[str, Any] = {"model": resolved_model}
        if settings.cascade_llm_reasoning_effort:
            groq_fields["reasoning_effort"] = settings.cascade_llm_reasoning_effort
        return _build_pipecat_service(
            service_cls,
            base_kwargs={"api_key": api_key},
            settings_fields=groq_fields,
            optional_settings_keys=("reasoning_effort",),
            legacy_kwargs={"model": resolved_model},
        )
    raise VoiceDependencyError(f"Unsupported CASCADE_LLM_PROVIDER: {provider!r}")


def _build_tts_service(
    settings: Settings,
    *,
    piper_registry: PiperVoiceRegistry | None = None,
) -> Any:
    provider = settings.tts_provider
    sample_rate = settings.audio_output_sample_rate
    voice = settings.tts_voice
    resolved_key = settings.resolve_tts_api_key()
    fields = {"voice": voice} if voice else {}
    if provider == "cartesia":
        service_cls = _load_service_class(
            "pipecat.services.cartesia.tts",
            "CartesiaTTSService",
            role="TTS",
            provider=provider,
        )
        return _build_pipecat_service(
            service_cls,
            base_kwargs={"api_key": resolved_key, "sample_rate": sample_rate},
            settings_fields=fields,
            legacy_kwargs={"voice_id": voice} if voice else {},
        )
    if provider == "deepgram":
        service_cls = _load_service_class(
            "pipecat.services.deepgram.tts",
            "DeepgramTTSService",
            role="TTS",
            provider=provider,
        )
        return _build_pipecat_service(
            service_cls,
            base_kwargs={"api_key": resolved_key, "sample_rate": sample_rate},
            settings_fields=fields,
            legacy_kwargs={"voice": voice} if voice else {},
        )
    if provider == "elevenlabs":
        service_cls = _load_service_class(
            "pipecat.services.elevenlabs.tts",
            "ElevenLabsTTSService",
            role="TTS",
            provider=provider,
        )
        return _build_pipecat_service(
            service_cls,
            base_kwargs={"api_key": resolved_key, "sample_rate": sample_rate},
            settings_fields=fields,
            legacy_kwargs={"voice_id": voice} if voice else {},
        )
    if provider == "polly":
        service_cls = _load_service_class(
            "pipecat.services.aws.tts",
            "AWSPollyTTSService",
            role="TTS",
            provider=provider,
        )
        polly_kwargs: dict[str, Any] = {
            "aws_access_key_id": settings.aws_access_key_id,
            "aws_secret_access_key": settings.aws_secret_access_key,
            "region": settings.aws_region or "us-east-1",
            "sample_rate": sample_rate,
        }
        if voice:
            polly_kwargs["voice_id"] = voice
        return _build_pipecat_service(
            service_cls,
            base_kwargs=polly_kwargs,
            settings_fields=fields,
            legacy_kwargs={"voice_id": voice} if voice else {},
        )
    if provider == "piper":
        service_cls = _load_service_class(
            "pipecat.services.piper.tts",
            "PiperTTSService",
            role="TTS",
            provider=provider,
        )
        return build_piper_tts_service(
            service_cls,
            voice=voice or DEFAULT_PIPER_VOICE,
            sample_rate=sample_rate,
            model_dir=settings.piper_model_dir or None,
            registry=piper_registry or get_default_piper_registry(),
            length_scale=settings.piper_length_scale,
            sentence_silence=settings.piper_sentence_silence,
        )
    if provider == "kokoro":
        service_cls = _load_service_class(
            "pipecat.services.kokoro.tts",
            "KokoroTTSService",
            role="TTS",
            provider=provider,
        )
        return _build_pipecat_service(
            service_cls,
            base_kwargs={"sample_rate": sample_rate},
            settings_fields=fields,
            legacy_kwargs={"voice_id": voice} if voice else {},
        )
    raise VoiceDependencyError(f"Unsupported TTS_PROVIDER: {provider!r}")

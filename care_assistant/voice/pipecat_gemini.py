"""Pipecat + Gemini Live single-stream speech-to-speech voice adapter.

All Pipecat imports are intentionally deferred to `start()` so config checks,
unit tests, and hardware-free environments run without `--extra voice`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from care_assistant.core.config import Settings
from care_assistant.core.events import SessionState, TranscriptTurn
from care_assistant.voice.observer import (
    AudioLevelCallback,
    HalfDuplexAudioGate,
    NoticeCallback,
    StatusCallback,
    TranscriptAndAudioTracker,
    wait_for_tracker_speech_end,
)

logger = logging.getLogger(__name__)

TranscriptCallback = Callable[[TranscriptTurn], Awaitable[None]]


class VoiceDependencyError(RuntimeError):
    """Raised when optional Pipecat/PortAudio dependencies are not installed."""


class PipecatGeminiLiveAdapter:
    """Single-stream speech-to-speech pipeline using Pipecat and Gemini Live.

    Pipeline topology (strictly non-cascaded — no separate STT or TTS stages):
        transport.input()
          -> pause_gate
          -> [user_aggregator]   (LLMContextAggregatorPair, when available)
          -> GeminiLiveLLMService
          -> output_observer
          -> transport.output()
          -> [assistant_aggregator]
    """

    def __init__(
        self,
        settings: Settings,
        *,
        on_transcript: TranscriptCallback | None = None,
        on_notice: NoticeCallback | None = None,
        on_status: StatusCallback | None = None,
        on_audio_level: AudioLevelCallback | None = None,
        greet_on_start: bool = False,
        debug_frames: bool = False,
    ) -> None:
        self.settings = settings
        self.on_transcript = on_transcript
        self.on_notice = on_notice
        self.on_status = on_status
        self.on_audio_level = on_audio_level
        self.greet_on_start = greet_on_start
        self.debug_frames = debug_frames
        self._paused = False
        self._session_id: str | None = None
        self._task: Any | None = None
        self._runner_task: asyncio.Task[None] | None = None
        self._greet_task: asyncio.Task[None] | None = None
        self._diag_task: asyncio.Task[None] | None = None
        self._tracker: TranscriptAndAudioTracker | None = None
        self._llm: Any | None = None
        self._last_error_nudge_at = float("-inf")

    async def start(
        self,
        session_id: str,
        system_prompt: str,
        tools: Sequence[Any] = (),
    ) -> None:
        """Open local audio I/O and start the Gemini Live speech-to-speech session."""
        self.settings.validate_for_live_voice()
        pipecat_mods = _import_pipecat()

        self._session_id = session_id
        self._paused = False

        async def _guarded_status(state: SessionState, message: str) -> None:
            if self._paused or self.on_status is None:
                return
            await self.on_status(state, message)

        async def _guarded_audio_level(level: float) -> None:
            if self.on_audio_level is None:
                return
            await self.on_audio_level(0.0 if self._paused else level)

        self._tracker = TranscriptAndAudioTracker(
            session_id,
            on_transcript=self.on_transcript,
            on_notice=self.on_notice,
            on_status=_guarded_status if self.on_status is not None else None,
            on_audio_level=_guarded_audio_level if self.on_audio_level is not None else None,
            on_error=self._on_tracker_error,
            silence_timeout_ms=self.settings.silence_timeout_ms,
            debug_frames=self.debug_frames,
        )

        if self.on_status is not None:
            await self.on_status(SessionState.CONNECTING, "Connecting to Gemini Live...")

        half_duplex_gate = HalfDuplexAudioGate(
            allow_barge_in=self.settings.allow_barge_in,
            noise_gate_rms=float(self.settings.noise_gate_rms),
            echo_tail_ms=self.settings.echo_tail_ms,
        )

        pause_gate = _build_pause_gate(
            pipecat_mods["FrameProcessor"],
            pipecat_mods["InputAudioRawFrame"],
            pipecat_mods["TranscriptionFrameTypes"],
            is_paused=lambda: self._paused,
            tracker=self._tracker,
            audio_gate=half_duplex_gate,
            sample_rate=self.settings.audio_input_sample_rate,
        )

        output_observer = _build_output_observer(
            pipecat_mods,
            tracker=self._tracker,
            audio_gate=half_duplex_gate,
        )

        transport = pipecat_mods["LocalAudioTransport"](
            pipecat_mods["LocalAudioTransportParams"](
                audio_in_enabled=True,
                audio_out_enabled=True,
                audio_in_sample_rate=self.settings.audio_input_sample_rate,
                audio_out_sample_rate=self.settings.audio_output_sample_rate,
                input_device_index=self.settings.input_device_index,
                output_device_index=self.settings.output_device_index,
            )
        )

        llm = _build_gemini_live_service(
            pipecat_mods,
            api_key=self.settings.gemini_api_key,
            model=self.settings.gemini_live_model,
            voice=self.settings.gemini_live_voice,
            system_prompt=system_prompt,
            silence_timeout_ms=self.settings.silence_timeout_ms,
            vad_start_sensitivity=self.settings.vad_start_sensitivity,
            vad_end_sensitivity=self.settings.vad_end_sensitivity,
            tools=tools,
        )
        self._llm = llm
        self._audio_gate = half_duplex_gate

        _register_tool_handlers(llm, tools)
        self._register_transcript_handlers(
            llm,
            self._tracker,
            has_output_text_frames=bool(pipecat_mods["AssistantTextFrameTypes"]),
        )

        user_agg, assistant_agg, initial_context = _build_context_aggregators(
            pipecat_mods,
            llm=llm,
            system_prompt=system_prompt,
            tools=tools,
        )
        self._register_aggregator_handlers(user_agg, assistant_agg, self._tracker)

        stages: list[Any] = [transport.input(), pause_gate]
        if user_agg is not None:
            stages.append(user_agg)
        stages.extend([llm, output_observer, transport.output()])
        if assistant_agg is not None:
            stages.append(assistant_agg)

        pipeline = pipecat_mods["Pipeline"](stages)

        pipeline_params = _build_pipeline_params(
            pipecat_mods["PipelineParams"],
            allow_interruptions=self.settings.allow_barge_in,
            audio_in_sample_rate=self.settings.audio_input_sample_rate,
            audio_out_sample_rate=self.settings.audio_output_sample_rate,
        )

        task = pipecat_mods["PipelineTask"](pipeline, params=pipeline_params)
        try:
            runner = pipecat_mods["PipelineRunner"](handle_sigint=False)
        except TypeError:
            runner = pipecat_mods["PipelineRunner"]()

        self._task = task
        self._runner_task = asyncio.create_task(runner.run(task))

        # Kick off context initialization / optional greeting once WebSocket finishes connecting.
        if initial_context is not None or self.greet_on_start:
            self._greet_task = asyncio.create_task(
                self._initialize_context_and_optional_greeting(
                    task,
                    pipecat_mods,
                    has_context_aggregator=(user_agg is not None),
                    initial_context=initial_context,
                )
            )

        if self.debug_frames:
            self._diag_task = asyncio.create_task(self._log_delayed_llm_state(llm))

        logger.info(
            "Started Gemini Live session %s (model=%s, voice=%s, context_agg=%s, in=%dHz, out=%dHz, silence=%dms, barge_in=%s, greet=%s, debug_frames=%s)",
            session_id,
            self.settings.gemini_live_model or "default",
            self.settings.gemini_live_voice or "default",
            user_agg is not None,
            self.settings.audio_input_sample_rate,
            self.settings.audio_output_sample_rate,
            self.settings.silence_timeout_ms,
            self.settings.allow_barge_in,
            self.greet_on_start,
            self.debug_frames,
        )

    async def set_paused(self, paused: bool) -> None:
        """Gate incoming microphone audio frames without tearing down the session."""
        self._paused = paused
        if self._tracker is not None:
            if paused:
                await self._tracker.emit_audio_level(0.0, force=True)
            else:
                await self._tracker.set_state(SessionState.LISTENING, "Audio resumed — listening.")
        logger.info("Voice session %s paused=%s", self._session_id, paused)

    def set_assessment_hold(self, enabled: bool) -> None:
        """Best-effort assessment pause flag (cascaded mode uses a full pipeline gate)."""
        self._assessment_hold = bool(enabled)

    async def _on_tracker_error(self, message: str) -> None:
        """Nudge Gemini Live to say what went wrong instead of leaving dead air.

        A failed tool call or provider error aborts the turn with no audio at all;
        a short user nudge makes the model explain and keep the conversation going.
        """
        if self._paused or self._session_id is None:
            return
        task = self._task
        if task is None:
            return
        now = time.monotonic()
        if now - self._last_error_nudge_at < 20.0:
            return
        self._last_error_nudge_at = now
        try:
            from pipecat.frames import frames as frames_mod

            append_cls = getattr(frames_mod, "LLMMessagesAppendFrame", None)
            if append_cls is not None:
                await task.queue_frames(
                    [
                        append_cls(
                            messages=[
                                {
                                    "role": "user",
                                    "content": (
                                        "Something went wrong on your side just now. "
                                        "Briefly tell me what happened in one sentence, "
                                        "then keep the conversation going."
                                    ),
                                }
                            ],
                            run_llm=True,
                        )
                    ]
                )
        except Exception:
            logger.debug("Gemini Live error nudge skipped", exc_info=True)

    async def release_assessment_turn(
        self,
        prompt_text: str = "I am finished with my answer. Please continue.",
    ) -> None:
        """Release any assessment hold and nudge Gemini Live if active."""
        self._assessment_hold = False
        task = self._task
        if task is None:
            return
        try:
            from pipecat.frames import frames as frames_mod

            llm_ctx_frame = getattr(frames_mod, "LLMMessagesAppendFrame", None)
            if llm_ctx_frame is not None:
                await task.queue_frames(
                    [llm_ctx_frame(messages=[{"role": "user", "content": prompt_text}], run_llm=True)]
                )
        except Exception:
            logger.debug("Gemini Live manual assessment continue nudge skipped", exc_info=True)

    async def speak_timed_sequence(
        self,
        words: Sequence[str],
        gap_s: float = 1.0,
    ) -> None:
        """Exact-timed TTS word delivery requires `VOICE_PIPELINE_MODE=segmented`."""
        raise NotImplementedError(
            "speak_timed_sequence requires VOICE_PIPELINE_MODE=segmented "
            "(unified mode is a single-stream speech-to-speech service)."
        )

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
        """Cancel background tasks and Pipecat pipeline, flush transcripts, report audio stats."""
        task = self._task
        runner_task = self._runner_task
        greet_task = self._greet_task
        diag_task = self._diag_task
        tracker = self._tracker
        self._task = None
        self._runner_task = None
        self._greet_task = None
        self._diag_task = None
        self._tracker = None
        self._llm = None
        self._paused = False

        for bg_task in (greet_task, diag_task):
            if bg_task is not None and not bg_task.done():
                bg_task.cancel()
                try:
                    await bg_task
                except asyncio.CancelledError:
                    pass

        if task is not None and hasattr(task, "cancel"):
            try:
                await task.cancel()
            except Exception:
                logger.exception("Error while cancelling Pipecat task")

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
            replayed = getattr(self, "_audio_gate", None)
            await tracker.flush_user_turn()
            await tracker.flush_assistant_turn(return_to_listening=False)
            await tracker.report_summary(
                replayed_chunks=replayed.buffered_replayed_chunks if replayed is not None else 0
            )

        self._audio_gate = None
        self._session_id = None

    async def _initialize_context_and_optional_greeting(
        self,
        task: Any,
        mods: dict[str, Any],
        *,
        has_context_aggregator: bool,
        initial_context: Any | None,
    ) -> None:
        """Initialize Gemini Live context frame and optionally ask for a brief spoken greeting."""
        try:
            # Give the Gemini Live WebSocket a moment to finish setupComplete.
            await asyncio.sleep(1.5)

            frames_to_queue: list[Any] = []
            ctx_frame_cls = mods.get("LLMContextFrame")
            append_cls = mods.get("LLMMessagesAppendFrame")
            msg_frame_cls = mods.get("LLMMessagesFrame")
            run_frame_cls = mods.get("LLMRunFrame")

            if initial_context is not None and ctx_frame_cls is not None and not self.greet_on_start:
                frames_to_queue.append(ctx_frame_cls(initial_context))

            if self.greet_on_start:
                if self._tracker is not None:
                    await self._tracker.set_state(
                        SessionState.PROCESSING,
                        "Sending greeting test prompt to Gemini Live...",
                    )
                greeting_msg = {
                    "role": "user",
                    "content": "Please say a brief, warm one-sentence hello so I can confirm audio works.",
                }
                if has_context_aggregator and append_cls is not None:
                    frames_to_queue.append(append_cls([greeting_msg], run_llm=True))
                elif initial_context is not None and ctx_frame_cls is not None:
                    if hasattr(initial_context, "add_message"):
                        initial_context.add_message(greeting_msg)
                    elif hasattr(initial_context, "messages"):
                        initial_context.messages.append(greeting_msg)
                    frames_to_queue.append(ctx_frame_cls(initial_context))
                    if run_frame_cls is not None:
                        frames_to_queue.append(run_frame_cls())
                elif msg_frame_cls is not None:
                    frames_to_queue.append(msg_frame_cls([greeting_msg]))

            if not frames_to_queue:
                return

            await task.queue_frames(frames_to_queue)
            if self.on_notice is not None:
                names = ", ".join(type(f).__name__ for f in frames_to_queue)
                await self.on_notice(
                    f"Queued session init ({names}, context_agg={has_context_aggregator})."
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Context/greeting initialization failed")
            if self.on_notice is not None:
                await self.on_notice(f"Greeting/context init failed: {exc}")

    async def _log_delayed_llm_state(self, llm: Any) -> None:
        """One-time diagnostic dump of GeminiLiveLLMService internal readiness flags."""
        try:
            await asyncio.sleep(5.0)
            if self._tracker is None or self._tracker.output_audio_chunks > 0:
                return
            state_parts: list[str] = []
            for attr in (
                "_session",
                "_websocket",
                "_connection",
                "_ready",
                "_ready_for_realtime_input",
                "_context_set",
                "_run_llm_when_session_ready",
                "_model_name",
                "_voice_id",
                "_settings",
            ):
                if hasattr(llm, attr):
                    val = getattr(llm, attr)
                    if attr in {"_session", "_websocket", "_connection"}:
                        state_parts.append(f"{attr}={'set' if val is not None else 'None'}")
                    elif attr == "_settings":
                        state_parts.append(f"_settings={type(val).__name__}")
                    else:
                        state_parts.append(f"{attr}={val!r}")
            if self.on_notice is not None and state_parts:
                await self.on_notice(f"[llm-state] {', '.join(state_parts)}")
        except asyncio.CancelledError:
            raise

    def _register_transcript_handlers(
        self,
        llm: Any,
        tracker: TranscriptAndAudioTracker,
        *,
        has_output_text_frames: bool = True,
    ) -> None:
        """Backup event hooks for Pipecat releases that emit service-level transcript events."""
        if not hasattr(llm, "event_handler"):
            return

        try:
            @llm.event_handler("on_input_transcription")
            async def _on_input(_service: Any, transcription: Any) -> None:
                text = _extract_transcript_text(transcription)
                if text:
                    await tracker.record_user_transcript(text)
        except Exception:
            logger.debug("on_input_transcription event not exposed")

        # Only subscribe to on_output_transcription when downstream text frames are unavailable;
        # subscribing to both doubles every chunk in GeminiLiveLLMService.
        if not has_output_text_frames:
            try:
                @llm.event_handler("on_output_transcription")
                async def _on_output(_service: Any, transcription: Any) -> None:
                    text = _extract_transcript_text(transcription)
                    if text:
                        await tracker.record_assistant_text(text)
            except Exception:
                logger.debug("on_output_transcription event not exposed")

    def _register_aggregator_handlers(
        self,
        user_agg: Any | None,
        assistant_agg: Any | None,
        tracker: TranscriptAndAudioTracker,
    ) -> None:
        """Hook universal LLMContextAggregatorPair turn events for reliable transcripts."""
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


def _extract_transcript_text(payload: Any) -> str:
    if isinstance(payload, str):
        return payload.strip()
    for attr in ("text", "transcript", "content"):
        value = getattr(payload, attr, None)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _optional_frame_types(mod: Any, names: tuple[str, ...]) -> tuple[type[Any], ...]:
    found: list[type[Any]] = []
    for name in names:
        cls = getattr(mod, name, None)
        if isinstance(cls, type):
            found.append(cls)
    return tuple(found)


def _import_pipecat() -> dict[str, Any]:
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

    gemini_llm: Any | None = None
    gemini_modalities: Any | None = None
    gemini_vad_params: Any | None = None

    for module_path in (
        "pipecat.services.google.gemini_live.llm",
        "pipecat.services.google.gemini_live",
        "pipecat.services.gemini_multimodal_live.gemini",
    ):
        try:
            mod = __import__(module_path, fromlist=["*"])
            gemini_llm = getattr(mod, "GeminiLiveLLMService", None) or getattr(
                mod, "GeminiMultimodalLiveLLMService", None
            )
            gemini_modalities = getattr(mod, "GeminiModalities", None)
            gemini_vad_params = getattr(mod, "GeminiVADParams", None)
            if gemini_llm is not None:
                break
        except ImportError:
            continue

    if gemini_llm is None:
        raise VoiceDependencyError(
            "Could not import GeminiLiveLLMService from installed pipecat-ai. "
            "Run `uv sync --extra voice` with a Gemini Live-compatible version."
        )

    # Optional universal context aggregator (needed for Gemini Live LLMMessagesAppendFrame / context init).
    llm_context_cls: Any | None = None
    aggregator_pair_cls: Any | None = None
    try:
        from pipecat.processors.aggregators.llm_context import LLMContext
        from pipecat.processors.aggregators.llm_response_universal import (
            LLMContextAggregatorPair,
        )

        llm_context_cls = LLMContext
        aggregator_pair_cls = LLMContextAggregatorPair
    except ImportError:
        logger.debug("Universal LLMContextAggregatorPair not available in this Pipecat version")

    return {
        "FrameProcessor": FrameProcessor,
        "InputAudioRawFrame": frames_mod.InputAudioRawFrame,
        "OutputAudioFrameTypes": _optional_frame_types(
            frames_mod, ("OutputAudioRawFrame", "TTSAudioRawFrame")
        ),
        "TranscriptionFrameTypes": _optional_frame_types(
            frames_mod, ("TranscriptionFrame",)
        ),
        # Pick ONE canonical text frame class because GeminiLiveLLMService pushes both
        # LLMTextFrame and TTSTextFrame for each output transcription chunk.
        "AssistantTextFrameTypes": _optional_frame_types(
            frames_mod, ("TTSTextFrame", "LLMTextFrame", "TextFrame")
        )[:1],
        "BotSpeakingFrameTypes": _optional_frame_types(
            frames_mod, ("BotStartedSpeakingFrame",)
        ),
        "LLMResponseStartFrameTypes": _optional_frame_types(
            frames_mod, ("LLMFullResponseStartFrame",)
        ),
        "LLMResponseEndFrameTypes": _optional_frame_types(
            frames_mod, ("LLMFullResponseEndFrame",)
        ),
        "ResponseStartFrameTypes": _optional_frame_types(
            frames_mod, ("LLMFullResponseStartFrame", "BotStartedSpeakingFrame")
        ),
        "TurnEndFrameTypes": (
            _optional_frame_types(frames_mod, ("BotStoppedSpeakingFrame",))
            or _optional_frame_types(frames_mod, ("LLMFullResponseEndFrame",))
        ),
        "ErrorFrameTypes": _optional_frame_types(frames_mod, ("ErrorFrame",)),
        "LLMContextFrame": getattr(frames_mod, "LLMContextFrame", None),
        "LLMMessagesAppendFrame": getattr(frames_mod, "LLMMessagesAppendFrame", None),
        "LLMMessagesFrame": getattr(frames_mod, "LLMMessagesFrame", None),
        "LLMRunFrame": getattr(frames_mod, "LLMRunFrame", None),
        "LLMContext": llm_context_cls,
        "LLMContextAggregatorPair": aggregator_pair_cls,
        "Pipeline": Pipeline,
        "PipelineParams": PipelineParams,
        "PipelineRunner": PipelineRunner,
        "PipelineTask": PipelineTask,
        "LocalAudioTransport": LocalAudioTransport,
        "LocalAudioTransportParams": LocalAudioTransportParams,
        "GeminiLiveLLMService": gemini_llm,
        "GeminiModalities": gemini_modalities,
        "GeminiVADParams": gemini_vad_params,
    }


def _build_context_aggregators(
    mods: dict[str, Any],
    *,
    llm: Any,
    system_prompt: str,
    tools: Sequence[Any],
) -> tuple[Any | None, Any | None, Any | None]:
    """Create universal LLMContext + user/assistant aggregators for Gemini Live."""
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

    try:
        pair = pair_cls(context)
        if hasattr(pair, "user") and hasattr(pair, "assistant"):
            return pair.user(), pair.assistant(), context
        if isinstance(pair, tuple) and len(pair) == 2:
            return pair[0], pair[1], context
    except Exception as exc:
        logger.warning("Could not create LLMContextAggregatorPair: %s", exc)
    return None, None, context


def _build_pipeline_params(
    params_cls: type[Any],
    *,
    allow_interruptions: bool,
    audio_in_sample_rate: int,
    audio_out_sample_rate: int,
) -> Any:
    kwargs: dict[str, Any] = {
        "allow_interruptions": allow_interruptions,
        "enable_metrics": False,
        "audio_in_sample_rate": audio_in_sample_rate,
        "audio_out_sample_rate": audio_out_sample_rate,
    }
    try:
        return params_cls(**kwargs)
    except TypeError:
        kwargs.pop("audio_in_sample_rate", None)
        kwargs.pop("audio_out_sample_rate", None)
        return params_cls(**kwargs)


def _build_vad_params(
    vad_params_cls: Any,
    *,
    silence_timeout_ms: int,
    start_sensitivity: str,
    end_sensitivity: str,
) -> Any | None:
    if vad_params_cls is None:
        return None
    kwargs: dict[str, Any] = {"silence_duration_ms": silence_timeout_ms}

    start_enum = getattr(vad_params_cls, "StartSensitivity", None)
    if start_enum is not None:
        attr_name = f"START_SENSITIVITY_{start_sensitivity.upper()}"
        if hasattr(start_enum, attr_name):
            kwargs["start_sensitivity"] = getattr(start_enum, attr_name)

    end_enum = getattr(vad_params_cls, "EndSensitivity", None)
    if end_enum is not None:
        attr_name = f"END_SENSITIVITY_{end_sensitivity.upper()}"
        if hasattr(end_enum, attr_name):
            kwargs["end_sensitivity"] = getattr(end_enum, attr_name)

    try:
        return vad_params_cls(**kwargs)
    except TypeError:
        return vad_params_cls(silence_duration_ms=silence_timeout_ms)


def _build_gemini_live_service(
    mods: dict[str, Any],
    *,
    api_key: str,
    model: str,
    voice: str,
    system_prompt: str,
    silence_timeout_ms: int,
    vad_start_sensitivity: str,
    vad_end_sensitivity: str,
    tools: Sequence[Any],
) -> Any:
    service_cls = mods["GeminiLiveLLMService"]
    modalities_cls = mods["GeminiModalities"]
    vad_params_cls = mods["GeminiVADParams"]

    vad_obj = _build_vad_params(
        vad_params_cls,
        silence_timeout_ms=silence_timeout_ms,
        start_sensitivity=vad_start_sensitivity,
        end_sensitivity=vad_end_sensitivity,
    )
    formatted_tools = _format_tools_for_pipecat(tools) if tools else None
    input_params_cls = getattr(service_cls, "InputParams", None)
    params_obj: Any | None = None
    if input_params_cls is not None:
        params_kwargs: dict[str, Any] = {}
        if modalities_cls is not None and hasattr(modalities_cls, "AUDIO"):
            params_kwargs["modalities"] = modalities_cls.AUDIO
        if vad_obj is not None:
            params_kwargs["vad"] = vad_obj
        if params_kwargs:
            try:
                params_obj = input_params_cls(**params_kwargs)
            except TypeError:
                params_obj = None

    kwargs: dict[str, Any] = {
        "api_key": api_key,
        "system_instruction": system_prompt,
    }
    if model:
        kwargs["model"] = model
    if voice:
        kwargs["voice_id"] = voice
    if formatted_tools is not None:
        kwargs["tools"] = formatted_tools
    if params_obj is not None:
        kwargs["params"] = params_obj

    try:
        service = service_cls(**kwargs)
        logger.info("Initialized %s using standard kwargs", service_cls.__name__)
        return service
    except TypeError:
        # Handle slight constructor variations across Pipecat releases (e.g. `Settings` API).
        settings_cls = getattr(service_cls, "Settings", None)
        if settings_cls is not None:
            settings_kwargs: dict[str, Any] = {"system_instruction": system_prompt}
            if model:
                settings_kwargs["model"] = model
            if voice:
                settings_kwargs["voice"] = voice
            if modalities_cls is not None and hasattr(modalities_cls, "AUDIO"):
                settings_kwargs["modalities"] = modalities_cls.AUDIO
            if vad_obj is not None:
                settings_kwargs["vad"] = vad_obj

            for attempt in range(3):
                try:
                    settings_obj = settings_cls(**settings_kwargs)
                    fallback_kwargs: dict[str, Any] = {
                        "api_key": api_key,
                        "settings": settings_obj,
                    }
                    if formatted_tools is not None:
                        fallback_kwargs["tools"] = formatted_tools
                    if model and "model" not in settings_kwargs:
                        fallback_kwargs["model"] = model
                    service = service_cls(**fallback_kwargs)
                    logger.info(
                        "Initialized %s using Settings API (keys=%s)",
                        service_cls.__name__,
                        sorted(settings_kwargs.keys()),
                    )
                    return service
                except TypeError:
                    if attempt == 0 and "vad" in settings_kwargs:
                        settings_kwargs.pop("vad")
                    elif attempt == 1 and "modalities" in settings_kwargs:
                        settings_kwargs.pop("modalities")
                    else:
                        raise

        if "voice_id" in kwargs:
            kwargs["voice"] = kwargs.pop("voice_id")
        return service_cls(**kwargs)


def _is_tool_spec(item: Any) -> bool:
    return (
        hasattr(item, "name")
        and hasattr(item, "handler")
        and hasattr(item, "to_function_declaration")
    )


def _format_tools_for_pipecat(tools: Sequence[Any]) -> Any:
    """Convert LiveToolSpec items into Pipecat ToolsSchema or dict declarations."""
    specs = [item for item in tools if _is_tool_spec(item)]
    if not specs:
        return list(tools)

    try:
        from pipecat.adapters.schemas.function_schema import FunctionSchema
        from pipecat.adapters.schemas.tools_schema import ToolsSchema

        standard_tools = [
            FunctionSchema(
                name=spec.name,
                description=spec.description,
                properties=spec.properties,
                required=list(spec.required),
            )
            for spec in specs
        ]
        return ToolsSchema(standard_tools=standard_tools)
    except ImportError:
        return [
            {
                "function_declarations": [spec.to_function_declaration() for spec in specs],
            }
        ]


_TOOL_FAILURE_NOTE = (
    "This tool call did not succeed. Briefly tell the user in one short sentence what "
    "went wrong, then keep the conversation going instead of waiting in silence."
)


def _with_tool_failure_guidance(result: Any) -> Any:
    """Tell the model to explain a failed tool call instead of going silent.

    A tool result that is only ``{"error": ...}`` is easy for the model to ignore,
    which leaves the speaker in dead air. Appending a short instruction makes the
    model say what happened and continue.
    """
    if not isinstance(result, dict):
        return result
    if not result.get("error"):
        return result
    if result.get("note"):
        return result
    enriched = dict(result)
    enriched["note"] = _TOOL_FAILURE_NOTE
    return enriched


def _register_tool_handlers(llm: Any, tools: Sequence[Any]) -> None:
    """Register async Python callbacks for every LiveToolSpec on the Pipecat LLM service."""
    if not hasattr(llm, "register_function"):
        return

    for item in tools:
        if not _is_tool_spec(item):
            continue

        def _make_callback(spec: Any) -> Callable[[Any], Awaitable[None]]:
            async def _callback(params: Any) -> None:
                args = getattr(params, "arguments", None) or {}
                result_callback = getattr(params, "result_callback", None)
                try:
                    result = await spec.handler(dict(args))
                except Exception as exc:
                    logger.exception("Live tool %s failed", spec.name)
                    result = {"error": str(exc)}
                result = _with_tool_failure_guidance(result)
                if result_callback is not None:
                    await result_callback(result)

            return _callback

        llm.register_function(item.name, _make_callback(item))


def _build_pause_gate(
    frame_processor_cls: type[Any],
    input_audio_frame_cls: type[Any],
    transcript_frame_types: tuple[type[Any], ...],
    *,
    is_paused: Callable[[], bool],
    tracker: TranscriptAndAudioTracker,
    audio_gate: HalfDuplexAudioGate,
    sample_rate: int,
) -> Any:
    """Drop mic frames while paused, apply half-duplex buffering, and capture upstream transcripts."""

    class _AudioPauseGate(frame_processor_cls):  # type: ignore[misc,valid-type]
        async def process_frame(self, frame: Any, direction: Any) -> None:
            await super().process_frame(frame, direction)
            # GeminiLiveLLMService pushes user TranscriptionFrame UPSTREAM, so inspect here too.
            if transcript_frame_types and isinstance(frame, transcript_frame_types):
                text = getattr(frame, "text", "") or ""
                await tracker.record_user_transcript(str(text))
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, input_audio_frame_cls):
                if is_paused():
                    audio_gate.clear()
                    return
                audio_bytes = getattr(frame, "audio", b"") or b""
                frame_rate = int(getattr(frame, "sample_rate", sample_rate) or sample_rate)
                await tracker.record_input_audio(audio_bytes, sample_rate=frame_rate, paused=False)
                frames_to_send, _muted = audio_gate.process_chunk(
                    frame,
                    audio_bytes,
                    bot_speaking=tracker.is_bot_speaking,
                )
                for out_frame in frames_to_send:
                    await self.push_frame(out_frame, direction)
                return
            await self.push_frame(frame, direction)

    return _AudioPauseGate()


def _build_output_observer(
    mods: dict[str, Any],
    *,
    tracker: TranscriptAndAudioTracker,
    audio_gate: HalfDuplexAudioGate,
    is_timed_sequence_active: Callable[[], bool] | None = None,
    record_text_frames: bool = True,
) -> Any:
    """Observe transcripts, status boundaries, output audio chunks, and error frames."""
    frame_processor_cls = mods["FrameProcessor"]
    audio_types = mods["OutputAudioFrameTypes"]
    transcript_types = mods["TranscriptionFrameTypes"]
    text_types = mods["AssistantTextFrameTypes"]
    bot_speaking_types = mods.get("BotSpeakingFrameTypes") or ()
    llm_start_types = mods.get("LLMResponseStartFrameTypes") or ()
    response_start_types = llm_start_types or (mods.get("ResponseStartFrameTypes") or ())
    turn_end_types = mods.get("TurnEndFrameTypes") or ()
    llm_end_types = tuple(
        cls
        for cls in (mods.get("LLMResponseEndFrameTypes") or ())
        if cls not in turn_end_types
    )
    error_types = mods["ErrorFrameTypes"]

    class _TranscriptAndAudioObserver(frame_processor_cls):  # type: ignore[misc,valid-type]
        async def process_frame(self, frame: Any, direction: Any) -> None:
            await super().process_frame(frame, direction)
            await tracker.record_observed_frame(type(frame).__name__)

            if audio_types and isinstance(frame, audio_types):
                audio_bytes = getattr(frame, "audio", b"") or b""
                sample_rate = int(getattr(frame, "sample_rate", 24000) or 24000)
                num_channels = int(getattr(frame, "num_channels", 1) or 1)
                await tracker.record_output_audio(
                    audio_bytes,
                    sample_rate=sample_rate,
                    num_channels=num_channels,
                )
            elif transcript_types and isinstance(frame, transcript_types):
                text = getattr(frame, "text", "") or ""
                await tracker.record_user_transcript(str(text))
            elif text_types and isinstance(frame, text_types):
                if is_timed_sequence_active is not None and is_timed_sequence_active():
                    pass
                elif record_text_frames:
                    text = getattr(frame, "text", "") or ""
                    await tracker.record_assistant_text(str(text))
            elif bot_speaking_types and isinstance(frame, bot_speaking_types):
                await tracker.record_response_started(is_speaking=True)
            elif response_start_types and isinstance(frame, response_start_types):
                await tracker.record_response_started(is_speaking=False)
            elif turn_end_types and isinstance(frame, turn_end_types):
                audio_gate.notify_bot_stopped_speaking()
                await tracker.flush_assistant_turn(return_to_listening=True)
            elif llm_end_types and isinstance(frame, llm_end_types):
                await tracker.flush_assistant_turn(
                    return_to_listening=(tracker.output_audio_chunks_in_turn == 0)
                )
            elif error_types and isinstance(frame, error_types):
                err = getattr(frame, "error", None) or getattr(frame, "message", None) or str(frame)
                await tracker.report_error(str(err))

            await self.push_frame(frame, direction)

    return _TranscriptAndAudioObserver()

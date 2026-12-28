"""Optional cascaded STT -> LLM -> TTS Pipecat adapter (Phase 4E).

Selected only when `VOICE_PIPELINE_MODE=cascaded`; Gemini Live remains the
default single-stream speech-to-speech mode. All provider and Pipecat imports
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
from collections.abc import Callable, Sequence
from typing import Any

from care_assistant.core.config import Settings
from care_assistant.core.events import SessionState
from care_assistant.voice.observer import (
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
from care_assistant.voice.timed_sequence import run_timed_word_sequence

logger = logging.getLogger(__name__)


class PipecatCascadedAdapter:
    """Streaming cascaded voice pipeline conforming to `VoiceSessionAdapter`."""

    def __init__(
        self,
        settings: Settings,
        *,
        on_transcript: TranscriptCallback | None = None,
        on_notice: NoticeCallback | None = None,
        on_status: StatusCallback | None = None,
        debug_frames: bool = False,
    ) -> None:
        self.settings = settings
        self.on_transcript = on_transcript
        self.on_notice = on_notice
        self.on_status = on_status
        self.debug_frames = debug_frames
        self._paused = False
        self._timed_sequence_active = False
        self._stopping = False
        self._session_id: str | None = None
        self._task: Any | None = None
        self._runner_task: asyncio.Task[None] | None = None
        self._tracker: TranscriptAndAudioTracker | None = None
        self._audio_gate: HalfDuplexAudioGate | None = None
        self._stt: Any | None = None
        self._llm: Any | None = None
        self._tts: Any | None = None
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
        self._stopping = False
        self._sequence_baseline = None

        async def _guarded_status(state: SessionState, message: str) -> None:
            if self._paused or self._timed_sequence_active or self.on_status is None:
                return
            await self.on_status(state, message)

        self._tracker = TranscriptAndAudioTracker(
            session_id,
            on_transcript=self.on_transcript,
            on_notice=self.on_notice,
            on_status=_guarded_status if self.on_status is not None else None,
            silence_timeout_ms=self.settings.silence_timeout_ms,
            debug_frames=self.debug_frames,
        )

        if self.on_status is not None:
            await self.on_status(
                SessionState.CONNECTING,
                f"Connecting cascaded pipeline ({self.settings.stt_provider} -> "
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
                self._paused or self._timed_sequence_active or self._stopping
            ),
            tracker=self._tracker,
            audio_gate=half_duplex_gate,
            sample_rate=self.settings.audio_input_sample_rate,
        )
        output_observer = _build_output_observer(
            mods,
            tracker=self._tracker,
            audio_gate=half_duplex_gate,
            is_timed_sequence_active=lambda: self._timed_sequence_active,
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

        stt = _build_stt_service(self.settings)
        llm = _build_llm_service(self.settings)
        tts = _build_tts_service(self.settings)
        self._stt = stt
        self._llm = llm
        self._tts = tts
        _register_tool_handlers(llm, tools)

        user_agg, assistant_agg, _context = _build_cascaded_aggregators(
            mods,
            llm=llm,
            system_prompt=system_prompt,
            tools=tools,
            settings=self.settings,
        )
        _register_aggregator_transcript_handlers(user_agg, assistant_agg, self._tracker)

        transport_input = transport.input()
        transport_output = transport.output()
        stages: list[Any] = [transport_input, pause_gate, stt]
        if user_agg is not None:
            stages.append(user_agg)
        stages.extend([llm, tts, output_observer, transport_output])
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
            "Started cascaded voice session %s (stt=%s, llm=%s, tts=%s, "
            "turn_detection=%s, in=%dHz, out=%dHz, silence=%dms, barge_in=%s, debug_frames=%s)",
            session_id,
            self.settings.stt_provider,
            self.settings.cascade_llm_provider,
            self.settings.tts_provider,
            self.settings.turn_detection_mode,
            self.settings.audio_input_sample_rate,
            self.settings.audio_output_sample_rate,
            self.settings.silence_timeout_ms,
            self.settings.allow_barge_in,
            self.debug_frames,
        )

    async def set_paused(self, paused: bool) -> None:
        """Gate incoming microphone audio frames without tearing down the session."""
        self._paused = paused
        if self._tracker is not None and not paused:
            await self._tracker.set_state(
                SessionState.LISTENING, "Audio resumed — listening."
            )
        logger.info("Cascaded voice session %s paused=%s", self._session_id, paused)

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
        self._mods = None
        self._paused = False
        self._timed_sequence_active = False
        self._sequence_baseline = None

        if task is not None and hasattr(task, "cancel"):
            try:
                await task.cancel()
            except Exception:
                logger.exception("Error while cancelling cascaded Pipecat task")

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
            await tracker.flush_assistant_turn(return_to_listening=False)
            await tracker.report_summary(
                replayed_chunks=audio_gate.buffered_replayed_chunks
                if audio_gate is not None
                else 0
            )

        self._session_id = None
        self._stopping = False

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
            logger.warning("speak_timed_sequence called without an active cascaded voice session")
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
                    await tracker.record_user_transcript(text)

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

    return {
        "FrameProcessor": FrameProcessor,
        "InputAudioRawFrame": frames_mod.InputAudioRawFrame,
        "OutputAudioFrameTypes": _optional_frame_types(
            frames_mod, ("OutputAudioRawFrame", "TTSAudioRawFrame")
        ),
        "TranscriptionFrameTypes": _optional_frame_types(
            frames_mod, ("TranscriptionFrame",)
        ),
        "AssistantTextFrameTypes": _optional_frame_types(
            frames_mod, ("TTSTextFrame", "LLMTextFrame", "TextFrame")
        )[:1],
        "ResponseStartFrameTypes": _optional_frame_types(
            frames_mod, ("LLMFullResponseStartFrame", "BotStartedSpeakingFrame")
        ),
        "TurnEndFrameTypes": _optional_frame_types(
            frames_mod, ("LLMFullResponseEndFrame", "BotStoppedSpeakingFrame")
        ),
        "ErrorFrameTypes": _optional_frame_types(frames_mod, ("ErrorFrame",)),
        "TTSSpeakFrame": getattr(frames_mod, "TTSSpeakFrame", None),
        "LLMContext": LLMContext,
        "LLMContextAggregatorPair": LLMContextAggregatorPair,
        "LLMUserAggregatorParams": LLMUserAggregatorParams,
        "SileroVADAnalyzer": SileroVADAnalyzer,
        "VADParams": VADParams,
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


def _build_user_aggregator_params(mods: dict[str, Any], settings: Settings) -> Any:
    """Configure Silero VAD plus silence-timeout or local Smart Turn endpointing."""
    confidence = 0.7 if settings.vad_start_sensitivity.upper() == "LOW" else 0.5
    vad_params_cls = mods.get("VADParams")
    vad_params: Any | None = None
    if vad_params_cls is not None:
        try:
            vad_params = vad_params_cls(confidence=confidence, stop_secs=0.2)
        except TypeError:
            vad_params = None

    vad_analyzer_cls = mods.get("SileroVADAnalyzer")
    vad_analyzer: Any | None = None
    if vad_analyzer_cls is not None:
        try:
            vad_analyzer = vad_analyzer_cls(
                sample_rate=settings.audio_input_sample_rate,
                params=vad_params,
            )
        except TypeError:
            try:
                vad_analyzer = vad_analyzer_cls(sample_rate=settings.audio_input_sample_rate)
            except TypeError:
                vad_analyzer = vad_analyzer_cls()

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
    if vad_analyzer is not None:
        kwargs["vad_analyzer"] = vad_analyzer
    if strategies is not None:
        kwargs["user_turn_strategies"] = strategies
    try:
        return params_cls(**kwargs)
    except TypeError:
        fallback: dict[str, Any] = {}
        if vad_analyzer is not None:
            fallback["vad_analyzer"] = vad_analyzer
        if not fallback:
            return params_cls()
        try:
            return params_cls(**fallback)
        except TypeError:
            return params_cls()


def _build_cascaded_aggregators(
    mods: dict[str, Any],
    *,
    llm: Any,
    system_prompt: str,
    tools: Sequence[Any],
    settings: Settings,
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

    user_params = _build_user_aggregator_params(mods, settings)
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
    legacy_kwargs: dict[str, Any] | None = None,
) -> Any:
    """Construct a Pipecat service preferring the 1.x Settings API with legacy fallback."""
    settings_cls = getattr(service_cls, "Settings", None)
    if settings_fields and settings_cls is not None:
        settings_obj: Any | None = None
        try:
            settings_obj = settings_cls(**settings_fields)
        except Exception as exc:
            logger.debug(
                "Settings construction failed for %s (%s); trying legacy kwargs.",
                service_cls.__name__,
                exc,
            )
        if settings_obj is not None:
            try:
                return service_cls(**base_kwargs, settings=settings_obj)
            except TypeError:
                logger.debug(
                    "%s did not accept settings=; trying legacy kwargs.",
                    service_cls.__name__,
                )
    kwargs = dict(base_kwargs)
    if legacy_kwargs is not None:
        kwargs.update(legacy_kwargs)
    elif settings_fields:
        kwargs.update(settings_fields)
    return service_cls(**kwargs)


def _build_stt_service(settings: Settings) -> Any:
    provider = settings.stt_provider
    sample_rate = settings.audio_input_sample_rate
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
            base_kwargs={"api_key": settings.stt_api_key, "sample_rate": sample_rate},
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
            base_kwargs={"api_key": settings.stt_api_key, "sample_rate": sample_rate},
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
    raise VoiceDependencyError(f"Unsupported STT_PROVIDER: {provider!r}")


def _build_llm_service(settings: Settings) -> Any:
    provider = settings.cascade_llm_provider
    api_key = settings.cascade_llm_api_key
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
        resolved_key = api_key or settings.gemini_api_key
        return _build_pipecat_service(
            service_cls,
            base_kwargs={"api_key": resolved_key},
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
    raise VoiceDependencyError(f"Unsupported CASCADE_LLM_PROVIDER: {provider!r}")


def _build_tts_service(settings: Settings) -> Any:
    provider = settings.tts_provider
    sample_rate = settings.audio_output_sample_rate
    voice = settings.tts_voice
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
            base_kwargs={"api_key": settings.tts_api_key, "sample_rate": sample_rate},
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
            base_kwargs={"api_key": settings.tts_api_key, "sample_rate": sample_rate},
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
            base_kwargs={"api_key": settings.tts_api_key, "sample_rate": sample_rate},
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
        return _build_pipecat_service(
            service_cls,
            base_kwargs={"sample_rate": sample_rate},
            settings_fields=fields,
            legacy_kwargs={"voice_id": voice} if voice else {},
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

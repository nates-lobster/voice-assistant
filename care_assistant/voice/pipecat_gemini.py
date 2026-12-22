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
    NoticeCallback,
    StatusCallback,
    TranscriptAndAudioTracker,
)

logger = logging.getLogger(__name__)

TranscriptCallback = Callable[[TranscriptTurn], Awaitable[None]]


class VoiceDependencyError(RuntimeError):
    """Raised when optional Pipecat/PortAudio dependencies are not installed."""


class PipecatGeminiLiveAdapter:
    """Single-stream speech-to-speech pipeline using Pipecat and Gemini Live.

    Pipeline topology (strictly non-cascaded):
        transport.input() -> pause_gate -> GeminiLiveLLMService -> output_observer -> transport.output()
    """

    def __init__(
        self,
        settings: Settings,
        *,
        on_transcript: TranscriptCallback | None = None,
        on_notice: NoticeCallback | None = None,
        on_status: StatusCallback | None = None,
        greet_on_start: bool = False,
        debug_frames: bool = False,
    ) -> None:
        self.settings = settings
        self.on_transcript = on_transcript
        self.on_notice = on_notice
        self.on_status = on_status
        self.greet_on_start = greet_on_start
        self.debug_frames = debug_frames
        self._paused = False
        self._session_id: str | None = None
        self._task: Any | None = None
        self._runner_task: asyncio.Task[None] | None = None
        self._greet_task: asyncio.Task[None] | None = None
        self._tracker: TranscriptAndAudioTracker | None = None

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

        self._tracker = TranscriptAndAudioTracker(
            session_id,
            on_transcript=self.on_transcript,
            on_notice=self.on_notice,
            on_status=_guarded_status if self.on_status is not None else None,
            silence_timeout_ms=self.settings.silence_timeout_ms,
            debug_frames=self.debug_frames,
        )

        if self.on_status is not None:
            await self.on_status(SessionState.CONNECTING, "Connecting to Gemini Live...")

        pause_gate = _build_pause_gate(
            pipecat_mods["FrameProcessor"],
            pipecat_mods["InputAudioRawFrame"],
            is_paused=lambda: self._paused,
            tracker=self._tracker,
            sample_rate=self.settings.audio_input_sample_rate,
        )

        output_observer = _build_output_observer(
            pipecat_mods,
            tracker=self._tracker,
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
            tools=tools,
        )

        _register_tool_handlers(llm, tools)
        self._register_transcript_handlers(llm, self._tracker)

        pipeline = pipecat_mods["Pipeline"](
            [
                transport.input(),
                pause_gate,
                llm,
                output_observer,
                transport.output(),
            ]
        )

        pipeline_params = _build_pipeline_params(
            pipecat_mods["PipelineParams"],
            allow_interruptions=self.settings.allow_barge_in,
            audio_in_sample_rate=self.settings.audio_input_sample_rate,
            audio_out_sample_rate=self.settings.audio_output_sample_rate,
        )

        task = pipecat_mods["PipelineTask"](pipeline, params=pipeline_params)
        runner = pipecat_mods["PipelineRunner"]()

        self._task = task
        self._runner_task = asyncio.create_task(runner.run(task))

        if self.greet_on_start:
            self._greet_task = asyncio.create_task(self._send_greeting_prompt(task, pipecat_mods))

        logger.info(
            "Started Gemini Live session %s (model=%s, voice=%s, in=%dHz, out=%dHz, in_dev=%s, out_dev=%s, silence=%dms, barge_in=%s, greet=%s, debug_frames=%s)",
            session_id,
            self.settings.gemini_live_model or "default",
            self.settings.gemini_live_voice or "default",
            self.settings.audio_input_sample_rate,
            self.settings.audio_output_sample_rate,
            self.settings.input_device_index,
            self.settings.output_device_index,
            self.settings.silence_timeout_ms,
            self.settings.allow_barge_in,
            self.greet_on_start,
            self.debug_frames,
        )

    async def set_paused(self, paused: bool) -> None:
        """Gate incoming microphone audio frames without tearing down the session."""
        self._paused = paused
        if self._tracker is not None and not paused:
            await self._tracker.set_state(SessionState.LISTENING, "Audio resumed — listening.")
        logger.info("Voice session %s paused=%s", self._session_id, paused)

    async def stop(self) -> None:
        """Cancel the Pipecat pipeline task, flush transcripts, and report audio stats."""
        task = self._task
        runner_task = self._runner_task
        greet_task = self._greet_task
        tracker = self._tracker
        self._task = None
        self._runner_task = None
        self._greet_task = None
        self._tracker = None
        self._paused = False

        if greet_task is not None and not greet_task.done():
            greet_task.cancel()
            try:
                await greet_task
            except asyncio.CancelledError:
                pass

        if task is not None and hasattr(task, "cancel"):
            try:
                await task.cancel()
            except Exception:
                logger.exception("Error while cancelling Pipecat task")

        if runner_task is not None and not runner_task.done():
            runner_task.cancel()
            try:
                await runner_task
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.exception("Pipecat runner exited with error during stop")

        if tracker is not None:
            await tracker.flush_assistant_turn(return_to_listening=False)
            await tracker.report_summary()

        self._session_id = None

    async def _send_greeting_prompt(self, task: Any, mods: dict[str, Any]) -> None:
        """Queue a brief spoken greeting prompt to bisect output playback vs. mic VAD."""
        try:
            await asyncio.sleep(1.5)
            if self._tracker is not None:
                await self._tracker.set_state(
                    SessionState.PROCESSING,
                    "Sending greeting test prompt to Gemini Live...",
                )
            greeting_messages = [
                {
                    "role": "user",
                    "content": "Please say a brief, warm one-sentence hello so I can confirm audio works.",
                }
            ]
            append_cls = mods.get("LLMMessagesAppendFrame")
            msg_frame_cls = mods.get("LLMMessagesFrame")
            text_frame_cls = mods.get("InputTextRawFrame")
            if append_cls is not None:
                frame = append_cls(greeting_messages, run_llm=True)
            elif msg_frame_cls is not None:
                frame = msg_frame_cls(greeting_messages)
            elif text_frame_cls is not None:
                frame = text_frame_cls(greeting_messages[0]["content"])
            else:
                if self.on_notice is not None:
                    await self.on_notice("Could not send --greet: no compatible message frame found.")
                return

            await task.queue_frames([frame])
            if self.on_notice is not None:
                await self.on_notice(f"Queued greeting test ({type(frame).__name__}).")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Greeting test prompt failed")
            if self.on_notice is not None:
                await self.on_notice(f"Greeting test failed: {exc}")

    def _register_transcript_handlers(
        self,
        llm: Any,
        tracker: TranscriptAndAudioTracker,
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
            logger.debug("on_input_transcription event not exposed; relying on frame observer")

        try:
            @llm.event_handler("on_output_transcription")
            async def _on_output(_service: Any, transcription: Any) -> None:
                text = _extract_transcript_text(transcription)
                if text:
                    await tracker.record_assistant_text(text)
        except Exception:
            logger.debug("on_output_transcription event not exposed; relying on frame observer")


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
        ),
        "ResponseStartFrameTypes": _optional_frame_types(
            frames_mod, ("LLMFullResponseStartFrame", "BotStartedSpeakingFrame")
        ),
        "TurnEndFrameTypes": _optional_frame_types(
            frames_mod, ("LLMFullResponseEndFrame", "BotStoppedSpeakingFrame")
        ),
        "ErrorFrameTypes": _optional_frame_types(frames_mod, ("ErrorFrame",)),
        "LLMMessagesAppendFrame": getattr(frames_mod, "LLMMessagesAppendFrame", None),
        "LLMMessagesFrame": getattr(frames_mod, "LLMMessagesFrame", None),
        "InputTextRawFrame": getattr(frames_mod, "InputTextRawFrame", None),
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


def _build_gemini_live_service(
    mods: dict[str, Any],
    *,
    api_key: str,
    model: str,
    voice: str,
    system_prompt: str,
    silence_timeout_ms: int,
    tools: Sequence[Any],
) -> Any:
    service_cls = mods["GeminiLiveLLMService"]
    modalities_cls = mods["GeminiModalities"]
    vad_params_cls = mods["GeminiVADParams"]

    formatted_tools = _format_tools_for_pipecat(tools) if tools else None
    input_params_cls = getattr(service_cls, "InputParams", None)
    params_obj: Any | None = None
    if input_params_cls is not None:
        params_kwargs: dict[str, Any] = {}
        if modalities_cls is not None and hasattr(modalities_cls, "AUDIO"):
            params_kwargs["modalities"] = modalities_cls.AUDIO
        if vad_params_cls is not None:
            params_kwargs["vad"] = vad_params_cls(silence_duration_ms=silence_timeout_ms)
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
            if vad_params_cls is not None:
                settings_kwargs["vad"] = vad_params_cls(silence_duration_ms=silence_timeout_ms)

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
                if result_callback is not None:
                    await result_callback(result)

            return _callback

        llm.register_function(item.name, _make_callback(item))


def _build_pause_gate(
    frame_processor_cls: type[Any],
    input_audio_frame_cls: type[Any],
    *,
    is_paused: Callable[[], bool],
    tracker: TranscriptAndAudioTracker,
    sample_rate: int,
) -> Any:
    """Drop mic frames while paused and track one-time mic signal diagnostics."""

    class _AudioPauseGate(frame_processor_cls):  # type: ignore[misc,valid-type]
        async def process_frame(self, frame: Any, direction: Any) -> None:
            await super().process_frame(frame, direction)
            if isinstance(frame, input_audio_frame_cls):
                if is_paused():
                    return
                audio_bytes = getattr(frame, "audio", b"") or b""
                frame_rate = int(getattr(frame, "sample_rate", sample_rate) or sample_rate)
                await tracker.record_input_audio(audio_bytes, sample_rate=frame_rate, paused=False)
            await self.push_frame(frame, direction)

    return _AudioPauseGate()


def _build_output_observer(
    mods: dict[str, Any],
    *,
    tracker: TranscriptAndAudioTracker,
) -> Any:
    """Observe transcripts, status boundaries, output audio chunks, and error frames."""
    frame_processor_cls = mods["FrameProcessor"]
    audio_types = mods["OutputAudioFrameTypes"]
    transcript_types = mods["TranscriptionFrameTypes"]
    text_types = mods["AssistantTextFrameTypes"]
    response_start_types = mods["ResponseStartFrameTypes"]
    turn_end_types = mods["TurnEndFrameTypes"]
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
                text = getattr(frame, "text", "") or ""
                await tracker.record_assistant_text(str(text))
            elif response_start_types and isinstance(frame, response_start_types):
                await tracker.record_response_started()
            elif turn_end_types and isinstance(frame, turn_end_types):
                await tracker.flush_assistant_turn()
            elif error_types and isinstance(frame, error_types):
                err = getattr(frame, "error", None) or getattr(frame, "message", None) or str(frame)
                await tracker.report_error(str(err))

            await self.push_frame(frame, direction)

    return _TranscriptAndAudioObserver()

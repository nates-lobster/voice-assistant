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
from care_assistant.core.events import TranscriptTurn

logger = logging.getLogger(__name__)

TranscriptCallback = Callable[[TranscriptTurn], Awaitable[None]]


class VoiceDependencyError(RuntimeError):
    """Raised when optional Pipecat/PortAudio dependencies are not installed."""


class PipecatGeminiLiveAdapter:
    """Single-stream speech-to-speech pipeline using Pipecat and Gemini Live.

    Pipeline topology (strictly non-cascaded):
        transport.input() -> pause_gate -> GeminiLiveLLMService -> transport.output()
    """

    def __init__(
        self,
        settings: Settings,
        *,
        on_transcript: TranscriptCallback | None = None,
    ) -> None:
        self.settings = settings
        self.on_transcript = on_transcript
        self._paused = False
        self._session_id: str | None = None
        self._task: Any | None = None
        self._runner_task: asyncio.Task[None] | None = None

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

        pause_gate = _build_pause_gate(
            pipecat_mods["FrameProcessor"],
            pipecat_mods["InputAudioRawFrame"],
            is_paused=lambda: self._paused,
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

        self._register_transcript_handlers(llm, session_id)

        pipeline = pipecat_mods["Pipeline"](
            [
                transport.input(),
                pause_gate,
                llm,
                transport.output(),
            ]
        )

        task = pipecat_mods["PipelineTask"](
            pipeline,
            params=pipecat_mods["PipelineParams"](
                allow_interruptions=self.settings.allow_barge_in,
                enable_metrics=False,
            ),
        )
        runner = pipecat_mods["PipelineRunner"]()

        self._task = task
        self._runner_task = asyncio.create_task(runner.run(task))
        logger.info(
            "Started Gemini Live session %s (silence=%dms, barge_in=%s)",
            session_id,
            self.settings.silence_timeout_ms,
            self.settings.allow_barge_in,
        )

    async def set_paused(self, paused: bool) -> None:
        """Gate incoming microphone audio frames without tearing down the session."""
        self._paused = paused
        logger.info("Voice session %s paused=%s", self._session_id, paused)

    async def stop(self) -> None:
        """Cancel the Pipecat pipeline task and wait for clean teardown."""
        task = self._task
        runner_task = self._runner_task
        self._task = None
        self._runner_task = None
        self._paused = False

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

        self._session_id = None

    def _register_transcript_handlers(self, llm: Any, session_id: str) -> None:
        if self.on_transcript is None or not hasattr(llm, "event_handler"):
            return

        async def _emit_turn(role: str, payload: Any) -> None:
            text = _extract_transcript_text(payload)
            if not text or self.on_transcript is None:
                return
            await self.on_transcript(TranscriptTurn(session_id=session_id, role=role, text=text))

        try:
            @llm.event_handler("on_input_transcription")
            async def _on_input(_service: Any, transcription: Any) -> None:
                await _emit_turn("user", transcription)
        except Exception:
            logger.debug("GeminiLiveLLMService does not expose on_input_transcription")

        try:
            @llm.event_handler("on_output_transcription")
            async def _on_output(_service: Any, transcription: Any) -> None:
                await _emit_turn("assistant", transcription)
        except Exception:
            logger.debug("GeminiLiveLLMService does not expose on_output_transcription")


def _extract_transcript_text(payload: Any) -> str:
    if isinstance(payload, str):
        return payload.strip()
    for attr in ("text", "transcript", "content"):
        value = getattr(payload, attr, None)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _import_pipecat() -> dict[str, Any]:
    try:
        from pipecat.frames.frames import InputAudioRawFrame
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
        "InputAudioRawFrame": InputAudioRawFrame,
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

    kwargs: dict[str, Any] = {
        "api_key": api_key,
        "system_instruction": system_prompt,
    }
    if model:
        kwargs["model"] = model
    if voice:
        kwargs["voice_id"] = voice
    if tools:
        kwargs["tools"] = list(tools)

    input_params_cls = getattr(service_cls, "InputParams", None)
    if input_params_cls is not None:
        params_kwargs: dict[str, Any] = {}
        if modalities_cls is not None and hasattr(modalities_cls, "AUDIO"):
            params_kwargs["modalities"] = modalities_cls.AUDIO
        if vad_params_cls is not None:
            params_kwargs["vad"] = vad_params_cls(silence_duration_ms=silence_timeout_ms)
        if params_kwargs:
            kwargs["params"] = input_params_cls(**params_kwargs)

    try:
        return service_cls(**kwargs)
    except TypeError:
        # Handle slight constructor variations across Pipecat releases (e.g. `voice` vs `voice_id`).
        if "voice_id" in kwargs:
            kwargs["voice"] = kwargs.pop("voice_id")
        settings_cls = getattr(service_cls, "Settings", None)
        if settings_cls is not None:
            fallback_kwargs: dict[str, Any] = {"api_key": api_key}
            if model:
                fallback_kwargs["model"] = model
            settings_kwargs: dict[str, Any] = {"system_instruction": system_prompt}
            if voice:
                settings_kwargs["voice"] = voice
            fallback_kwargs["settings"] = settings_cls(**settings_kwargs)
            return service_cls(**fallback_kwargs)
        return service_cls(**kwargs)


def _build_pause_gate(
    frame_processor_cls: type[Any],
    input_audio_frame_cls: type[Any],
    *,
    is_paused: Callable[[], bool],
) -> Any:
    """Create a tiny Pipecat FrameProcessor that drops mic frames while paused."""

    class _AudioPauseGate(frame_processor_cls):  # type: ignore[misc,valid-type]
        async def process_frame(self, frame: Any, direction: Any) -> None:
            await super().process_frame(frame, direction)
            if isinstance(frame, input_audio_frame_cls) and is_paused():
                return
            await self.push_frame(frame, direction)

    return _AudioPauseGate()

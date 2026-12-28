"""Unit tests for the Groq + Silero VAD + local Piper cascaded voice stack."""

from __future__ import annotations

import asyncio
import contextlib
import io
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from care_assistant.core.config import ConfigError, load_settings
from care_assistant.core.entrypoint import run_check
from care_assistant.core.events import SessionState
from care_assistant.voice.observer import TranscriptAndAudioTracker
from care_assistant.voice.pipecat_cascaded import (
    CASCADED_RESPONSE_STYLE_INSTRUCTION,
    DEFAULT_GROQ_LLM_MODEL,
    DEFAULT_GROQ_STT_MODEL,
    PipecatCascadedAdapter,
    _build_filler_processor,
    _build_llm_service,
    _build_stt_service,
    _build_tts_service,
    _build_user_aggregator_params,
    _build_whole_turn_text_buffer,
    append_cascaded_response_style,
)
from care_assistant.voice.piper_runtime import (
    DEFAULT_PIPER_SAMPLE_RATE,
    DEFAULT_PIPER_VOICE,
    FillerAudioBank,
    PiperVoiceRegistry,
    build_piper_tts_service,
)


class _FakeSettingsObj:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeGroqSTT:
    Settings = _FakeSettingsObj

    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeGroqLLM:
    Settings = _FakeSettingsObj

    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeGroqLLMNoReasoning:
    class Settings:
        def __init__(self, *, model: str) -> None:
            self.model = model

    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakePiperTTS:
    Settings = _FakeSettingsObj

    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs
        self._voice = None
        self.concurrent = 0
        self.max_concurrent = 0

    async def run_tts(self, text: str):  # type: ignore[no-untyped-def]
        self.concurrent += 1
        self.max_concurrent = max(self.max_concurrent, self.concurrent)
        try:
            await asyncio.sleep(0.02)
            yield ("audio", text)
        finally:
            self.concurrent -= 1


class _FakeVADParams:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeVADAnalyzer:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeVADProcessor:
    def __init__(self, *, vad_analyzer) -> None:  # type: ignore[no-untyped-def]
        self.vad_analyzer = vad_analyzer
        self.name = "vad_processor"


class _FakeFrameProcessor:
    def __init__(self) -> None:
        self.pushed: list[tuple[object, object]] = []

    async def process_frame(self, frame, direction) -> None:  # type: ignore[no-untyped-def]
        del frame, direction

    async def push_frame(self, frame, direction) -> None:  # type: ignore[no-untyped-def]
        self.pushed.append((frame, direction))


class _FakeInputAudio:
    def __init__(self, audio: bytes = b"", sample_rate: int = 16000) -> None:
        self.audio = audio
        self.sample_rate = sample_rate


class _FakeOutputAudio:
    def __init__(
        self, audio: bytes = b"", sample_rate: int = 22050, num_channels: int = 1
    ) -> None:
        self.audio = audio
        self.sample_rate = sample_rate
        self.num_channels = num_channels


class _FakeUserStarted:
    pass


class _FakeUserStopped:
    pass


class _FakeVADUserStopped:
    pass


class _FakeTextFrame:
    def __init__(self, text: str) -> None:
        self.text = text


class _FakeLLMTextFrame(_FakeTextFrame):
    pass


class _FakeTTSSpeakFrame:
    def __init__(self, text: str) -> None:
        self.text = text


class _FakeLLMStart:
    pass


class _FakeLLMEnd:
    pass


class _FakeContext:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeAggregator:
    def __init__(self, name: str) -> None:
        self.name = name

    def event_handler(self, _name: str):  # type: ignore[no-untyped-def]
        def _wrap(fn):  # type: ignore[no-untyped-def]
            return fn

        return _wrap


class _FakeAggregatorPair:
    created: list[_FakeAggregatorPair] = []

    def __init__(self, context, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.context = context
        self.kwargs = kwargs
        self._user = _FakeAggregator("user")
        self._assistant = _FakeAggregator("assistant")
        _FakeAggregatorPair.created.append(self)

    def user(self) -> _FakeAggregator:
        return self._user

    def assistant(self) -> _FakeAggregator:
        return self._assistant


class _FakeUserParams:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakePipeline:
    def __init__(self, processors) -> None:  # type: ignore[no-untyped-def]
        self.processors = list(processors)


class _FakePipelineParams:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakePipelineTask:
    def __init__(self, pipeline, *, params=None) -> None:  # type: ignore[no-untyped-def]
        self.pipeline = pipeline
        self.params = params
        self._event: asyncio.Event | None = None

    async def cancel(self) -> None:
        if self._event is not None:
            self._event.set()


class _FakePipelineRunner:
    def __init__(self, handle_sigint: bool = True) -> None:
        self.handle_sigint = handle_sigint

    async def run(self, task: _FakePipelineTask) -> None:
        task._event = asyncio.Event()
        await task._event.wait()


class _NamedProc(_FakeFrameProcessor):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name


class _FakeTransport:
    def __init__(self, params) -> None:  # type: ignore[no-untyped-def]
        self.params = params
        self._in = _NamedProc("transport.input")
        self._out = _NamedProc("transport.output")

    def input(self) -> _NamedProc:
        return self._in

    def output(self) -> _NamedProc:
        return self._out


class _FakeTransportParams:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeService:
    def __init__(self, name: str) -> None:
        self.name = name


def _groq_env(**overrides: str) -> dict[str, str]:
    env = {
        "VOICE_PIPELINE_MODE": "segmented",
        "GROQ_API_KEY": "gsk-test-secret",
        "STT_PROVIDER": "groq",
        "CASCADE_LLM_PROVIDER": "groq",
        "TTS_PROVIDER": "piper",
        "PROMPTS_DIR": str(Path("prompts")),
        "ENABLE_MEMORY": "false",
    }
    env.update(overrides)
    return env


class GroqPiperCascadedTests(unittest.TestCase):
    def test_groq_config_fallback_defaults_and_redaction(self) -> None:
        settings = load_settings(environ=_groq_env())
        settings.validate_for_live_voice()
        self.assertEqual(settings.stt_provider, "groq")
        self.assertEqual(settings.cascade_llm_provider, "groq")
        self.assertEqual(settings.cascade_llm_reasoning_effort, "low")
        self.assertEqual(settings.tts_provider, "piper")
        self.assertEqual(settings.vad_stop_secs, 0.25)
        self.assertEqual(settings.piper_length_scale, 1.15)
        self.assertEqual(settings.piper_sentence_silence, 0.25)
        self.assertEqual(settings.piper_synthesis_mode, "turn")
        self.assertFalse(settings.enable_filler_audio)
        self.assertEqual(settings.filler_phrases, ("Got it.", "One sec.", "Let me check."))

        summary = settings.redacted_summary()
        self.assertTrue(summary["groq_api_key_configured"])
        self.assertEqual(summary["vad_stop_secs"], 0.25)
        self.assertEqual(summary["cascade_llm_reasoning_effort"], "low")
        self.assertEqual(
            summary["cascade_keys_configured"],
            {"stt": True, "cascade_llm": True, "tts": True},
        )
        self.assertNotIn("gsk-test-secret", str(summary))

        # Check output reports Groq reasoning effort & VAD stop threshold
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(run_check(settings), 0)
        out = buf.getvalue()
        self.assertIn("stt=groq, llm=groq, tts=piper", out)
        self.assertIn("vad_stop=0.25s", out)
        self.assertIn("reasoning=low", out)

    def test_groq_validation_errors(self) -> None:
        missing_key = load_settings(environ=_groq_env(GROQ_API_KEY=""))
        with self.assertRaises(ConfigError) as ctx:
            missing_key.validate_for_live_voice()
        self.assertIn("GROQ_API_KEY", str(ctx.exception))

        with self.assertRaises(ConfigError):
            load_settings(environ=_groq_env(VAD_STOP_SECS="0"))
        with self.assertRaises(ConfigError):
            load_settings(environ=_groq_env(CASCADE_LLM_REASONING_EFFORT="turbo"))
        with self.assertRaises(ConfigError):
            load_settings(environ=_groq_env(PIPER_SYNTHESIS_MODE="token"))

        parsed_fillers = load_settings(
            environ=_groq_env(
                ENABLE_FILLER_AUDIO="true",
                FILLER_PHRASES="Sure.|One moment.|Checking now.",
                VAD_STOP_SECS="0.3",
                CASCADE_LLM_MODEL="openai/gpt-oss-120b",
            )
        )
        self.assertTrue(parsed_fillers.enable_filler_audio)
        self.assertEqual(parsed_fillers.vad_stop_secs, 0.3)
        self.assertEqual(
            parsed_fillers.filler_phrases,
            ("Sure.", "One moment.", "Checking now."),
        )

    def test_groq_stt_and_llm_use_settings_api_and_defaults(self) -> None:
        settings = load_settings(environ=_groq_env())
        with patch(
            "care_assistant.voice.pipecat_cascaded._load_service_class",
            return_value=_FakeGroqSTT,
        ):
            stt = _build_stt_service(settings)
        self.assertIsInstance(stt, _FakeGroqSTT)
        self.assertEqual(stt.kwargs["api_key"], "gsk-test-secret")
        self.assertNotIn("model", stt.kwargs)
        self.assertEqual(
            stt.kwargs["settings"].kwargs,
            {"model": DEFAULT_GROQ_STT_MODEL, "language": "en"},
        )

        with patch(
            "care_assistant.voice.pipecat_cascaded._load_service_class",
            return_value=_FakeGroqLLM,
        ):
            llm = _build_llm_service(settings)
        self.assertIsInstance(llm, _FakeGroqLLM)
        self.assertEqual(llm.kwargs["api_key"], "gsk-test-secret")
        self.assertNotIn("model", llm.kwargs)
        self.assertEqual(
            llm.kwargs["settings"].kwargs,
            {"model": DEFAULT_GROQ_LLM_MODEL, "reasoning_effort": "low"},
        )

        # Model override to gpt-oss-120b & fallback when Settings lacks reasoning_effort
        settings_120b = load_settings(
            environ=_groq_env(CASCADE_LLM_MODEL="openai/gpt-oss-120b")
        )
        with patch(
            "care_assistant.voice.pipecat_cascaded._load_service_class",
            return_value=_FakeGroqLLMNoReasoning,
        ):
            llm_fallback = _build_llm_service(settings_120b)
        self.assertIsInstance(llm_fallback, _FakeGroqLLMNoReasoning)
        self.assertEqual(llm_fallback.kwargs["settings"].model, "openai/gpt-oss-120b")
        self.assertNotIn("model", llm_fallback.kwargs)

    def test_vad_stop_secs_defaults_to_0_25(self) -> None:
        settings = load_settings(environ=_groq_env())
        mods = {"VADParams": _FakeVADParams, "SileroVADAnalyzer": _FakeVADAnalyzer, "LLMUserAggregatorParams": _FakeUserParams}
        params = _build_user_aggregator_params(mods, settings)
        vad = params.kwargs["vad_analyzer"]
        self.assertEqual(vad.kwargs["params"].kwargs["stop_secs"], 0.25)

    def test_piper_registry_caches_once_and_serializes_synthesis(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmpdir:
                model_dir = Path(tmpdir)
                model_file = model_dir / f"{DEFAULT_PIPER_VOICE}.onnx"
                model_file.write_bytes(b"fake-onnx")
                sentinel_voice = object()

                registry = PiperVoiceRegistry(
                    loader=lambda path, use_cuda=False: (sentinel_voice, path, use_cuda)
                )
                first = registry.load_voice(DEFAULT_PIPER_VOICE, model_dir=model_dir)
                second = registry.load_voice(DEFAULT_PIPER_VOICE, model_dir=model_dir)
                self.assertIs(first, second)
                self.assertEqual(registry.load_count, 1)
                self.assertEqual(first[2], False)  # CPU-only on Pi 4B

                with patch(
                    "care_assistant.voice.piper_runtime._import_sentence_aggregation_mode",
                    return_value="SENTENCE",
                ):
                    tts = build_piper_tts_service(
                        _FakePiperTTS,
                        voice="",
                        sample_rate=DEFAULT_PIPER_SAMPLE_RATE,
                        model_dir=model_dir,
                        registry=registry,
                    )
                self.assertEqual(tts.kwargs["use_cuda"], False)
                self.assertEqual(tts.kwargs["download_dir"], model_dir)
                self.assertEqual(tts.kwargs["text_aggregation_mode"], "SENTENCE")
                self.assertEqual(tts.kwargs["settings"].kwargs, {"voice": DEFAULT_PIPER_VOICE})
                self.assertIs(tts._voice, first)

                async def _collect(text: str) -> list[object]:
                    return [item async for item in tts.run_tts(text)]

                results = await asyncio.gather(_collect("One."), _collect("Two."), _collect("Three."))
                self.assertEqual(len(results), 3)
                self.assertEqual(tts.max_concurrent, 1)

                # Confirm _build_tts_service delegates to resident registry
                settings = load_settings(
                    environ=_groq_env(PIPER_MODEL_DIR=str(model_dir))
                )
                with (
                    patch(
                        "care_assistant.voice.pipecat_cascaded._load_service_class",
                        return_value=_FakePiperTTS,
                    ),
                    patch(
                        "care_assistant.voice.piper_runtime._import_sentence_aggregation_mode",
                        return_value="SENTENCE",
                    ),
                ):
                    tts2 = _build_tts_service(settings, piper_registry=registry)
                self.assertIs(tts2._voice, first)
                self.assertEqual(registry.load_count, 1)

        asyncio.run(_scenario())

    def test_filler_audio_bank_and_processor_deduplication(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmpdir:
                registry = PiperVoiceRegistry()
                bank = FillerAudioBank.prerender(
                    ("Got it.", "One sec."),
                    voice_obj=object(),
                    registry=registry,
                    output_dir=Path(tmpdir),
                    synthesizer=lambda _v, phrase: (
                        phrase.encode("utf-8").ljust(32, b"\x00"),
                        DEFAULT_PIPER_SAMPLE_RATE,
                    ),
                )
                self.assertEqual(len(bank), 2)
                for clip in bank.clips:
                    assert clip.wav_path is not None and clip.wav_path.is_file()
                    with wave.open(str(clip.wav_path), "rb") as wf:
                        self.assertEqual(wf.getframerate(), DEFAULT_PIPER_SAMPLE_RATE)
                        self.assertEqual(wf.getnchannels(), 1)

                tracker = TranscriptAndAudioTracker("sess-filler")
                suppressed = {"value": False}
                mods = {
                    "FrameProcessor": _FakeFrameProcessor,
                    "OutputAudioRawFrame": _FakeOutputAudio,
                    "UserStartedSpeakingFrameTypes": (_FakeUserStarted,),
                    "UserStoppedSpeakingFrameTypes": (_FakeUserStopped, _FakeVADUserStopped),
                }
                proc = _build_filler_processor(
                    mods,
                    filler_bank=bank,
                    tracker=tracker,
                    is_suppressed=lambda: suppressed["value"],
                    min_interval_s=0.0,
                )
                assert proc is not None

                # Both VAD stop and turn stop in one turn -> only ONE filler emitted.
                await proc.process_frame(_FakeVADUserStopped(), "down")
                await proc.process_frame(_FakeUserStopped(), "down")
                audio_frames = [f for f, _d in proc.pushed if isinstance(f, _FakeOutputAudio)]
                self.assertEqual(len(audio_frames), 1)
                self.assertTrue(audio_frames[0].audio.startswith(b"Got it."))

                # Next turn cycles round-robin to "One sec."
                await proc.process_frame(_FakeUserStarted(), "down")
                await proc.process_frame(_FakeUserStopped(), "down")
                audio_frames = [f for f, _d in proc.pushed if isinstance(f, _FakeOutputAudio)]
                self.assertEqual(len(audio_frames), 2)
                self.assertTrue(audio_frames[1].audio.startswith(b"One sec."))

                # Suppressed when paused / timed sequence active
                suppressed["value"] = True
                await proc.process_frame(_FakeUserStarted(), "down")
                await proc.process_frame(_FakeUserStopped(), "down")
                audio_frames = [f for f, _d in proc.pushed if isinstance(f, _FakeOutputAudio)]
                self.assertEqual(len(audio_frames), 2)

                # Suppressed when bot is already speaking
                suppressed["value"] = False
                await tracker.set_state(SessionState.RESPONDING, "speaking")
                await proc.process_frame(_FakeUserStarted(), "down")
                await proc.process_frame(_FakeUserStopped(), "down")
                audio_frames = [f for f, _d in proc.pushed if isinstance(f, _FakeOutputAudio)]
                self.assertEqual(len(audio_frames), 2)

        asyncio.run(_scenario())

    def test_cascaded_pipeline_places_single_vad_processor_and_filler(self) -> None:
        async def _scenario() -> None:
            _FakeAggregatorPair.created.clear()
            settings = load_settings(environ=_groq_env(ENABLE_FILLER_AUDIO="true"))
            bank = FillerAudioBank.prerender(
                ("Got it.",),
                voice_obj=object(),
                synthesizer=lambda _v, _p: (b"\x01\x00" * 16, DEFAULT_PIPER_SAMPLE_RATE),
            )
            mods = {
                "FrameProcessor": _FakeFrameProcessor,
                "InputAudioRawFrame": _FakeInputAudio,
                "OutputAudioRawFrame": _FakeOutputAudio,
                "OutputAudioFrameTypes": (_FakeOutputAudio,),
                "TranscriptionFrameTypes": (),
                "UserStartedSpeakingFrameTypes": (_FakeUserStarted,),
                "UserStoppedSpeakingFrameTypes": (_FakeUserStopped,),
                "AssistantTextFrameTypes": (),
                "LLMTextFrameTypes": (_FakeLLMTextFrame, _FakeTextFrame),
                "TextFrame": _FakeTextFrame,
                "LLMResponseStartFrameTypes": (_FakeLLMStart,),
                "LLMResponseEndFrameTypes": (_FakeLLMEnd,),
                "EndFrameTypes": (),
                "CancelFrameTypes": (),
                "ResponseStartFrameTypes": (),
                "TurnEndFrameTypes": (),
                "ErrorFrameTypes": (),
                "TTSSpeakFrame": _FakeTTSSpeakFrame,
                "LLMContext": _FakeContext,
                "LLMContextAggregatorPair": _FakeAggregatorPair,
                "LLMUserAggregatorParams": _FakeUserParams,
                "SileroVADAnalyzer": _FakeVADAnalyzer,
                "VADParams": _FakeVADParams,
                "VADProcessor": _FakeVADProcessor,
                "Pipeline": _FakePipeline,
                "PipelineParams": _FakePipelineParams,
                "PipelineRunner": _FakePipelineRunner,
                "PipelineTask": _FakePipelineTask,
                "LocalAudioTransport": _FakeTransport,
                "LocalAudioTransportParams": _FakeTransportParams,
            }
            stt = _FakeService("groq-stt")
            llm = _FakeService("groq-llm")
            tts = _FakeService("piper-tts")
            adapter = PipecatCascadedAdapter(settings, filler_bank=bank)
            with (
                patch(
                    "care_assistant.voice.pipecat_cascaded._import_cascaded_pipecat",
                    return_value=mods,
                ),
                patch(
                    "care_assistant.voice.pipecat_cascaded._build_stt_service",
                    return_value=stt,
                ),
                patch(
                    "care_assistant.voice.pipecat_cascaded._build_llm_service",
                    return_value=llm,
                ),
                patch(
                    "care_assistant.voice.pipecat_cascaded._build_tts_service",
                    return_value=tts,
                ),
            ):
                await adapter.start("sess-groq", "Base persona.")

            pair = _FakeAggregatorPair.created[0]
            # VAD runs ONCE in VADProcessor upstream of STT, not duplicated in user_agg.
            self.assertNotIn("vad_analyzer", pair.kwargs["user_params"].kwargs)
            prompt = pair.context.kwargs["messages"][0]["content"]
            self.assertIn("Base persona.", prompt)
            self.assertIn(CASCADED_RESPONSE_STYLE_INSTRUCTION, prompt)

            procs = adapter._task.pipeline.processors
            names = [
                getattr(p, "name", type(p).__name__)
                for p in procs
            ]
            self.assertEqual(
                names,
                [
                    "transport.input",
                    "_AudioPauseGate",
                    "vad_processor",
                    "groq-stt",
                    "user",
                    "groq-llm",
                    "_WholeTurnTextBufferProcessor",
                    "piper-tts",
                    "_FillerAudioProcessor",
                    "_TranscriptAndAudioObserver",
                    "transport.output",
                    "assistant",
                ],
            )
            await adapter.stop()

        asyncio.run(_scenario())

    def test_whole_turn_text_buffer_combines_turn_and_bypasses_tts_speak(self) -> None:
        async def _scenario() -> None:
            mods = {
                "FrameProcessor": _FakeFrameProcessor,
                "TextFrame": _FakeTextFrame,
                "LLMTextFrameTypes": (_FakeLLMTextFrame, _FakeTextFrame),
                "LLMResponseStartFrameTypes": (_FakeLLMStart,),
                "LLMResponseEndFrameTypes": (_FakeLLMEnd,),
                "EndFrameTypes": (),
                "CancelFrameTypes": (),
                "TTSSpeakFrame": _FakeTTSSpeakFrame,
            }
            buf = _build_whole_turn_text_buffer(mods)
            assert buf is not None

            await buf.process_frame(_FakeLLMStart(), "down")
            await buf.process_frame(_FakeLLMTextFrame("Good morning. "), "down")
            await buf.process_frame(_FakeLLMTextFrame("The sun is out!"), "down")
            # Nothing emitted until response end so Piper synthesizes the entire reply once.
            self.assertEqual(len([f for f, _d in buf.pushed if isinstance(f, _FakeTextFrame)]), 0)

            await buf.process_frame(_FakeLLMEnd(), "down")
            emitted_text = [f.text for f, _d in buf.pushed if isinstance(f, _FakeTextFrame)]
            self.assertEqual(emitted_text, ["Good morning. The sun is out!"])
            # Combined text must arrive BEFORE LLMFullResponseEndFrame.
            frame_types = [type(f) for f, _d in buf.pushed]
            self.assertLess(
                frame_types.index(_FakeTextFrame),
                frame_types.index(_FakeLLMEnd),
            )

            # TTSSpeakFrame (timed word lists) passes straight through untouched.
            speak = _FakeTTSSpeakFrame("apple")
            await buf.process_frame(speak, "down")
            self.assertIs(buf.pushed[-1][0], speak)

        asyncio.run(_scenario())

    def test_filler_waits_clip_duration_plus_500ms_before_reply_audio(self) -> None:
        async def _scenario() -> None:
            now = {"t": 10.0}
            sleeps: list[float] = []

            async def _fake_sleep(seconds: float) -> None:
                sleeps.append(seconds)
                now["t"] += seconds

            # 0.4s clip at 22050 Hz mono 16-bit PCM = 22050 * 2 * 0.4 = 17640 bytes
            clip_bytes = b"\x01\x00" * int(DEFAULT_PIPER_SAMPLE_RATE * 0.4)
            bank = FillerAudioBank.prerender(
                ("One sec.",),
                voice_obj=object(),
                synthesizer=lambda _v, _p: (clip_bytes, DEFAULT_PIPER_SAMPLE_RATE),
            )
            tracker = TranscriptAndAudioTracker("sess-gap")
            mods = {
                "FrameProcessor": _FakeFrameProcessor,
                "OutputAudioRawFrame": _FakeOutputAudio,
                "OutputAudioFrameTypes": (_FakeOutputAudio,),
                "UserStartedSpeakingFrameTypes": (_FakeUserStarted,),
                "UserStoppedSpeakingFrameTypes": (_FakeUserStopped,),
            }
            proc = _build_filler_processor(
                mods,
                filler_bank=bank,
                tracker=tracker,
                is_suppressed=lambda: False,
                min_interval_s=0.0,
                min_reply_gap_s=0.5,
                clock=lambda: now["t"],
                sleep=_fake_sleep,
            )
            assert proc is not None

            await proc.process_frame(_FakeUserStopped(), "down")
            # Reply arrives only 0.2s later while the 0.4s filler is still playing.
            now["t"] = 10.2
            reply_frame = _FakeOutputAudio(audio=b"\x02\x00" * 16)
            await proc.process_frame(reply_frame, "down")

            # Must wait remaining 0.2s of clip + 0.5s breathing pause = 0.7s.
            self.assertEqual(len(sleeps), 1)
            self.assertAlmostEqual(sleeps[0], 0.7, places=2)
            self.assertIs(proc.pushed[-1][0], reply_frame)

        asyncio.run(_scenario())

    def test_append_cascaded_response_style_is_idempotent(self) -> None:
        once = append_cascaded_response_style("Warm companion.")
        twice = append_cascaded_response_style(once)
        self.assertEqual(once, twice)
        self.assertIn("usually 1 to 3 complete sentences", once)
        self.assertIn("clear punctuation", once)
        # Ensure base Gemini Live persona.md was not altered.
        persona_text = Path("prompts/persona.md").read_text(encoding="utf-8")
        self.assertNotIn("Voice Response Pacing", persona_text)


if __name__ == "__main__":
    unittest.main()

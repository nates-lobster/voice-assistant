"""Phase 4E unit tests: optional cascaded STT -> LLM -> TTS adapter."""

from __future__ import annotations

import asyncio
import contextlib
import io
import unittest
from pathlib import Path
from unittest.mock import ANY, AsyncMock, patch

from care_assistant.core.config import ConfigError, load_settings
from care_assistant.core.entrypoint import _create_orchestrator, run_check
from care_assistant.memory.tools import LiveToolSpec
from care_assistant.voice.mock import MockVoiceSessionAdapter
from care_assistant.voice.pipecat_cascaded import (
    PipecatCascadedAdapter,
    VoiceDependencyError,
    _build_pipecat_service,
    _build_user_aggregator_params,
)
from care_assistant.core.prompts import build_tool_catalog
from care_assistant.tools.home_commands import build_home_command_tools
from care_assistant.tools.web_lookup import build_web_lookup_tools
from care_assistant.display.base import DisplayAdapter
from care_assistant.voice.pipecat_gemini import (
    PipecatGeminiLiveAdapter,
    _format_tools_for_pipecat,
    _register_tool_handlers,
)
from care_assistant.voice.timed_sequence import run_timed_word_sequence

_CASCADED_ENV = {
    "VOICE_PIPELINE_MODE": "segmented",
    "STT_PROVIDER": "deepgram",
    "STT_API_KEY": "stt-secret",
    "STT_MODEL": "nova-3",
    "CASCADE_LLM_PROVIDER": "anthropic",
    "CASCADE_LLM_MODEL": "claude-haiku-test",
    "CASCADE_LLM_API_KEY": "llm-secret",
    "TTS_PROVIDER": "cartesia",
    "TTS_API_KEY": "tts-secret",
    "TTS_VOICE": "voice-123",
    "TURN_DETECTION_MODE": "smart_turn",
}


class _FakeVADParams:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeVADAnalyzer:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeStartStrategy:
    pass


class _FakeSpeechTimeoutStop:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeSmartTurnAnalyzer:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeTurnAnalyzerStop:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs
        self.turn_analyzer = kwargs.get("turn_analyzer")


class _FakeUserTurnStrategies:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeUserParams:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeServiceWithSettings:
    class Settings:
        def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
            self.kwargs = kwargs

    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeServiceLegacy:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeFrameProcessor:
    async def process_frame(self, frame, direction) -> None:  # type: ignore[no-untyped-def]
        del frame, direction

    async def push_frame(self, frame, direction) -> None:  # type: ignore[no-untyped-def]
        del frame, direction


class _FakeInputAudio:
    def __init__(self, audio: bytes = b"", sample_rate: int = 16000) -> None:
        self.audio = audio
        self.sample_rate = sample_rate


class _FakeOutputAudio:
    def __init__(self, audio: bytes = b"", sample_rate: int = 24000, num_channels: int = 1) -> None:
        self.audio = audio
        self.sample_rate = sample_rate
        self.num_channels = num_channels


class _FakeTranscription:
    def __init__(self, text: str = "") -> None:
        self.text = text


class _FakeText:
    def __init__(self, text: str = "") -> None:
        self.text = text


class _FakeError:
    def __init__(self, error: str = "") -> None:
        self.error = error


class _FakeTTSSpeakFrame:
    def __init__(
        self,
        text: str,
        append_to_context: bool = True,
        **kwargs,  # type: ignore[no-untyped-def]
    ) -> None:
        self.text = text
        self.append_to_context = append_to_context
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
        self.cancelled = False
        self._cancel_event: asyncio.Event | None = None

    async def cancel(self) -> None:
        self.cancelled = True
        if self._cancel_event is not None:
            self._cancel_event.set()


class _FakePipelineRunner:
    def __init__(self, handle_sigint: bool = True) -> None:
        self.handle_sigint = handle_sigint

    async def run(self, task: _FakePipelineTask) -> None:
        task._cancel_event = asyncio.Event()
        await task._cancel_event.wait()


class _FakeTransportParams:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _NamedProcessor(_FakeFrameProcessor):
    def __init__(self, name: str) -> None:
        self.name = name


class _FakeTransport:
    def __init__(self, params) -> None:  # type: ignore[no-untyped-def]
        self.params = params
        self.input_processor = _NamedProcessor("transport.input")
        self.output_processor = _NamedProcessor("transport.output")

    def input(self) -> _NamedProcessor:
        return self.input_processor

    def output(self) -> _NamedProcessor:
        return self.output_processor


class _FakeAggregator:
    def __init__(self, name: str) -> None:
        self.name = name
        self.handlers: dict[str, object] = {}

    def event_handler(self, event_name: str):  # type: ignore[no-untyped-def]
        def _decorator(fn):  # type: ignore[no-untyped-def]
            self.handlers[event_name] = fn
            return fn

        return _decorator


class _FakeContext:
    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.kwargs = kwargs


class _FakeAggregatorPair:
    created_pairs: list[_FakeAggregatorPair] = []

    def __init__(self, context, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self.context = context
        self.kwargs = kwargs
        self._user = _FakeAggregator("user")
        self._assistant = _FakeAggregator("assistant")
        _FakeAggregatorPair.created_pairs.append(self)

    def user(self) -> _FakeAggregator:
        return self._user

    def assistant(self) -> _FakeAggregator:
        return self._assistant


class _FakeSTT:
    name = "fake-stt"


class _FakeLLM:
    name = "fake-llm"

    def __init__(self) -> None:
        self.registered_functions: dict[str, object] = {}

    def register_function(self, name: str, callback) -> None:  # type: ignore[no-untyped-def]
        self.registered_functions[name] = callback


class _FakeTTS:
    name = "fake-tts"

    def __init__(self) -> None:
        self.queued_frames: list[object] = []

    async def queue_frame(self, frame) -> None:  # type: ignore[no-untyped-def]
        self.queued_frames.append(frame)


def _fake_mods() -> dict[str, object]:
    return {
        "FrameProcessor": _FakeFrameProcessor,
        "InputAudioRawFrame": _FakeInputAudio,
        "OutputAudioFrameTypes": (_FakeOutputAudio,),
        "TranscriptionFrameTypes": (_FakeTranscription,),
        "AssistantTextFrameTypes": (_FakeText,),
        "ResponseStartFrameTypes": (),
        "TurnEndFrameTypes": (),
        "ErrorFrameTypes": (_FakeError,),
        "TTSSpeakFrame": _FakeTTSSpeakFrame,
        "LLMContext": _FakeContext,
        "LLMContextAggregatorPair": _FakeAggregatorPair,
        "LLMUserAggregatorParams": _FakeUserParams,
        "SileroVADAnalyzer": _FakeVADAnalyzer,
        "VADParams": _FakeVADParams,
        "UserTurnStrategies": _FakeUserTurnStrategies,
        "VADUserTurnStartStrategy": _FakeStartStrategy,
        "TranscriptionUserTurnStartStrategy": _FakeStartStrategy,
        "SpeechTimeoutUserTurnStopStrategy": _FakeSpeechTimeoutStop,
        "TurnAnalyzerUserTurnStopStrategy": _FakeTurnAnalyzerStop,
        "LocalSmartTurnAnalyzerV3": _FakeSmartTurnAnalyzer,
        "Pipeline": _FakePipeline,
        "PipelineParams": _FakePipelineParams,
        "PipelineRunner": _FakePipelineRunner,
        "PipelineTask": _FakePipelineTask,
        "LocalAudioTransport": _FakeTransport,
        "LocalAudioTransportParams": _FakeTransportParams,
    }


class Phase4ECascadedTests(unittest.TestCase):
    def test_default_pipeline_mode_remains_gemini_live(self) -> None:
        settings = load_settings(environ={})
        self.assertEqual(settings.voice_pipeline_mode, "unified")
        self.assertEqual(settings.turn_detection_mode, "silence")
        self.assertEqual(settings.stt_provider, "")

    def test_cascaded_env_parsing_and_redacted_summary(self) -> None:
        settings = load_settings(environ=dict(_CASCADED_ENV))
        self.assertEqual(settings.voice_pipeline_mode, "segmented")
        self.assertEqual(settings.stt_provider, "deepgram")
        self.assertEqual(settings.stt_api_key, "stt-secret")
        self.assertEqual(settings.stt_model, "nova-3")
        self.assertEqual(settings.cascade_llm_provider, "anthropic")
        self.assertEqual(settings.cascade_llm_model, "claude-haiku-test")
        self.assertEqual(settings.cascade_llm_api_key, "llm-secret")
        self.assertEqual(settings.tts_provider, "cartesia")
        self.assertEqual(settings.tts_api_key, "tts-secret")
        self.assertEqual(settings.tts_voice, "voice-123")
        self.assertEqual(settings.turn_detection_mode, "smart_turn")

        summary = settings.redacted_summary()
        self.assertEqual(summary["voice_pipeline_mode"], "segmented")
        self.assertEqual(summary["turn_detection_mode"], "smart_turn")
        self.assertEqual(
            summary["cascade_keys_configured"],
            {"stt": True, "cascade_llm": True, "tts": True},
        )
        rendered = str(summary)
        self.assertNotIn("stt-secret", rendered)
        self.assertNotIn("llm-secret", rendered)
        self.assertNotIn("tts-secret", rendered)

    def test_cascaded_config_validation_matrix(self) -> None:
        with self.assertRaises(ConfigError):
            load_settings(environ={"VOICE_PIPELINE_MODE": "unknown"})
        with self.assertRaises(ConfigError):
            load_settings(environ={"STT_PROVIDER": "bogus"})
        with self.assertRaises(ConfigError):
            load_settings(environ={"CASCADE_LLM_PROVIDER": "bogus"})
        with self.assertRaises(ConfigError):
            load_settings(environ={"TTS_PROVIDER": "bogus"})
        with self.assertRaises(ConfigError):
            load_settings(environ={"TURN_DETECTION_MODE": "bogus"})
        with self.assertRaises(ConfigError):
            load_settings(environ={"VOICE_PIPELINE_MODE": "segmented"})

        cloud_env = dict(_CASCADED_ENV)
        cloud_env.update({"STT_API_KEY": "", "CASCADE_LLM_API_KEY": "", "TTS_API_KEY": ""})
        cloud_settings = load_settings(environ=cloud_env)
        with self.assertRaises(ConfigError) as ctx:
            cloud_settings.validate_for_live_voice()
        message = str(ctx.exception)
        self.assertIn("STT_API_KEY", message)
        self.assertIn("CASCADE_LLM_API_KEY", message)
        self.assertIn("TTS_API_KEY", message)

        local_settings = load_settings(
            environ={
                "VOICE_PIPELINE_MODE": "segmented",
                "STT_PROVIDER": "faster_whisper",
                "CASCADE_LLM_PROVIDER": "openai_compat",
                "CASCADE_LLM_BASE_URL": "http://127.0.0.1:11434/v1",
                "TTS_PROVIDER": "piper",
            }
        )
        local_settings.validate_for_live_voice()

        gemini_fallback_settings = load_settings(
            environ={
                "VOICE_PIPELINE_MODE": "segmented",
                "STT_PROVIDER": "deepgram",
                "STT_API_KEY": "stt-key",
                "CASCADE_LLM_PROVIDER": "gemini",
                "TTS_PROVIDER": "deepgram",
                "TTS_API_KEY": "tts-key",
                "GOOGLE_API_KEY": "google-key",
            }
        )
        gemini_fallback_settings.validate_for_live_voice()

    def test_entrypoint_routes_cascaded_mode_and_check_prints_mode(self) -> None:
        settings = load_settings(
            environ={
                "VOICE_PIPELINE_MODE": "segmented",
                "STT_PROVIDER": "faster_whisper",
                "CASCADE_LLM_PROVIDER": "openai_compat",
                "CASCADE_LLM_BASE_URL": "http://127.0.0.1:11434/v1",
                "TTS_PROVIDER": "piper",
                "PROMPTS_DIR": str(Path("prompts")),
                "ENABLE_MEMORY": "false",
            }
        )
        orch = _create_orchestrator(settings, dry_run=False)
        self.assertIsInstance(orch.voice, PipecatCascadedAdapter)

        gemini_settings = load_settings(
            environ={
                "PROMPTS_DIR": str(Path("prompts")),
                "ENABLE_MEMORY": "false",
            }
        )
        gemini_orch = _create_orchestrator(gemini_settings, dry_run=False)
        self.assertIsInstance(gemini_orch.voice, PipecatGeminiLiveAdapter)

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(run_check(settings), 0)
        output = buffer.getvalue()
        self.assertIn("Voice pipeline mode: segmented", output)
        self.assertIn("stt=faster_whisper, llm=openai_compat, tts=piper", output)


    def test_failed_tool_result_tells_the_model_to_speak_instead_of_going_silent(self) -> None:
        from care_assistant.voice.pipecat_gemini import _with_tool_failure_guidance

        failed = _with_tool_failure_guidance({"error": "tool exploded"})
        self.assertIn("error", failed)
        self.assertIn("tell the user", failed["note"])
        # Successful results and non-dict payloads pass through untouched.
        self.assertNotIn("note", _with_tool_failure_guidance({"word_count": 16}))
        self.assertEqual(_with_tool_failure_guidance("plain text"), "plain text")

    def test_timed_sequence_runner_exact_gaps_and_abort(self) -> None:
        async def _scenario() -> None:
            events: list[tuple[object, ...]] = []

            async def _speak(word: str) -> None:
                events.append(("speak", word))

            async def _wait(word: str, index: int) -> None:
                events.append(("wait", word, index))

            async def _sleep(seconds: float) -> None:
                events.append(("sleep", seconds))

            spoken = await run_timed_word_sequence(
                ["  apple  ", "", "river", "ocean"],
                gap_s=1.0,
                speak_word=_speak,
                wait_for_word_end=_wait,
                sleep=_sleep,
            )
            self.assertEqual(spoken, 3)
            self.assertEqual(
                events,
                [
                    ("speak", "apple"),
                    ("wait", "apple", 0),
                    ("sleep", 1.0),
                    ("speak", "river"),
                    ("wait", "river", 1),
                    ("sleep", 1.0),
                    ("speak", "ocean"),
                    ("wait", "ocean", 2),
                ],
            )

            aborted_events: list[tuple[object, ...]] = []

            async def _speak2(word: str) -> None:
                aborted_events.append(("speak", word))

            async def _wait2(word: str, index: int) -> None:
                aborted_events.append(("wait", word, index))

            async def _sleep2(seconds: float) -> None:
                aborted_events.append(("sleep", seconds))

            spoken_aborted = await run_timed_word_sequence(
                ["one", "two"],
                gap_s=0.5,
                speak_word=_speak2,
                wait_for_word_end=_wait2,
                sleep=_sleep2,
                should_abort=lambda: bool(aborted_events and aborted_events[-1][0] == "wait"),
            )
            self.assertEqual(spoken_aborted, 1)
            self.assertEqual(aborted_events, [("speak", "one"), ("wait", "one", 0)])

        asyncio.run(_scenario())

    def test_mock_and_gemini_timed_sequence_helpers(self) -> None:
        async def _scenario() -> None:
            mock = MockVoiceSessionAdapter()
            await mock.speak_timed_sequence(["one", "two"], gap_s=0)
            self.assertEqual(mock.spoken_sequences, [(("one", "two"), 0.0)])

            settings = load_settings(environ={})
            gemini = PipecatGeminiLiveAdapter(settings)
            with self.assertRaises(NotImplementedError):
                await gemini.speak_timed_sequence(["one"], gap_s=0)

        asyncio.run(_scenario())

    def test_user_aggregator_params_silence_and_smart_turn(self) -> None:
        base_settings = load_settings(
            environ={
                "VOICE_PIPELINE_MODE": "segmented",
                "STT_PROVIDER": "faster_whisper",
                "CASCADE_LLM_PROVIDER": "openai_compat",
                "CASCADE_LLM_BASE_URL": "http://127.0.0.1:11434/v1",
                "TTS_PROVIDER": "piper",
                "SILENCE_TIMEOUT_MS": "2400",
                "VAD_START_SENSITIVITY": "LOW",
                "TURN_DETECTION_MODE": "silence",
            }
        )
        mods = _fake_mods()
        params = _build_user_aggregator_params(mods, base_settings)
        assert isinstance(params, _FakeUserParams)
        vad = params.kwargs["vad_analyzer"]
        assert isinstance(vad, _FakeVADAnalyzer)
        self.assertEqual(vad.kwargs["sample_rate"], 16000)
        vad_params = vad.kwargs["params"]
        assert isinstance(vad_params, _FakeVADParams)
        self.assertEqual(vad_params.kwargs["confidence"], 0.7)
        strategies = params.kwargs["user_turn_strategies"]
        assert isinstance(strategies, _FakeUserTurnStrategies)
        self.assertEqual(len(strategies.kwargs["start"]), 2)
        stop = strategies.kwargs["stop"][0]
        assert isinstance(stop, _FakeSpeechTimeoutStop)
        self.assertEqual(stop.kwargs["user_speech_timeout"], 2.4)

        smart_settings = load_settings(
            environ={
                "VOICE_PIPELINE_MODE": "segmented",
                "STT_PROVIDER": "faster_whisper",
                "CASCADE_LLM_PROVIDER": "openai_compat",
                "CASCADE_LLM_BASE_URL": "http://127.0.0.1:11434/v1",
                "TTS_PROVIDER": "piper",
                "TURN_DETECTION_MODE": "smart_turn",
            }
        )
        smart_params = _build_user_aggregator_params(mods, smart_settings)
        assert isinstance(smart_params, _FakeUserParams)
        smart_stop = smart_params.kwargs["user_turn_strategies"].kwargs["stop"][0]
        assert isinstance(smart_stop, _FakeTurnAnalyzerStop)
        self.assertIsInstance(smart_stop.turn_analyzer, _FakeSmartTurnAnalyzer)

        missing_mods = dict(mods)
        missing_mods["LocalSmartTurnAnalyzerV3"] = None
        with self.assertRaises(VoiceDependencyError):
            _build_user_aggregator_params(missing_mods, smart_settings)

    def test_service_constructor_prefers_settings_with_legacy_fallback(self) -> None:
        with_settings = _build_pipecat_service(
            _FakeServiceWithSettings,
            base_kwargs={"api_key": "k"},
            settings_fields={"model": "m"},
            legacy_kwargs={"model": "legacy-m"},
        )
        self.assertEqual(with_settings.kwargs["api_key"], "k")
        self.assertIsInstance(with_settings.kwargs["settings"], _FakeServiceWithSettings.Settings)
        self.assertEqual(with_settings.kwargs["settings"].kwargs, {"model": "m"})

        legacy = _build_pipecat_service(
            _FakeServiceLegacy,
            base_kwargs={"api_key": "k"},
            settings_fields={"model": "m"},
            legacy_kwargs={"voice_id": "v"},
        )
        self.assertEqual(legacy.kwargs, {"api_key": "k", "voice_id": "v"})


    def test_every_live_tool_is_advertised_registered_and_listed_in_the_prompt(self) -> None:
        """Groq rejects any call to a tool that is not in request.tools, so all three
        views of the tool set (schema, handler registry, prompt catalog) must agree."""

        class _Display(DisplayAdapter):
            async def show_status(self, state, message: str = "") -> None:  # type: ignore[override]
                pass

            async def show_transcript(self, turn) -> None:  # type: ignore[override]
                pass

            async def show_notice(self, message: str) -> None:  # type: ignore[override]
                pass

            async def show_scene(self, scene: str, payload=None) -> None:  # type: ignore[override]
                pass

        async def _scenario() -> None:
            tools = tuple(
                build_home_command_tools(_Display(), gallery_lookup=lambda kind, query: [])
            ) + tuple(
                build_web_lookup_tools(brave_api_key="test-key", gallery_lookup=lambda kind, query: [])
            )
            names = [spec.name for spec in tools]
            self.assertEqual(len(names), len(set(names)), "tool names must be unique")
            self.assertGreaterEqual(len(names), 8)

            # 1. The provider-facing schema advertises every tool.
            formatted = _format_tools_for_pipecat(tools)
            advertised: set[str] = set()
            if isinstance(formatted, list):
                for group in formatted:
                    for decl in group.get("function_declarations", []):
                        advertised.add(decl["name"])
            else:  # ToolsSchema when pipecat is installed
                advertised = {schema.name for schema in formatted.standard_tools}
            self.assertEqual(advertised, set(names))

            # 2. Every tool has a callable handler registered on the LLM service.
            llm = _FakeLLM()
            _register_tool_handlers(llm, tools)
            self.assertEqual(set(llm.registered_functions), set(names))

            # 3. The prompt catalog lists exactly those names and no others.
            catalog = build_tool_catalog(tools)
            for name in names:
                self.assertIn(f"`{name}`", catalog)
            self.assertEqual(catalog.count("- `"), len(names))
            self.assertNotIn("`show_images`", catalog)

            # 4. Each registered handler actually runs and returns a result.
            results: list[object] = []

            async def _collect(result: object) -> None:
                results.append(result)

            for name, callback in llm.registered_functions.items():
                call = type("Call", (), {})()
                call.arguments = {}
                call.result_callback = _collect
                await callback(call)  # type: ignore[operator]
            self.assertEqual(len(results), len(names))
            self.assertTrue(all(isinstance(item, dict) for item in results))

        asyncio.run(_scenario())

    def test_cascaded_adapter_pipeline_topology_and_timed_tts(self) -> None:
        async def _scenario() -> None:
            _FakeAggregatorPair.created_pairs.clear()
            settings = load_settings(
                environ={
                    "VOICE_PIPELINE_MODE": "segmented",
                    "STT_PROVIDER": "faster_whisper",
                    "CASCADE_LLM_PROVIDER": "openai_compat",
                    "CASCADE_LLM_BASE_URL": "http://127.0.0.1:11434/v1",
                    "TTS_PROVIDER": "piper",
                    "PROMPTS_DIR": str(Path("prompts")),
                    "ENABLE_MEMORY": "false",
                }
            )
            mods = _fake_mods()
            stt = _FakeSTT()
            llm = _FakeLLM()
            tts = _FakeTTS()
            tool = LiveToolSpec(
                name="get_patient_fact",
                description="Read a fact.",
                properties={"key": {"type": "string"}},
                required=("key",),
                handler=lambda args: asyncio.sleep(0, result={"ok": True}),  # type: ignore[arg-type]
            )
            adapter = PipecatCascadedAdapter(settings)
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
                await adapter.start("session-1", "You are calm.", tools=(tool,))

            self.assertEqual(set(llm.registered_functions.keys()), {"get_patient_fact"})
            self.assertEqual(len(_FakeAggregatorPair.created_pairs), 1)
            pair = _FakeAggregatorPair.created_pairs[0]
            self.assertEqual(
                pair.context.kwargs["messages"],
                [{"role": "system", "content": "You are calm."}],
            )
            self.assertIn("tools", pair.context.kwargs)

            task = adapter._task
            assert isinstance(task, _FakePipelineTask)
            processors = task.pipeline.processors
            self.assertEqual(type(processors[0]).__name__, "_NamedProcessor")
            self.assertEqual(processors[0].name, "transport.input")
            self.assertEqual(type(processors[1]).__name__, "_AudioPauseGate")
            self.assertIs(processors[2], stt)
            self.assertEqual(processors[3].name, "user")
            self.assertIs(processors[4], llm)
            self.assertIs(processors[5], tts)
            self.assertEqual(type(processors[6]).__name__, "_TranscriptAndAudioObserver")
            self.assertEqual(processors[7].name, "transport.output")
            self.assertEqual(processors[8].name, "assistant")

            adapter._wait_for_sequence_word_end = AsyncMock(return_value=None)  # type: ignore[method-assign]
            adapter._abortable_sleep = AsyncMock(return_value=None)  # type: ignore[method-assign]
            await adapter.speak_timed_sequence(["  apple ", "", "river"], gap_s=0.5)
            self.assertEqual(
                [(f.text, f.append_to_context) for f in tts.queued_frames],  # type: ignore[attr-defined]
                [("apple", False), ("river", False)],
            )
            adapter._abortable_sleep.assert_awaited_once_with(0.5, ANY)  # type: ignore[attr-defined]

            await adapter.set_paused(True)
            self.assertTrue(adapter._paused)
            await adapter.set_paused(False)
            self.assertFalse(adapter._paused)
            await adapter.stop()
            assert isinstance(task, _FakePipelineTask)
            self.assertTrue(task.cancelled)

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()

"""Unit tests for spoken-text sanitization, home commands, weather cards, and test routing."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from care_assistant.assessments.registry import load_assessment_protocols
from care_assistant.assessments.tools import build_assessment_tools
from care_assistant.core.entrypoint import get_tool_status_cue
from care_assistant.memory.sqlite_store import SQLiteMemoryStore
from care_assistant.tools.home_commands import build_home_command_tools
from care_assistant.tools.web_lookup import (
    build_web_lookup_tools,
    format_spoken_weather_summary,
)
from care_assistant.voice.observer import HalfDuplexAudioGate, TranscriptAndAudioTracker
from care_assistant.voice.pipecat_cascaded import (
    _build_filler_processor,
    _build_speech_text_sanitizer,
    _build_whole_turn_text_buffer,
)
from care_assistant.voice.pipecat_gemini import _build_context_aggregators, _build_output_observer
from care_assistant.voice.piper_runtime import DEFAULT_PIPER_SAMPLE_RATE, FillerAudioBank
from care_assistant.voice.speech_text import normalize_for_speech


class _FakeDisplay:
    def __init__(self) -> None:
        self.scenes: list[tuple[str, dict[str, object]]] = []

    async def show_scene(self, scene: str, payload: dict[str, object]) -> None:
        self.scenes.append((scene, payload))


class _FakeFrameProcessor:
    def __init__(self) -> None:
        self.pushed: list[tuple[object, object]] = []

    async def process_frame(self, frame, direction) -> None:  # type: ignore[no-untyped-def]
        del frame, direction

    async def push_frame(self, frame, direction) -> None:  # type: ignore[no-untyped-def]
        self.pushed.append((frame, direction))


class _FakeTextFrame:
    def __init__(self, text: str) -> None:
        self.text = text


class _FakeLLMTextFrame(_FakeTextFrame):
    pass


class _FakeTTSSpeakFrame:
    def __init__(self, text: str) -> None:
        self.text = text


class _FakeTTSTextFrame(_FakeTextFrame):
    pass


class _FakeTranscriptionFrame(_FakeTextFrame):
    pass


class _FakeLLMStart:
    pass


class _FakeLLMEnd:
    pass


class _FakeOutputAudio:
    def __init__(
        self, audio: bytes = b"", sample_rate: int = DEFAULT_PIPER_SAMPLE_RATE, num_channels: int = 1
    ) -> None:
        self.audio = audio
        self.sample_rate = sample_rate
        self.num_channels = num_channels


class _FakeUserStarted:
    pass


class _FakeUserStopped:
    pass


class _FakeToolCallStarted:
    pass


class HomeAndSpeechTests(unittest.TestCase):
    def test_normalize_for_speech_expands_units_and_strips_emoji_markdown(self) -> None:
        self.assertEqual(
            normalize_for_speech("It's 47°F with 12 mph wind 🌤️"),
            "It's 47 degrees Fahrenheit with 12 miles per hour wind",
        )
        self.assertEqual(normalize_for_speech("47 F"), "47 degrees Fahrenheit")
        self.assertEqual(normalize_for_speech("20 C"), "20 degrees Celsius")
        self.assertEqual(normalize_for_speech("5 mins"), "5 minutes")
        self.assertEqual(normalize_for_speech("1 min"), "1 minute")
        self.assertEqual(normalize_for_speech("30%"), "30 percent")
        self.assertEqual(normalize_for_speech("**Hello**"), "Hello")

    def test_normalize_for_speech_preserves_token_boundaries_for_streaming(self) -> None:
        # Default behavior trims ends
        self.assertEqual(normalize_for_speech(" a "), "a")

        # preserve_boundaries preserves leading/trailing spaces across streaming token chunks
        self.assertEqual(normalize_for_speech(" a", preserve_boundaries=True), " a")
        self.assertEqual(normalize_for_speech(" calm", preserve_boundaries=True), " calm")
        self.assertEqual(normalize_for_speech(" companion ", preserve_boundaries=True), " companion ")
        self.assertEqual(normalize_for_speech(" ", preserve_boundaries=True), " ")

        tokens = ["I'm", " a", " calm", " companion", " here", " to", " chat."]
        reconstructed = "".join(normalize_for_speech(t, preserve_boundaries=True) for t in tokens)
        self.assertEqual(reconstructed, "I'm a calm companion here to chat.")

    def test_home_command_tools_cover_music_videos_jokes_timer_and_go_home(self) -> None:
        async def _scenario() -> None:
            display = _FakeDisplay()
            go_home_calls: list[bool] = []
            tools = {
                spec.name: spec
                for spec in build_home_command_tools(
                    display,
                    schedule_go_home=lambda: go_home_calls.append(True),
                )
            }
            self.assertEqual(
                set(tools.keys()),
                {"go_home", "play_music", "show_videos", "show_gallery", "tell_joke", "set_timer", "show_checklist"},
            )

            # Jokes rotate without immediate repeat
            joke_1 = await tools["tell_joke"].handler({})
            joke_2 = await tools["tell_joke"].handler({})
            self.assertNotEqual(joke_1["joke"], joke_2["joke"])

            # Music play / next / pause / stop
            res_play = await tools["play_music"].handler({"action": "play", "query": "rain"})
            self.assertTrue(res_play["playing"])
            self.assertEqual(display.scenes[-1][0], "media")
            self.assertEqual(res_play["track"], "Windowpane Rain")

            res_next = await tools["play_music"].handler({"action": "next"})
            self.assertTrue(res_next["playing"])
            self.assertNotEqual(res_next["track"], res_play["track"])

            res_pause = await tools["play_music"].handler({"action": "pause"})
            self.assertFalse(res_pause["playing"])
            self.assertEqual(display.scenes[-1][0], "media")

            res_stop = await tools["play_music"].handler({"action": "stop"})
            self.assertFalse(res_stop["playing"])
            self.assertEqual(display.scenes[-1][0], "active")

            # Videos filtered by topic
            res_vid = await tools["show_videos"].handler({"topic": "birds"})
            self.assertEqual(display.scenes[-1][0], "video")
            self.assertEqual(res_vid["selected_title"], "Backyard Songbirds")

            # Timer with spoken duration
            res_timer = await tools["set_timer"].handler({"label": "Tea", "minutes": 3, "seconds": 1})
            self.assertTrue(res_timer["set"])
            self.assertEqual(res_timer["spoken_duration"], "3 minutes and 1 second")
            self.assertEqual(display.scenes[-1][0], "timer")

            # go_home keep_listening vs sleeping home screen
            res_clear = await tools["go_home"].handler({"keep_listening": True})
            self.assertEqual(res_clear["screen"], "active")
            self.assertEqual(display.scenes[-1][0], "active")
            self.assertEqual(len(go_home_calls), 0)

            res_home = await tools["go_home"].handler({})
            self.assertEqual(res_home["screen"], "home")
            self.assertEqual(len(go_home_calls), 1)

        asyncio.run(_scenario())

    def test_spoken_weather_summary_and_cards(self) -> None:
        sample = {
            "found": True,
            "location": "Portland, Oregon, United States",
            "temperature_f": 47.2,
            "feels_like_f": 44.0,
            "high_f": 53.0,
            "low_f": 39.0,
            "humidity_pct": 72,
            "wind_mph": 12.4,
            "precip_chance_pct": 40,
        }
        spoken = format_spoken_weather_summary(sample)
        self.assertIn("47 degrees Fahrenheit", spoken)
        self.assertIn("12 miles per hour", spoken)
        self.assertIn("40 percent", spoken)

        async def _scenario() -> None:
            weather_cards: list[dict[str, object]] = []
            topic_cards: list[dict[str, object]] = []
            weather_summaries: list[str] = []

            async def _on_wx(summary: str) -> None:
                weather_summaries.append(summary)

            async def _on_wx_card(payload: dict[str, object]) -> None:
                weather_cards.append(payload)

            async def _on_topic_card(payload: dict[str, object]) -> None:
                topic_cards.append(payload)

            tools = {
                spec.name: spec
                for spec in build_web_lookup_tools(
                    on_weather_update=_on_wx,
                    on_weather_card=_on_wx_card,
                    on_topic_card=_on_topic_card,
                )
            }
            with patch("care_assistant.tools.web_lookup._fetch_weather", return_value=dict(sample)):
                wx_res = await tools["get_local_weather"].handler({"location": "Portland"})
            self.assertIn("47 degrees Fahrenheit", wx_res["spoken_summary"])
            self.assertEqual(len(weather_summaries), 1)
            self.assertEqual(len(weather_cards), 1)
            self.assertIn("weather_card", weather_cards[0])

            fake_topic = {"found": True, "title": "American robin", "summary": "A songbird.", "source": "wikipedia"}
            with patch("care_assistant.tools.web_lookup._fetch_topic_summary", return_value=fake_topic):
                await tools["lookup_web_topic"].handler({"topic": "American robin"})
            self.assertEqual(len(topic_cards), 1)
            self.assertEqual(topic_cards[0]["web_card"]["title"], "American robin")

        asyncio.run(_scenario())

    def test_assessment_protocols_surface_when_to_use_routing(self) -> None:
        async def _scenario() -> None:
            protocols = load_assessment_protocols(Path("assessments"))
            with tempfile.TemporaryDirectory() as tmpdir:
                store = SQLiteMemoryStore(Path(tmpdir) / "memory.db")
                store.initialize()
                tools = {
                    spec.name: spec
                    for spec in build_assessment_tools(
                        protocols,
                        store,
                        get_active_session_id=lambda: "sess-1",
                        get_session_turns=list,
                    )
                }
                listing = await tools["list_assessment_protocols"].handler({})
                by_id = {p["protocol_id"]: p for p in listing["protocols"]}
                self.assertIn("cvlt_style_v1", listing["note"])
                self.assertIn("memory test", by_id["cvlt_style_v1"]["when_to_use"].lower())
                self.assertIn("story exercise", by_id["story_retell_exercise_v1"]["when_to_use"].lower())
                self.assertIn("not for general", by_id["story_retell_exercise_v1"]["when_to_use"].lower())

        asyncio.run(_scenario())

    def test_whole_turn_buffer_and_sanitizer_clean_tts_text(self) -> None:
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
            await buf.process_frame(_FakeLLMTextFrame("It is 47 F ☀️"), "down")
            await buf.process_frame(_FakeLLMEnd(), "down")
            emitted = [f.text for f, _d in buf.pushed if isinstance(f, _FakeTextFrame)]
            self.assertEqual(emitted, ["It is 47 degrees Fahrenheit"])

            sanitizer = _build_speech_text_sanitizer(mods)
            assert sanitizer is not None
            await sanitizer.process_frame(_FakeLLMTextFrame("Wind is 12 mph 🌬️"), "down")
            await sanitizer.process_frame(_FakeTTSSpeakFrame("apple"), "down")
            self.assertEqual(sanitizer.pushed[0][0].text, "Wind is 12 miles per hour")
            self.assertIsInstance(sanitizer.pushed[1][0], _FakeTTSSpeakFrame)

        asyncio.run(_scenario())

    def test_cascaded_text_processors_feed_streaming_transcript_without_double_recording(self) -> None:
        async def _scenario() -> None:
            turns: list[str] = []

            async def _on_transcript(turn) -> None:  # type: ignore[no-untyped-def]
                turns.append(turn.text)

            tracker = TranscriptAndAudioTracker("s-cascade", on_transcript=_on_transcript)
            llm_mods = {
                "FrameProcessor": _FakeFrameProcessor,
                "TextFrame": _FakeTextFrame,
                "LLMTextFrameTypes": (_FakeLLMTextFrame, _FakeTextFrame),
                "LLMResponseStartFrameTypes": (_FakeLLMStart,),
                "LLMResponseEndFrameTypes": (_FakeLLMEnd,),
                "EndFrameTypes": (),
                "CancelFrameTypes": (),
                "TTSSpeakFrame": _FakeTTSSpeakFrame,
            }
            sanitizer = _build_speech_text_sanitizer(llm_mods, tracker=tracker)
            assert sanitizer is not None
            # Token-level LLM chunks carry their own leading spaces; every chunk is recorded.
            await sanitizer.process_frame(_FakeLLMTextFrame(" I"), "down")
            await sanitizer.process_frame(_FakeLLMTextFrame(" am"), "down")
            await sanitizer.process_frame(_FakeLLMTextFrame(" here"), "down")
            self.assertEqual(turns[-1], "I am here")

            # TTS re-emits the same sentence as TTSTextFrame; with record_text_frames=False
            # the observer must not append it a second time.
            obs_mods = {
                "FrameProcessor": _FakeFrameProcessor,
                "OutputAudioFrameTypes": (_FakeOutputAudio,),
                "TranscriptionFrameTypes": (_FakeTranscriptionFrame,),
                "AssistantTextFrameTypes": (_FakeTTSTextFrame,),
                "BotSpeakingFrameTypes": (),
                "LLMResponseStartFrameTypes": (),
                "TurnEndFrameTypes": (),
                "LLMResponseEndFrameTypes": (),
                "ErrorFrameTypes": (),
            }
            observer = _build_output_observer(
                obs_mods,
                tracker=tracker,
                audio_gate=HalfDuplexAudioGate(),
                record_text_frames=False,
            )
            await observer.process_frame(_FakeTTSTextFrame("I am here"), "down")
            await tracker.flush_assistant_turn()
            self.assertEqual(turns[-1], "I am here")
            self.assertEqual(turns.count("I am here"), 2)  # one streaming + one finalized

        asyncio.run(_scenario())


    def test_each_new_chat_builds_a_fresh_llm_context(self) -> None:
        """A new chat must start a fresh LLM chat, not continue the old context."""

        class _FakeContext:
            def __init__(self, messages=None, tools=None) -> None:  # type: ignore[no-untyped-def]
                self.messages = list(messages or [])
                self.tools = tools

        class _FakePair:
            def __init__(self, context: object) -> None:
                self.context = context

            def user(self) -> object:
                return object()

            def assistant(self) -> object:
                return object()

        mods = {"LLMContext": _FakeContext, "LLMContextAggregatorPair": _FakePair}

        _user1, _assistant1, context1 = _build_context_aggregators(
            mods, llm=object(), system_prompt="system prompt", tools=()
        )
        _user2, _assistant2, context2 = _build_context_aggregators(
            mods, llm=object(), system_prompt="system prompt", tools=()
        )

        # Each session gets its own context object: no turn history leaks across chats.
        self.assertIsNotNone(context1)
        self.assertIsNotNone(context2)
        self.assertIsNot(context1, context2)
        self.assertEqual(context1.messages, [{"role": "system", "content": "system prompt"}])
        self.assertEqual(context2.messages, [{"role": "system", "content": "system prompt"}])

        # Accumulating a turn in one chat never shows up in the next one.
        context1.messages.append({"role": "user", "content": "hello"})
        self.assertEqual(len(context2.messages), 1)

    def test_filler_processor_triggers_on_tool_call_start(self) -> None:
        async def _scenario() -> None:
            now = {"t": 5.0}
            bank = FillerAudioBank.prerender(
                ("One sec.", "Got it."),
                voice_obj=object(),
                synthesizer=lambda _v, phrase: (
                    phrase.encode("utf-8").ljust(32, b"\x00"),
                    DEFAULT_PIPER_SAMPLE_RATE,
                ),
            )
            tracker = TranscriptAndAudioTracker("sess-tool-filler")
            mods = {
                "FrameProcessor": _FakeFrameProcessor,
                "OutputAudioRawFrame": _FakeOutputAudio,
                "OutputAudioFrameTypes": (_FakeOutputAudio,),
                "UserStartedSpeakingFrameTypes": (_FakeUserStarted,),
                "UserStoppedSpeakingFrameTypes": (_FakeUserStopped,),
                "ToolCallStartFrameTypes": (_FakeToolCallStarted,),
            }
            proc = _build_filler_processor(
                mods,
                filler_bank=bank,
                tracker=tracker,
                is_suppressed=lambda: False,
                min_interval_s=1.5,
                min_reply_gap_s=0.5,
                clock=lambda: now["t"],
            )
            assert proc is not None

            # Tool call fires directly -> emits a filler clip.
            await proc.process_frame(_FakeToolCallStarted(), "down")
            audio_frames = [f for f, _d in proc.pushed if isinstance(f, _FakeOutputAudio)]
            self.assertEqual(len(audio_frames), 1)

            # Second tool call within min_interval_s is suppressed.
            now["t"] = 5.4
            await proc.process_frame(_FakeToolCallStarted(), "down")
            audio_frames = [f for f, _d in proc.pushed if isinstance(f, _FakeOutputAudio)]
            self.assertEqual(len(audio_frames), 1)

            # After min_interval_s elapses, a slow follow-up tool call can acknowledge again.
            now["t"] = 7.5
            await proc.process_frame(_FakeToolCallStarted(), "down")
            audio_frames = [f for f, _d in proc.pushed if isinstance(f, _FakeOutputAudio)]
            self.assertEqual(len(audio_frames), 2)

        asyncio.run(_scenario())

    def test_tool_status_cues_cover_new_home_commands(self) -> None:
        self.assertIn("home", get_tool_status_cue("go_home").lower())
        self.assertIn("music", get_tool_status_cue("play_music").lower())
        self.assertIn("video", get_tool_status_cue("show_videos").lower())
        self.assertIn("good one", get_tool_status_cue("tell_joke").lower())
        self.assertIn("timer", get_tool_status_cue("set_timer").lower())


if __name__ == "__main__":
    unittest.main()

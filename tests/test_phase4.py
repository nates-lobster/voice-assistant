"""Phase 4 (sensor triggers) & Phase 4A (wakeword + mic handoff) unit tests (stdlib only)."""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path

from care_assistant.core.config import ConfigError, load_settings
from care_assistant.core.events import SessionEvent, SessionEventType, TranscriptTurn
from care_assistant.core.orchestrator import SessionOrchestrator
from care_assistant.display.terminal import NoOpDisplayAdapter
from care_assistant.memory.tools import LiveToolSpec
from care_assistant.triggers.composite import CompositeTriggerAdapter
from care_assistant.triggers.sensor import SensorTriggerAdapter
from care_assistant.triggers.wakeword import WakeWordTriggerAdapter
from care_assistant.voice.observer import TranscriptAndAudioTracker


class _FakeSensorBackend:
    def __init__(self) -> None:
        self.started = False
        self.stopped = False
        self.on_motion = None
        self.on_clear = None

    def start(self, on_motion, on_clear) -> None:  # type: ignore[no-untyped-def]
        self.started = True
        self.on_motion = on_motion
        self.on_clear = on_clear

    def stop(self) -> None:
        self.stopped = True


class _FakeAudioSource:
    def __init__(self, frames: list[bytes]) -> None:
        self._frames = list(frames)
        self.open_count = 0
        self.close_count = 0
        self.is_open = False

    def open(self) -> None:
        self.is_open = True
        self.open_count += 1

    def read(self, num_samples: int) -> bytes:
        del num_samples
        if self._frames:
            return self._frames.pop(0)
        return b"\x00\x00" * 160

    def close(self) -> None:
        self.is_open = False
        self.close_count += 1


class _FakeWakeWordEngine:
    def __init__(self, scores: list[float], model_name: str = "test_wake") -> None:
        self._scores = list(scores)
        self._model_name = model_name
        self.reset_count = 0

    @property
    def model_name(self) -> str:
        return self._model_name

    def detect(self, pcm16_frame: bytes) -> float:
        del pcm16_frame
        if self._scores:
            return self._scores.pop(0)
        return 0.0

    def reset(self) -> None:
        self.reset_count += 1


class _OrderRecordingVoice:
    def __init__(self, log: list[str], *, fail_start: bool = False) -> None:
        self.log = log
        self.fail_start = fail_start

    async def start(self, session_id: str, system_prompt: str, tools=()) -> None:  # type: ignore[no-untyped-def]
        del session_id, system_prompt, tools
        self.log.append("voice.start")
        if self.fail_start:
            raise RuntimeError("mic busy")

    async def set_paused(self, paused: bool) -> None:
        self.log.append(f"voice.pause:{paused}")

    async def stop(self) -> None:
        self.log.append("voice.stop")


class _OrderRecordingTrigger:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def start(self, emit) -> None:  # type: ignore[no-untyped-def]
        del emit
        self.log.append("trigger.start")

    async def pause(self) -> None:
        self.log.append("trigger.pause")

    async def resume(self) -> None:
        self.log.append("trigger.resume")

    async def stop(self) -> None:
        self.log.append("trigger.stop")


class Phase4And4ATests(unittest.TestCase):
    def test_sensor_trigger_debounces_cooldown_and_absence(self) -> None:
        async def _scenario() -> None:
            now = 0.0
            backend = _FakeSensorBackend()
            events: list[SessionEvent] = []
            adapter = SensorTriggerAdapter(
                sensor_type="pir",
                gpio_pin=17,
                cooldown_s=10.0,
                end_after_absence_s=0.05,
                backend=backend,
                clock=lambda: now,
            )

            async def _emit(event: SessionEvent) -> None:
                events.append(event)

            await adapter.start(_emit)
            self.assertTrue(backend.started)

            # First motion emits START_SESSION.
            assert backend.on_motion is not None
            backend.on_motion()
            await asyncio.sleep(0.01)
            self.assertEqual([e.event_type for e in events], [SessionEventType.START_SESSION])
            self.assertEqual(events[0].source, "sensor_pir")

            # Motion inside cooldown is ignored.
            now = 5.0
            backend.on_motion()
            await asyncio.sleep(0.01)
            self.assertEqual(len(events), 1)

            # Motion after cooldown triggers again.
            now = 12.0
            backend.on_motion()
            await asyncio.sleep(0.01)
            self.assertEqual(len(events), 2)

            # Absence timer emits END_SESSION.
            assert backend.on_clear is not None
            backend.on_clear()
            await asyncio.sleep(0.1)
            self.assertEqual(events[-1].event_type, SessionEventType.END_SESSION)
            self.assertEqual(events[-1].source, "sensor_pir_absence")

            await adapter.stop()
            self.assertTrue(backend.stopped)

        asyncio.run(_scenario())

    def test_wakeword_trigger_cooldown_and_mic_release(self) -> None:
        async def _scenario() -> None:
            now = 0.0
            source = _FakeAudioSource([b"\x01\x00" * 160 for _ in range(10)])
            engine = _FakeWakeWordEngine([0.1, 0.85, 0.9, 0.9])
            events: list[SessionEvent] = []
            adapter = WakeWordTriggerAdapter(
                engine=engine,
                audio_source=source,
                threshold=0.5,
                cooldown_s=5.0,
                clock=lambda: now,
            )

            async def _emit(event: SessionEvent) -> None:
                events.append(event)

            await adapter.start(_emit)
            self.assertTrue(source.is_open)
            await asyncio.sleep(0.08)

            # Only one START_SESSION despite back-to-back high scores (cooldown debounced).
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].source, "wakeword:test_wake")
            self.assertGreaterEqual(engine.reset_count, 1)

            # Pause closes mic completely.
            await adapter.pause()
            self.assertFalse(source.is_open)
            self.assertFalse(adapter.is_mic_open)
            self.assertEqual(source.close_count, 1)

            # Resume re-opens mic.
            await adapter.resume()
            self.assertTrue(source.is_open)
            self.assertEqual(source.open_count, 2)

            await adapter.stop()
            self.assertFalse(source.is_open)

        asyncio.run(_scenario())

    def test_orchestrator_pauses_trigger_before_voice_start_and_resumes_after_stop(self) -> None:
        async def _scenario() -> None:
            log: list[str] = []
            settings = load_settings(
                environ={"PROMPTS_DIR": str(Path("prompts")), "ENABLE_MEMORY": "false"}
            )
            trigger = _OrderRecordingTrigger(log)
            voice = _OrderRecordingVoice(log)
            orch = SessionOrchestrator(
                settings,
                trigger=trigger,
                display=NoOpDisplayAdapter(),
                voice=voice,
            )
            await orch.handle_event(SessionEvent(SessionEventType.START_SESSION, source="wakeword"))
            await orch.handle_event(SessionEvent(SessionEventType.END_SESSION, source="terminal"))
            self.assertEqual(
                log,
                ["trigger.pause", "voice.start", "voice.stop", "trigger.resume"],
            )

        asyncio.run(_scenario())


    def test_orchestrator_merges_streamed_user_turn_chunks_into_one_entry(self) -> None:
        async def _scenario() -> None:
            settings = load_settings(
                environ={"PROMPTS_DIR": str(Path("prompts")), "ENABLE_MEMORY": "false"}
            )
            orch = SessionOrchestrator(
                settings,
                trigger=_OrderRecordingTrigger([]),
                display=NoOpDisplayAdapter(),
                voice=_OrderRecordingVoice([]),
            )
            # Word-sized user chunks of one utterance share a turn id.
            for chunk in ["Hi", "Hi how", "Hi how are you"]:
                await orch.handle_transcript(
                    TranscriptTurn(
                        session_id="s1",
                        role="user",
                        text=chunk,
                        metadata={"streaming": True, "turn_id": "user-1"},
                    )
                )
            await orch.handle_transcript(
                TranscriptTurn(
                    session_id="s1",
                    role="user",
                    text="Hi how are you",
                    metadata={"streaming": False, "turn_id": "user-1"},
                )
            )
            await orch.handle_transcript(
                TranscriptTurn(
                    session_id="s1",
                    role="assistant",
                    text="I am well",
                    metadata={"streaming": False, "turn_id": "assistant-2"},
                )
            )
            self.assertEqual(
                [(t.role, t.text, bool(t.metadata.get("streaming"))) for t in orch._turns],
                [
                    ("user", "Hi how are you", False),
                    ("assistant", "I am well", False),
                ],
            )

            # A brand new user utterance with a fresh turn id is its own turn.
            await orch.handle_transcript(
                TranscriptTurn(
                    session_id="s1",
                    role="user",
                    text="Yes",
                    metadata={"streaming": True, "turn_id": "user-3"},
                )
            )
            self.assertEqual(len(orch._turns), 3)
            self.assertEqual(orch._turns[-1].text, "Yes")

        asyncio.run(_scenario())


    def test_orchestrator_prompt_includes_the_live_tool_catalog(self) -> None:
        async def _scenario() -> None:
            captured: dict[str, object] = {}

            class _CapturingVoice(_OrderRecordingVoice):
                async def start(self, session_id: str, system_prompt: str, tools=()) -> None:  # type: ignore[no-untyped-def]
                    captured["prompt"] = system_prompt
                    captured["tools"] = tuple(tools)
                    self.log.append("voice.start")

            tool = LiveToolSpec(
                name="show_gallery",
                description="Open saved family photos.",
                properties={},
                required=(),
                handler=lambda args: asyncio.sleep(0, result={"ok": True}),  # type: ignore[arg-type]
            )
            settings = load_settings(
                environ={"PROMPTS_DIR": str(Path("prompts")), "ENABLE_MEMORY": "false"}
            )
            orch = SessionOrchestrator(
                settings,
                trigger=_OrderRecordingTrigger([]),
                display=NoOpDisplayAdapter(),
                voice=_CapturingVoice([]),
                tools=(tool,),
            )
            await orch.handle_event(SessionEvent(SessionEventType.START_SESSION, source="wakeword"))

            prompt = str(captured["prompt"])
            # The prompt advertises exactly the registered tools, so the model has
            # no reason to invent a name the provider would reject.
            self.assertIn("## Available tools", prompt)
            self.assertIn("`show_gallery` — Open saved family photos.", prompt)
            self.assertIn("never invent a tool name", prompt)
            self.assertEqual(captured["tools"], (tool,))

        asyncio.run(_scenario())

    def test_orchestrator_resumes_trigger_if_voice_start_fails(self) -> None:
        async def _scenario() -> None:
            log: list[str] = []
            settings = load_settings(
                environ={"PROMPTS_DIR": str(Path("prompts")), "ENABLE_MEMORY": "false"}
            )
            orch = SessionOrchestrator(
                settings,
                trigger=_OrderRecordingTrigger(log),
                display=NoOpDisplayAdapter(),
                voice=_OrderRecordingVoice(log, fail_start=True),
            )
            await orch.handle_event(SessionEvent(SessionEventType.START_SESSION, source="wakeword"))
            self.assertEqual(log, ["trigger.pause", "voice.start", "trigger.resume"])

        asyncio.run(_scenario())

    def test_composite_trigger_forwards_pause_and_resume(self) -> None:
        async def _scenario() -> None:
            log: list[str] = []
            comp = CompositeTriggerAdapter([_OrderRecordingTrigger(log)])

            async def _emit(_event: SessionEvent) -> None:
                return None

            await comp.start(_emit)
            await comp.pause()
            await comp.resume()
            await comp.stop()
            self.assertEqual(
                log,
                ["trigger.start", "trigger.pause", "trigger.resume", "trigger.stop"],
            )

        asyncio.run(_scenario())

    def test_config_validates_phase4_and_4a_flags(self) -> None:
        with self.assertRaises(ConfigError):
            load_settings(environ={"ENABLE_SENSOR_TRIGGER": "true", "SENSOR_TYPE": ""})
        with self.assertRaises(ConfigError):
            load_settings(environ={"WAKEWORD_THRESHOLD": "1.5"})
        settings = load_settings(
            environ={
                "ENABLE_SENSOR_TRIGGER": "true",
                "SENSOR_TYPE": "ultrasonic",
                "SENSOR_GPIO_PIN": "23",
                "SENSOR_ECHO_PIN": "24",
                "ENABLE_WAKEWORD": "true",
                "WAKEWORD_MODEL": "hey_jarvis",
                "WAKEWORD_THRESHOLD": "0.6",
            }
        )
        self.assertTrue(settings.features.enable_sensor_trigger)
        self.assertEqual(settings.sensor_type, "ultrasonic")
        self.assertTrue(settings.features.enable_wakeword)
        self.assertAlmostEqual(settings.wakeword_threshold, 0.6)

    def test_tracker_deduplicates_assistant_chunks_and_final_hook_and_allows_repeated_user_reply(self) -> None:
        async def _scenario() -> None:
            turns: list[tuple[str, str, bool]] = []

            async def _on_transcript(turn) -> None:  # type: ignore[no-untyped-def]
                turns.append((turn.role, turn.text, bool(turn.metadata.get("streaming"))))

            tracker = TranscriptAndAudioTracker("s-dedup", on_transcript=_on_transcript)
            await tracker.record_user_transcript("Yes")
            # Duplicate same-turn event from a second hook is ignored.
            await tracker.record_user_transcript("Yes")

            await tracker.record_output_audio(b"\x01\x00" * 160)
            # Duplicate consecutive chunks from parallel frame types are suppressed.
            await tracker.record_assistant_text("I hear that you ")
            await tracker.record_assistant_text("I hear that you ")
            await tracker.record_assistant_text("would like to add pizza.")
            # Streaming deltas are visible immediately; the duplicate never doubled the buffer.
            streamed = [t for t in turns if t[2] and t[0] == "assistant"]
            self.assertEqual(
                streamed,
                [
                    ("assistant", "I hear that you", True),
                    ("assistant", "I hear that you would like to add pizza.", True),
                ],
            )
            await tracker.flush_assistant_turn()
            # Secondary aggregator turn-stopped hook carrying same text is ignored.
            await tracker.record_assistant_turn_final("I hear that you would like to add pizza.")

            # In the next turn, saying "Yes" again IS recorded (as a fresh streaming turn).
            await tracker.record_user_transcript("Yes")
            self.assertEqual(turns[-1], ("user", "Yes", True))
            await tracker.flush_user_turn()

            finalized = [(role, text) for role, text, streaming in turns if not streaming]
            self.assertEqual(
                finalized,
                [
                    ("user", "Yes"),
                    ("assistant", "I hear that you would like to add pizza."),
                    ("user", "Yes"),
                ],
            )

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()

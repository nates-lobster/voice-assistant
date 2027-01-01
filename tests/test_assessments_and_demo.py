"""Unit tests for memory candidates (delusion-safe review), generic assessments, and demo mode."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from care_assistant.assessments.analyzer import LocalAssessmentRubricAnalyzer
from care_assistant.assessments.registry import load_assessment_protocols
from care_assistant.assessments.tools import build_assessment_tools
from care_assistant.core.config import load_settings
from care_assistant.core.entrypoint import _create_orchestrator
from care_assistant.core.events import SessionEvent, SessionEventType, SessionState, TranscriptTurn
from care_assistant.core.orchestrator import SessionOrchestrator
from care_assistant.display.terminal import NoOpDisplayAdapter
from care_assistant.memory.sqlite_store import SQLiteMemoryStore
from care_assistant.memory.tools import build_memory_tools
from care_assistant.triggers.wakeword import WakeWordTriggerAdapter
from care_assistant.voice.mock import MockVoiceSessionAdapter


class _NoOpTrigger:
    def __init__(self) -> None:
        self.paused = 0
        self.resumed = 0

    async def start(self, emit) -> None:  # type: ignore[no-untyped-def]
        return None

    async def pause(self) -> None:
        self.paused += 1

    async def resume(self) -> None:
        self.resumed += 1

    async def stop(self) -> None:
        return None


class AssessmentsAndDemoTests(unittest.TestCase):
    def test_memory_candidates_and_caregiver_review_protect_verified_facts(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
                store.initialize()
                store.upsert_patient_fact("favorite_food", "preferences", "Oatmeal")

                tools = {
                    t.name: t
                    for t in build_memory_tools(
                        store,
                        get_active_session_id=lambda: None,
                        include_checkins=False,
                    )
                }

                # Queue a preference AND an unverified belief (possible delusion).
                res1 = await tools["propose_memory_candidate"].handler(
                    {
                        "proposed_key": "favorite_food",
                        "category": "preference",
                        "proposed_value": "Pizza",
                        "confidence": "unverified",
                    }
                )
                res2 = await tools["propose_memory_candidate"].handler(
                    {
                        "proposed_key": "belief_visiting_dog",
                        "category": "unverified_belief",
                        "proposed_value": "Expects childhood dog Rex to arrive tonight",
                        "confidence": "needs_context",
                        "speaker_context": "Mentioned twice cheerfully.",
                    }
                )
                self.assertTrue(res1["queued"])
                self.assertTrue(res2["queued"])
                # Verified fact MUST remain unchanged before caregiver review.
                self.assertEqual(store.get_patient_fact("favorite_food"), "Oatmeal")

                # Live model can still read unverified notes cautiously.
                notes = await tools["list_unverified_notes"].handler({})
                self.assertEqual(notes["count"], 2)

                # Caregiver contextualizes the belief WITHOUT promoting it to patient_facts.
                store.review_memory_candidate(
                    res2["candidate_id"],
                    "contextualized",
                    caregiver_note="Validate warmly; Rex passed away years ago.",
                    promote_to_fact=False,
                )
                self.assertIsNone(store.get_patient_fact("belief_visiting_dog"))

                # Caregiver approves & promotes the food preference.
                store.review_memory_candidate(
                    res1["candidate_id"],
                    "approved",
                    caregiver_note="Confirmed by daughter",
                    promote_to_fact=True,
                )
                self.assertEqual(store.get_patient_fact("favorite_food"), "Pizza")

        asyncio.run(_scenario())

    def test_generic_assessment_delivery_separates_rubric_and_scores_post_session(self) -> None:
        async def _scenario() -> None:
            protocols = load_assessment_protocols(Path("assessments"))
            self.assertIn("word_recall_template_v1", protocols)
            protocol = protocols["word_recall_template_v1"]

            # Live payload MUST omit scoring rubric.
            live_payload = protocol.to_live_payload()
            self.assertNotIn("rubric", live_payload)
            self.assertIn("rubric", protocol.to_scoring_payload())

            with tempfile.TemporaryDirectory() as tmp:
                store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
                store.initialize()
                settings = load_settings(
                    environ={
                        "ENABLE_MEMORY": "true",
                        "ENABLE_ASSESSMENTS": "true",
                        "ENABLE_POST_SESSION_ANALYSIS": "false",
                    }
                )
                trigger = _NoOpTrigger()
                orch = SessionOrchestrator(
                    settings,
                    trigger=trigger,
                    display=NoOpDisplayAdapter(),
                    voice=MockVoiceSessionAdapter(),
                    memory=store,
                    assessment_protocols=protocols,
                    assessment_analyzer=LocalAssessmentRubricAnalyzer(),
                )
                tools = {
                    t.name: t
                    for t in build_assessment_tools(
                        protocols,
                        store,
                        get_active_session_id=lambda: orch.active_session_id,
                        get_session_turns=orch.get_session_turns,
                    )
                }

                await orch.handle_event(
                    SessionEvent(SessionEventType.START_SESSION, source="wakeword:hey_jarvis")
                )
                assert orch.active_session_id is not None

                started = await tools["start_assessment_run"].handler(
                    {"protocol_id": "word_recall_template_v1"}
                )
                self.assertTrue(started["started"])
                self.assertNotIn("rubric", started["protocol"])

                await orch.handle_transcript(
                    TranscriptTurn(
                        session_id=orch.active_session_id,
                        role="user",
                        text="I remember apple and garden, and maybe river.",
                    )
                )
                finished = await tools["finish_assessment_run"].handler(
                    {"run_id": started["run_id"], "status": "completed"}
                )
                self.assertTrue(finished["saved"])
                self.assertEqual(finished["captured_turns"], 1)

                # Before session end, no score row exists yet.
                self.assertEqual(store.list_assessment_scores(), [])

                # Ending session triggers post-session rubric scoring strictly after voice.stop().
                await orch.handle_event(
                    SessionEvent(SessionEventType.END_SESSION, source="voice:speaker_goodbye")
                )
                scores = store.list_assessment_scores(protocol_id="word_recall_template_v1")
                self.assertEqual(len(scores), 1)
                self.assertEqual(scores[0]["metrics"]["immediate_free_recall_count"], 3)
                self.assertIn("non-diagnostic", scores[0]["summary_text"].lower())

        asyncio.run(_scenario())

    def test_demo_idle_timeout_auto_ends_and_resumes_wakeword(self) -> None:
        async def _scenario() -> None:
            settings = load_settings(
                environ={"ENABLE_MEMORY": "false", "DEMO_MODE": "true", "ENABLE_WAKEWORD": "true"}
            )
            trigger = _NoOpTrigger()
            orch = SessionOrchestrator(
                settings,
                trigger=trigger,
                display=NoOpDisplayAdapter(),
                voice=MockVoiceSessionAdapter(),
                idle_timeout_s=0.05,
            )
            await orch.handle_event(
                SessionEvent(SessionEventType.START_SESSION, source="wakeword:hey_jarvis")
            )
            self.assertIsNotNone(orch.active_session_id)
            self.assertEqual(trigger.paused, 1)

            await asyncio.sleep(0.15)
            self.assertIsNone(orch.active_session_id)
            self.assertEqual(trigger.resumed, 1)

        asyncio.run(_scenario())

    def test_schedule_end_session_waits_for_speech_end_and_stays_alive(self) -> None:
        async def _scenario() -> None:
            events: list[str] = []
            release_speech = asyncio.Event()

            class _SpeechWaitingVoice:
                async def start(self, session_id: str, system_prompt: str, tools=()) -> None:  # type: ignore[no-untyped-def]
                    del session_id, system_prompt, tools
                    events.append("voice.start")

                async def set_paused(self, paused: bool) -> None:
                    events.append(f"voice.pause:{paused}")

                async def wait_for_speech_end(self) -> None:
                    events.append("voice.wait_start")
                    await release_speech.wait()
                    events.append("voice.wait_done")

                async def stop(self) -> None:
                    events.append("voice.stop")

            class _RecordingTrigger(_NoOpTrigger):
                async def resume(self) -> None:
                    await super().resume()
                    events.append("trigger.resume")

            settings = load_settings(
                environ={"ENABLE_MEMORY": "false", "DEMO_MODE": "true", "ENABLE_WAKEWORD": "true"}
            )
            trigger = _RecordingTrigger()
            orch = SessionOrchestrator(
                settings,
                trigger=trigger,
                display=NoOpDisplayAdapter(),
                voice=_SpeechWaitingVoice(),
            )
            await orch.handle_event(
                SessionEvent(SessionEventType.START_SESSION, source="wakeword:hey_jarvis")
            )
            # Calling twice must only schedule one pending teardown task.
            orch.schedule_end_session("voice:speaker_goodbye")
            orch.schedule_end_session("voice:speaker_goodbye")
            await asyncio.sleep(0.02)
            # Must NOT stop while assistant is still speaking its goodbye.
            self.assertIsNotNone(orch.active_session_id)
            self.assertEqual(events, ["voice.start", "voice.wait_start"])

            release_speech.set()
            await asyncio.sleep(0.05)

            self.assertIsNone(orch.active_session_id)
            self.assertEqual(orch.state, SessionState.IDLE)
            self.assertFalse(orch._stop_event.is_set())
            self.assertEqual(trigger.resumed, 1)
            self.assertEqual(
                events,
                ["voice.start", "voice.wait_start", "voice.wait_done", "voice.stop", "trigger.resume"],
            )

        asyncio.run(_scenario())

    def test_wakeword_resume_retries_transient_mic_busy_error(self) -> None:
        async def _scenario() -> None:
            class _FlakySource:
                def __init__(self) -> None:
                    self.attempts = 0
                    self.is_open = False

                def open(self) -> None:
                    self.attempts += 1
                    if self.attempts == 2:
                        raise OSError("Device unavailable")
                    self.is_open = True

                def read(self, num_samples: int) -> bytes:
                    del num_samples
                    return b"\x00\x00" * 160

                def close(self) -> None:
                    self.is_open = False

            class _SilentEngine:
                model_name = "test_wake"

                def detect(self, pcm16_frame: bytes) -> float:
                    del pcm16_frame
                    return 0.0

                def reset(self) -> None:
                    return None

            source = _FlakySource()
            adapter = WakeWordTriggerAdapter(
                engine=_SilentEngine(),
                audio_source=source,
                release_delay_ms=0,
            )

            async def _emit(_event: SessionEvent) -> None:
                return None

            await adapter.start(_emit)
            self.assertTrue(source.is_open)
            await adapter.pause()
            self.assertFalse(source.is_open)

            await adapter.resume()
            self.assertTrue(source.is_open)
            self.assertTrue(adapter.is_mic_open)
            self.assertEqual(source.attempts, 3)

            await adapter.stop()

        asyncio.run(_scenario())

    def test_create_orchestrator_with_demo_web_and_assessments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "assistant.db"
            settings = load_settings(
                env_file=None,
                environ={
                    "APP_NAME": "care-assistant",
                    "SQLITE_DB_PATH": str(db_path),
                    "DEMO_MODE": "true",
                    "ENABLE_MEMORY": "true",
                    "ENABLE_ASSESSMENTS": "true",
                    "ENABLE_WEB_DISPLAY": "true",
                    "ENABLE_SCHEDULER": "true",
                    "VOICE_PIPELINE_MODE": "unified",
                },
            )
            orch = _create_orchestrator(settings, dry_run=True)
            self.assertIsNotNone(orch)
            self.assertIsNotNone(orch.tool_factory)
            tools = orch.tool_factory("caretaker")
            tool_names = {t.name for t in tools}
            self.assertIn("start_assessment_run", tool_names)
            self.assertIn("end_conversation", tool_names)
            self.assertIn("present_screen_choices", tool_names)
            self.assertIn("get_patient_fact", tool_names)


if __name__ == "__main__":
    unittest.main()

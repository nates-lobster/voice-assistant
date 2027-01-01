"""Tests for v7 features: centralized .env secrets, Care Tiers, Dynamic Review Containers,
CVLT manual Continue gate & expanded scoring, Daily Calendar/Check-Ins, and Helper Checklists.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import unittest
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from care_assistant.analysis.post_session import LocalTranscriptSummaryAnalyzer
from care_assistant.assessments.cvlt_scorer import score_cvlt_run
from care_assistant.assessments.registry import load_assessment_protocols
from care_assistant.core.config import ConfigError, FeatureFlags, Settings, load_settings
from care_assistant.core.events import SessionEvent, SessionEventType, TranscriptTurn
from care_assistant.core.orchestrator import SessionOrchestrator
from care_assistant.core.prompts import load_system_prompt
from care_assistant.display.terminal import NoOpDisplayAdapter
from care_assistant.display.web import WebBridgeState
from care_assistant.memory.sqlite_store import SCHEMA_VERSION, SQLiteMemoryStore
from care_assistant.scheduler.adaptive import AdaptiveSchedulePlanner
from care_assistant.triggers.base import TriggerAdapter
from care_assistant.voice.pipecat_cascaded import _build_assessment_hold_gate
from care_assistant.web.server import LocalWebBridgeServer


def _http_json(url: str, *, method: str = "GET", payload: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=5) as resp:
        raw = resp.read().decode("utf-8")
        return int(resp.status), json.loads(raw) if raw else {}


class _StubTrigger(TriggerAdapter):
    async def start(self, emit) -> None:  # type: ignore[no-untyped-def]
        del emit

    async def stop(self) -> None:
        return None


class _MockHoldVoiceAdapter:
    def __init__(self) -> None:
        self.held_states: list[bool] = []
        self.released_prompts: list[str] = []
        self.last_system_prompt: str = ""

    async def start(self, session_id: str, system_prompt: str, tools=()) -> None:  # type: ignore[no-untyped-def]
        del session_id, tools
        self.last_system_prompt = system_prompt

    async def set_paused(self, paused: bool) -> None:
        del paused

    async def stop(self) -> None:
        return None

    def set_assessment_hold(self, held: bool) -> None:
        self.held_states.append(bool(held))

    async def release_assessment_turn(self, prompt_text: str) -> None:
        self.released_prompts.append(prompt_text)


class EnvSecretsAndTierConfigTests(unittest.TestCase):
    def test_central_secrets_var_expansion_and_tier_validation(self) -> None:
        env = {
            "GEMINI_API_KEY": "gem-top-secret",
            "GOOGLE_API_KEY": "${GEMINI_API_KEY}",
            "GROQ_API_KEY": "groq-top-secret",
            "ANTHROPIC_API_KEY": "ant-top-secret",
            "AWS_ACCESS_KEY_ID": "AKIA_TEST",
            "AWS_SECRET_ACCESS_KEY": "aws-secret-test",
            "CARE_TIER": "coach",
            "VOICE_PIPELINE_MODE": "segmented",
            "STT_PROVIDER": "groq",
            "STT_API_KEY": "${GROQ_API_KEY}",
            "CASCADE_LLM_PROVIDER": "groq",
            "CASCADE_LLM_API_KEY": "${GROQ_API_KEY}",
            "TTS_PROVIDER": "polly",
            "TTS_API_KEY": "${AWS_ACCESS_KEY_ID}",
            "POST_SESSION_PROVIDER": "anthropic",
            "POST_SESSION_API_KEY": "${ANTHROPIC_API_KEY}",
        }
        settings = load_settings(env_file=None, environ=env)
        self.assertEqual(settings.care_tier, "coach")
        self.assertEqual(settings.gemini_api_key, "gem-top-secret")
        self.assertEqual(settings.resolve_stt_api_key(), "groq-top-secret")
        self.assertEqual(settings.resolve_cascade_llm_api_key(), "groq-top-secret")
        self.assertEqual(settings.resolve_tts_api_key(), "AKIA_TEST")
        self.assertEqual(settings.resolve_post_session_api_key(), "ant-top-secret")
        settings.validate_for_live_voice()

    def test_invalid_care_tier_raises_config_error(self) -> None:
        with self.assertRaises(ConfigError):
            load_settings(env_file=None, environ={"CARE_TIER": "enterprise"})

    def test_tier_markdown_prompts_inject_into_system_prompt(self) -> None:
        for tier, expected_marker in (
            ("coach", "Coach"),
            ("helper", "Helper"),
            ("caretaker", "Caretaker"),
        ):
            prompt = load_system_prompt(Path("prompts"), care_tier=tier)
            self.assertIn(expected_marker, prompt)
            self.assertIn("Safety", prompt)


class SQLiteV7MigrationAndCrudTests(unittest.TestCase):
    def test_v6_to_v7_migration_is_idempotent_and_preserves_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "assistant.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                INSERT INTO schema_meta (key, value) VALUES ('schema_version', '6');
                CREATE TABLE sessions (
                    session_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, ended_at TEXT,
                    trigger_source TEXT NOT NULL, model_name TEXT, prompt_version TEXT, status TEXT NOT NULL
                );
                INSERT INTO sessions VALUES ('s-prev', '2026-12-27T10:00:00Z', '2026-12-27T10:10:00Z', 'terminal', 'm', 'v1', 'completed');
                CREATE TABLE caregiver_review_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    kind TEXT NOT NULL,
                    urgency TEXT NOT NULL,
                    title TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    suggested_action TEXT NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    caregiver_note TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    reviewed_at TEXT
                );
                INSERT INTO caregiver_review_items (session_id, kind, urgency, title, detail, suggested_action, source, status, caregiver_note, created_at)
                VALUES ('s-prev', 'concern', 'medium', 'Existing row', 'Detail text', 'Check', 'post_session', 'pending', '', '2026-12-27T10:10:00Z');
                """
            )
            conn.commit()
            conn.close()

            store = SQLiteMemoryStore(db_path)
            store.initialize()
            store.initialize()  # idempotent second call
            self.assertEqual(store.get_schema_version(), SCHEMA_VERSION)

            items = store.list_review_items()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["title"], "Existing row")
            self.assertEqual(items[0]["custom_options"], [])
            self.assertEqual(items[0]["item_type"], "follow_up")

    def test_tiers_checkins_checklists_and_dynamic_review_actions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
            store.initialize()
            store.start_session("s1", "terminal", "mock", "v1")

            # Product tiers
            self.assertEqual(store.get_care_tier(), "caretaker")
            self.assertEqual(store.set_care_tier("helper"), "helper")
            self.assertEqual(store.get_care_tier(), "helper")

            # Scheduled check-ins & due prompt notes
            today = datetime.now(timezone.utc).date().isoformat()
            chk = store.add_scheduled_checkin(
                title="Hydration Reminder",
                scheduled_at=f"{today}T09:00:00+00:00",
                recurrence="routine_auto",
                prompt_note="Ask warmly if she had a glass of water.",
                category="instruction",
                priority="high",
            )
            self.assertGreater(chk["id"], 0)
            due = store.list_due_prompt_notes()
            self.assertEqual(len(due), 1)
            self.assertEqual(due[0]["category"], "instruction")
            freq = store.get_interaction_frequency(days=14)
            self.assertEqual(len(freq), 14)

            updated_chk = store.update_scheduled_checkin(chk["id"], status="completed")
            self.assertIsNotNone(updated_chk)
            assert updated_chk is not None
            self.assertEqual(updated_chk["status"], "completed")
            self.assertTrue(store.delete_scheduled_checkin(chk["id"]))

            # Helper checklists
            seeded = store.seed_default_checklists()
            self.assertGreaterEqual(len(seeded), 2)
            leaving = seeded[0]
            toggled = store.toggle_checklist_item(leaving["id"], item_id="keys", checked=True)
            self.assertIsNotNone(toggled)
            assert toggled is not None
            self.assertTrue(next(i["checked"] for i in toggled["items"] if i["id"] == "keys"))
            self.assertTrue(store.delete_checklist(leaving["id"]))

            # Dynamic review item actions: event_claim & observation_concern
            event_id = store.add_review_item(
                session_id="s1",
                kind="fact_review",
                item_type="event_claim",
                urgency="high",
                title="Cousins waiting on the porch",
                detail='Speaker said: "My cousins are waiting out on the porch for supper."',
                follow_up_question="Did cousins visit today?",
                custom_options=[
                    {"id": "halluc", "label": "Flag as Hallucination & Add Context", "status": "contextualized"}
                ],
                source="event_claim_review",
            )
            out_event = store.review_item_action(
                event_id,
                "contextualized",
                caregiver_note="Cousins live out of state; validate gently.",
                selected_option_label="Flag as Hallucination & Add Context",
            )
            self.assertEqual(out_event["status"], "contextualized")
            self.assertIsNotNone(out_event["candidate_id"])
            cands = store.list_memory_candidates(status="contextualized")
            self.assertEqual(cands[0]["category"], "unverified_belief")

            obs_id = store.add_review_item(
                session_id="s1",
                kind="concern",
                item_type="observation_concern",
                urgency="medium",
                title="Wasn't very talkative today",
                detail="Short answers during late conversation.",
                follow_up_question="They weren't very talkative today — is this normal?",
                source="assistant_concern",
            )
            out_obs = store.review_item_action(
                obs_id,
                "verified",
                fact_value="Naturally quiet in the evenings.",
                category="personality",
                selected_option_label="Normal — Usually Quiet",
            )
            self.assertTrue(out_obs["promoted"])
            facts = store.list_patient_facts(category="personality")
            self.assertEqual(len(facts), 1)
            self.assertEqual(facts[0]["fact_value"], "Naturally quiet in the evenings.")


class PostSessionDynamicReviewAndCvltTests(unittest.TestCase):
    def test_local_analyzer_separates_event_claims_and_quiet_observations(self) -> None:
        analyzer = LocalTranscriptSummaryAnalyzer()
        turns = [
            TranscriptTurn(session_id="s1", role="user", text="My cousins are waiting on the porch for supper."),
            TranscriptTurn(session_id="s1", role="assistant", text="Tell me about supper together."),
            TranscriptTurn(session_id="s1", role="user", text="Ok."),
            TranscriptTurn(session_id="s1", role="assistant", text="How was your afternoon?"),
            TranscriptTurn(session_id="s1", role="user", text="Fine."),
            TranscriptTurn(session_id="s1", role="assistant", text="What would you like next?"),
            TranscriptTurn(session_id="s1", role="user", text="Rest."),
        ]
        result = asyncio.run(analyzer.analyze("s1", turns, []))
        items = result["review_items"]
        types = {item["item_type"]: item for item in items}

        self.assertIn("event_claim", types)
        event_card = types["event_claim"]
        option_statuses = {opt["status"] for opt in event_card["custom_options"]}
        self.assertNotIn("rejected", option_statuses)
        self.assertIn("verified", option_statuses)
        self.assertIn("contextualized", option_statuses)

        self.assertIn("observation_concern", types)
        obs_card = types["observation_concern"]
        self.assertIn("talkative", obs_card["follow_up_question"].lower())
        self.assertGreaterEqual(len(obs_card["custom_options"]), 2)

    def test_cvlt_scorer_outputs_serial_clustering_consistency_and_phase_breakdown(self) -> None:
        protocols = load_assessment_protocols(Path("assessments"))
        cvlt = protocols["cvlt_style_v1"]
        run = {
            "run_id": "run-test-cvlt",
            "phase_log": [
                {
                    "phase_id": "trial_1",
                    "turns": [{"role": "user", "text": "kettle flute maple drizzle"}],
                },
                {
                    "phase_id": "trial_2",
                    "turns": [{"role": "user", "text": "kettle flute maple drizzle ladle cedar"}],
                },
                {
                    "phase_id": "list_b_interference",
                    "turns": [{"role": "user", "text": "canoe ginger kettle"}],
                },
                {
                    "phase_id": "long_delay_free",
                    "turns": [{"role": "user", "text": "kettle flute maple ladle elephant"}],
                },
            ],
        }
        scored = score_cvlt_run(run, cvlt)
        m = scored["metrics"]
        self.assertEqual(m["trials_1_5_total"], 10)
        self.assertGreater(m["serial_clustering_pairs"], 0)
        self.assertGreater(m["recall_consistency_pct"], 0)
        self.assertEqual(m["cross_list_intrusions_count"], 1)
        self.assertEqual(m["extra_list_intrusions_count"], 1)
        self.assertEqual(m["intrusions_total"], 2)
        self.assertIsInstance(scored["rationale"]["phase_breakdown"], list)
        self.assertGreaterEqual(len(scored["rationale"]["phase_breakdown"]), 4)


class AdaptiveSchedulerAndWebBridgeTests(unittest.TestCase):
    def test_auto_adjust_checkins_shifts_routine_auto_to_active_window(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
            store.initialize()
            # Seed completed afternoon jobs at 15:00 and declined morning jobs at 09:00
            for idx in range(3):
                store.enqueue_scheduled_job(
                    {
                        "job_id": f"job-good-{idx}",
                        "task_type": "daily_checkin",
                        "run_at": f"2026-12-2{idx + 1}T15:00:00+00:00",
                        "expires_at": f"2026-12-2{idx + 1}T16:00:00+00:00",
                        "status": "completed",
                    }
                )
                store.enqueue_scheduled_job(
                    {
                        "job_id": f"job-bad-{idx}",
                        "task_type": "daily_checkin",
                        "run_at": f"2026-12-2{idx + 1}T09:00:00+00:00",
                        "expires_at": f"2026-12-2{idx + 1}T10:00:00+00:00",
                        "status": "declined",
                    }
                )
            chk = store.add_scheduled_checkin(
                title="Mid-morning Check-In",
                scheduled_at="2026-12-28T09:00:00+00:00",
                recurrence="routine_auto",
                prompt_note="Say hello gently.",
            )
            planner = AdaptiveSchedulePlanner(store, min_samples=2)
            result = planner.auto_adjust_checkins(quiet_hours={"start": "21:00", "end": "08:00"})
            self.assertEqual(result["adjusted_count"], 1)
            updated = store.get_scheduled_checkin(chk["id"])
            self.assertIsNotNone(updated)
            assert updated is not None
            self.assertTrue(updated["auto_adjusted"])
            self.assertIn("T15:00:00", updated["scheduled_at"])

    def test_web_bridge_v7_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
            store.initialize()
            store.start_session("sess-1", "terminal", "mock", "v1")
            state = WebBridgeState(app_name="care-assistant", care_tier="caretaker")
            server = LocalWebBridgeServer(
                host="127.0.0.1",
                port=0,
                bridge_state=state,
                store=store,
                static_dir=None,
            )
            server.start()
            try:
                base = server.url
                # Tier endpoints
                st, body = _http_json(f"{base}/api/settings/tier", method="POST", payload={"care_tier": "coach"})
                self.assertEqual(st, 200)
                self.assertEqual(body["care_tier"], "coach")
                _, got_tier = _http_json(f"{base}/api/settings/tier")
                self.assertEqual(got_tier["care_tier"], "coach")

                # Check-ins & calendar
                today = datetime.now().astimezone().date().isoformat()
                st, created_chk = _http_json(
                    f"{base}/api/checkins",
                    method="POST",
                    payload={
                        "title": "Ask about garden walk",
                        "scheduled_at": f"{today}T14:00:00",
                        "recurrence": "once",
                        "prompt_note": "Ask if the porch camellias bloomed.",
                        "category": "question",
                        "priority": "high",
                    },
                )
                self.assertEqual(st, 201)
                chk_id = created_chk["checkin"]["id"]
                _, cal = _http_json(f"{base}/api/calendar?date={today}")
                self.assertEqual(len(cal["scheduled_checkins"]), 1)
                self.assertEqual(len(cal["frequency_14d"]), 14)

                # Checklists
                _, seeded = _http_json(f"{base}/api/checklists?seed=1")
                self.assertGreaterEqual(len(seeded["checklists"]), 2)
                first_id = seeded["checklists"][0]["id"]
                _, toggled = _http_json(
                    f"{base}/api/checklists/{first_id}/toggle",
                    method="POST",
                    payload={"item_id": "keys", "checked": True},
                )
                self.assertTrue(next(i["checked"] for i in toggled["checklist"]["items"] if i["id"] == "keys"))

                # Brain games score
                st, game_res = _http_json(
                    f"{base}/api/games/score",
                    method="POST",
                    payload={
                        "game_type": "number_span",
                        "metrics": {"max_span": 6, "correct_rounds": 4, "total_rounds": 5, "score": 6},
                        "summary_text": "Max span 6 (4/5 rounds).",
                    },
                )
                self.assertEqual(st, 201)
                self.assertEqual(game_res["protocol_id"], "number_span")
                _, scores_payload = _http_json(f"{base}/api/assessments/scores?protocol_id=number_span")
                self.assertEqual(len(scores_payload["scores"]), 1)

                # Delete check-in
                st, _ = _http_json(f"{base}/api/checkins/{chk_id}", method="DELETE")
                self.assertEqual(st, 200)
            finally:
                server.stop()


class OrchestratorContinueGateAndHoldProcessorTests(unittest.TestCase):
    def test_orchestrator_assessment_continue_and_prompt_notes_context(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
                store.initialize()
                store.set_care_tier("helper")
                store.seed_default_checklists()
                today = datetime.now(timezone.utc).date().isoformat()
                store.add_scheduled_checkin(
                    title="Doctor appointment reminder",
                    scheduled_at=f"{today}T10:00:00+00:00",
                    prompt_note="Remind kindly about tomorrow's afternoon clinic visit.",
                    category="instruction",
                    priority="high",
                )

                settings = Settings(
                    prompts_dir=Path("prompts"),
                    assessments_dir=Path("assessments"),
                    sqlite_db_path=Path(tmp) / "assistant.db",
                    features=FeatureFlags(enable_memory=True, enable_triggers=True),
                )
                voice = _MockHoldVoiceAdapter()
                orch = SessionOrchestrator(
                    settings=settings,
                    trigger=_StubTrigger(),
                    display=NoOpDisplayAdapter(),
                    voice=voice,  # type: ignore[arg-type]
                    memory=store,
                )
                await orch.handle_event(SessionEvent(event_type=SessionEventType.START_SESSION, source="test"))
                self.assertIn("Doctor appointment reminder", voice.last_system_prompt)
                self.assertIn("show_checklist", voice.last_system_prompt)

                await orch.handle_client_action(
                    {
                        "type": "assessment_continue",
                        "prompt_text": "I have finished recalling words.",
                    }
                )
                self.assertEqual(voice.held_states, [False])
                self.assertEqual(voice.released_prompts, ["I have finished recalling words."])
                await orch.handle_event(SessionEvent(event_type=SessionEventType.END_SESSION, source="test"))

        asyncio.run(_scenario())


    def test_orchestrator_assessment_next_keeps_the_hold(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                settings = Settings(
                    prompts_dir=Path("prompts"),
                    assessments_dir=Path("assessments"),
                    sqlite_db_path=Path(tmp) / "assistant.db",
                    features=FeatureFlags(enable_memory=True, enable_triggers=True),
                )
                voice = _MockHoldVoiceAdapter()
                orch = SessionOrchestrator(
                    settings=settings,
                    trigger=_StubTrigger(),
                    display=NoOpDisplayAdapter(),
                    voice=voice,  # type: ignore[arg-type]
                )
                await orch.handle_event(SessionEvent(event_type=SessionEventType.START_SESSION, source="test"))

                # "Next" = instructions finished, the speaker starts answering. The model
                # must stay quiet (hold stays ON) and must not be nudged.
                await orch.handle_client_action({"type": "assessment_next"})
                self.assertEqual(voice.held_states, [])
                self.assertEqual(voice.released_prompts, [])

                # "Done" = the speaker finished answering: release + advance.
                await orch.handle_client_action({"type": "assessment_continue"})
                self.assertEqual(voice.held_states, [False])
                self.assertEqual(len(voice.released_prompts), 1)

                await orch.handle_event(SessionEvent(event_type=SessionEventType.END_SESSION, source="test"))

        asyncio.run(_scenario())

    def test_assessment_hold_gate_blocks_llm_triggers_when_held(self) -> None:
        class _FakeFrameProcessor:
            def __init__(self) -> None:
                self.pushed: list[Any] = []

            async def process_frame(self, frame: Any, direction: Any) -> None:
                del frame, direction

            async def push_frame(self, frame: Any, direction: Any) -> None:
                self.pushed.append((frame, direction))

        class _FakeContextFrame:
            pass

        class _FakeRunFrame:
            pass

        class _FakeTextFrame:
            def __init__(self, text: str) -> None:
                self.text = text

        held = [True]
        gate = _build_assessment_hold_gate(
            {
                "FrameProcessor": _FakeFrameProcessor,
                "LLMRunFrame": _FakeRunFrame,
                "LLMContextFrameTypes": (_FakeContextFrame,),
            },
            is_held=lambda: held[0],
        )
        self.assertIsNotNone(gate)
        assert gate is not None

        async def _run() -> None:
            await gate.process_frame(_FakeContextFrame(), "down")
            await gate.process_frame(_FakeRunFrame(), "down")
            await gate.process_frame(_FakeTextFrame("kettle"), "down")
            self.assertEqual(len(gate.pushed), 1)

            held[0] = False
            await gate.process_frame(_FakeContextFrame(), "down")
            self.assertEqual(len(gate.pushed), 2)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()

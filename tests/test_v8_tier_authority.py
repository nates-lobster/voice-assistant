"""Tests for v8 SaaS tier authority, Brain Lab endpoints, and account workspace settings."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from care_assistant.analysis.post_session import LocalTranscriptSummaryAnalyzer
from care_assistant.core.config import FeatureFlags, Settings
from care_assistant.core.events import SessionEvent, SessionEventType, TranscriptTurn
from care_assistant.core.orchestrator import SessionOrchestrator
from care_assistant.display.terminal import NoOpDisplayAdapter
from care_assistant.display.web import WebBridgeState
from care_assistant.memory.sqlite_store import SQLiteMemoryStore
from care_assistant.memory.tools import build_memory_tools
from care_assistant.triggers.base import TriggerAdapter
from care_assistant.web.server import LocalWebBridgeServer


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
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


class _RecordingVoiceAdapter:
    def __init__(self) -> None:
        self.sessions: list[dict[str, Any]] = []

    async def start(self, session_id: str, system_prompt: str, tools=()) -> None:  # type: ignore[no-untyped-def]
        self.sessions.append(
            {
                "session_id": session_id,
                "system_prompt": system_prompt,
                "tool_names": [t.name for t in tools],
            }
        )

    async def set_paused(self, paused: bool) -> None:
        del paused

    async def stop(self) -> None:
        return None


class TierAuthorityToolsTests(unittest.TestCase):
    def test_caretaker_keeps_facts_read_only_while_coach_helper_allow_direct_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
            store.initialize()
            store.start_session("s1", "terminal", "mock", "v1")

            caretaker_tools = build_memory_tools(
                store,
                get_active_session_id=lambda: "s1",
                allow_direct_fact_writes=False,
            )
            caretaker_names = {t.name for t in caretaker_tools}
            self.assertIn("get_patient_fact", caretaker_names)
            self.assertIn("propose_memory_candidate", caretaker_names)
            self.assertNotIn("upsert_patient_fact", caretaker_names)
            self.assertNotIn("delete_patient_fact", caretaker_names)

            coach_tools = {
                t.name: t
                for t in build_memory_tools(
                    store,
                    get_active_session_id=lambda: "s1",
                    allow_direct_fact_writes=True,
                )
            }
            self.assertIn("upsert_patient_fact", coach_tools)
            self.assertIn("delete_patient_fact", coach_tools)
            self.assertNotIn("propose_memory_candidate", coach_tools)

            upsert_res = asyncio.run(
                coach_tools["upsert_patient_fact"].handler(
                    {"key": "training_goal", "category": "goals", "value": "Hit Dual 3-Back at 85%"}
                )
            )
            self.assertTrue(upsert_res["saved"])
            self.assertEqual(store.get_patient_fact("training_goal"), "Hit Dual 3-Back at 85%")

            del_res = asyncio.run(coach_tools["delete_patient_fact"].handler({"key": "training_goal"}))
            self.assertTrue(del_res["deleted"])
            self.assertIsNone(store.get_patient_fact("training_goal"))


class OrchestratorTierPruningTests(unittest.TestCase):
    def test_orchestrator_prunes_context_tools_and_review_items_by_tier(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
                store.initialize()
                store.upsert_patient_fact("preferred_name", "basic_facts", "Jordan", source="user_dashboard")
                store.add_memory_candidate(
                    session_id=None,
                    proposed_key="hallucination_porch",
                    category="unverified_belief",
                    proposed_value="Cousins waiting on the porch",
                    confidence="needs_context",
                    speaker_context="Mentioned supper.",
                )
                cands = store.list_memory_candidates(status="pending")
                store.review_memory_candidate(
                    cands[0]["id"],
                    decision="contextualized",
                    caregiver_note="Redirect calmly.",
                    promote_to_fact=False,
                )

                # Seed a Brain Lab score for Coach context injection
                store.start_session("prev-1", "terminal", "mock", "v1")
                store.end_session("prev-1", status="completed")
                store.start_assessment_run(
                    run_id="run-dual-1",
                    session_id="prev-1",
                    protocol_id="dual_n_back",
                    protocol_version="1.0",
                )
                store.finish_assessment_run(
                    run_id="run-dual-1",
                    status="completed",
                    exchange_transcript=[],
                    adherence_notes="",
                )
                store.save_assessment_score(
                    {
                        "run_id": "run-dual-1",
                        "protocol_id": "dual_n_back",
                        "protocol_version": "1.0",
                        "analyzer_model": "tablet-game-v1",
                        "metrics": {"accuracy_pct": 88},
                        "rationale": {},
                        "summary_text": "Dual 2-Back · 88% accuracy.",
                    }
                )

                settings = Settings(
                    prompts_dir=Path("prompts"),
                    assessments_dir=Path("assessments"),
                    sqlite_db_path=Path(tmp) / "assistant.db",
                    features=FeatureFlags(
                        enable_memory=True,
                        enable_triggers=True,
                        enable_post_session_analysis=True,
                    ),
                )
                voice = _RecordingVoiceAdapter()
                orch = SessionOrchestrator(
                    settings=settings,
                    trigger=_StubTrigger(),
                    display=NoOpDisplayAdapter(),
                    voice=voice,  # type: ignore[arg-type]
                    memory=store,
                    analyzer=LocalTranscriptSummaryAnalyzer(),
                    tool_factory=lambda tier: build_memory_tools(
                        store,
                        get_active_session_id=lambda: orch.active_session_id,
                        allow_direct_fact_writes=(tier in {"coach", "helper"}),
                    ),
                )

                # 1) Coach mode: direct writes enabled, Brain Lab benchmark in context, no caregiver guidance, no review cards queued
                store.set_care_tier("coach")
                await orch.handle_event(SessionEvent(event_type=SessionEventType.START_SESSION, source="test"))
                coach_session = voice.sessions[-1]
                self.assertIn("upsert_patient_fact", coach_session["tool_names"])
                self.assertNotIn("propose_memory_candidate", coach_session["tool_names"])
                self.assertIn("Recent Brain Lab benchmarks", coach_session["system_prompt"])
                self.assertNotIn("Caregiver guidance", coach_session["system_prompt"])

                await orch.handle_transcript(
                    TranscriptTurn(session_id=coach_session["session_id"], role="user", text="My cousins are waiting on the porch.")
                )
                await orch.handle_event(SessionEvent(event_type=SessionEventType.END_SESSION, source="test"))
                self.assertEqual(store.list_review_items(), [])

                # 2) Caretaker mode: read-only facts + candidate queue, Caregiver guidance in context, review cards queued
                store.set_care_tier("caretaker")
                await orch.handle_event(SessionEvent(event_type=SessionEventType.START_SESSION, source="test"))
                caretaker_session = voice.sessions[-1]
                self.assertNotIn("upsert_patient_fact", caretaker_session["tool_names"])
                self.assertIn("propose_memory_candidate", caretaker_session["tool_names"])
                self.assertIn("Caregiver guidance", caretaker_session["system_prompt"])
                self.assertNotIn("Recent Brain Lab benchmarks", caretaker_session["system_prompt"])

                await orch.handle_transcript(
                    TranscriptTurn(session_id=caretaker_session["session_id"], role="user", text="My cousins are waiting on the porch.")
                )
                await orch.handle_event(SessionEvent(event_type=SessionEventType.END_SESSION, source="test"))
                self.assertGreaterEqual(len(store.list_review_items()), 1)

        asyncio.run(_scenario())


class WebBridgeV8AccountAndBrainLabTests(unittest.TestCase):
    def test_account_profile_fact_delete_and_expanded_games_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
            store.initialize()
            store.upsert_patient_fact("old_habit", "routines", "Snooze 3x", source="user_dashboard")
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
                # Account GET/POST syncs care_tier & display_name
                st, acc0 = _http_json(f"{base}/api/settings/account")
                self.assertEqual(st, 200)
                self.assertFalse(acc0["onboarded"])

                st, acc_saved = _http_json(
                    f"{base}/api/settings/account",
                    method="POST",
                    payload={
                        "display_name": "Jordan",
                        "primary_goal": "Dual 3-Back at 90%",
                        "care_tier": "coach",
                        "onboarded": True,
                    },
                )
                self.assertEqual(st, 200)
                self.assertEqual(acc_saved["account"]["display_name"], "Jordan")
                self.assertEqual(acc_saved["account"]["care_tier"], "coach")
                self.assertEqual(store.get_care_tier(), "coach")

                # DELETE /api/memory/facts?key=...
                st, del_ok = _http_json(f"{base}/api/memory/facts?key=old_habit", method="DELETE")
                self.assertEqual(st, 200)
                self.assertTrue(del_ok["ok"])
                self.assertIsNone(store.get_patient_fact("old_habit"))

                with self.assertRaises(urllib.error.HTTPError) as missing_ctx:
                    _http_json(f"{base}/api/memory/facts?key=old_habit", method="DELETE")
                self.assertEqual(missing_ctx.exception.code, 404)

                # Expanded Brain Lab game types
                for game_id, metrics in (
                    ("dual_n_back", {"n_level": 2, "accuracy_pct": 85, "hits": 9, "score": 85}),
                    ("stroop", {"accuracy_pct": 92, "avg_rt_ms": 640, "interference_cost_ms": 110, "score": 92}),
                    ("trail_making", {"part": "B", "elapsed_s": 21.4, "errors": 1, "score": 94}),
                    ("go_no_go", {"accuracy_pct": 95, "avg_rt_ms": 345, "false_alarms": 1, "score": 95}),
                ):
                    st, g_res = _http_json(
                        f"{base}/api/games/score",
                        method="POST",
                        payload={
                            "game_type": game_id,
                            "metrics": metrics,
                            "summary_text": f"Completed {game_id}",
                        },
                    )
                    self.assertEqual(st, 201)
                    self.assertEqual(g_res["protocol_id"], game_id)
            finally:
                server.stop()


if __name__ == "__main__":
    unittest.main()

"""Phase 2 unit tests: SQLite memory store, read-only live tools, and seeding."""

from __future__ import annotations

import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import Any

from care_assistant.core.config import load_settings
from care_assistant.core.events import SessionEvent, SessionEventType, TranscriptTurn
from care_assistant.core.orchestrator import SessionOrchestrator
from care_assistant.memory.sqlite_store import SCHEMA_VERSION, SQLiteMemoryStore
from care_assistant.memory.tools import build_memory_tools
from care_assistant.voice.mock import MockVoiceSessionAdapter
from scripts.seed_synthetic_data import seed_database


class _NoOpTrigger:
    async def start(self, emit) -> None:  # type: ignore[no-untyped-def]
        return None

    async def stop(self) -> None:
        return None


class _NoOpDisplay:
    async def show_status(self, state, message: str = "") -> None:  # type: ignore[no-untyped-def]
        return None

    async def show_transcript(self, turn: TranscriptTurn) -> None:
        return None

    async def show_notice(self, message: str) -> None:
        return None


class _CapturingAnalyzer:
    def __init__(self) -> None:
        self.turns_count = 0
        self.checkins: list[dict[str, Any]] = []

    async def analyze(self, session_id: str, turns, checkins) -> dict[str, Any]:  # type: ignore[no-untyped-def]
        self.turns_count = len(turns)
        self.checkins = list(checkins)
        return {
            "session_id": session_id,
            "summary_text": "Synthetic session summary.",
            "highlights": ["calm tone"],
            "indicators": {"checkins_recorded": len(checkins)},
            "analyzer_model": "capturing-test",
        }


class Phase2Tests(unittest.TestCase):
    def test_sqlite_schema_wal_and_idempotent_init(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "assistant.db"
            store = SQLiteMemoryStore(db_path)
            store.initialize()
            store.initialize()  # idempotent

            self.assertEqual(store.get_schema_version(), SCHEMA_VERSION)
            with sqlite3.connect(db_path) as conn:
                mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            self.assertEqual(str(mode).lower(), "wal")

    def test_seed_synthetic_data_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "assistant.db"
            first_count = seed_database(db_path)
            second_count = seed_database(db_path)
            self.assertEqual(first_count, second_count)

            store = SQLiteMemoryStore(db_path)
            facts = store.list_patient_facts()
            self.assertEqual(len(facts), first_count)
            self.assertTrue(all(f["source"] == "synthetic_seed" for f in facts))
            self.assertIsNotNone(store.get_patient_fact("preferred_name"))

    def test_memory_tools_are_strictly_read_only_for_patient_facts(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db_path = Path(tmp) / "assistant.db"
                store = SQLiteMemoryStore(db_path)
                store.initialize()
                store.upsert_patient_fact("favorite_music", "preferences", "Classical piano")

                base_tools = build_memory_tools(
                    store,
                    get_active_session_id=lambda: None,
                    include_checkins=False,
                )
                base_names = {t.name for t in base_tools}
                self.assertEqual(
                    base_names,
                    {
                        "get_patient_fact",
                        "list_patient_facts",
                        "propose_memory_candidate",
                        "list_unverified_notes",
                    },
                )

                # Confirm zero mutating fact tool names exist even when check-ins are enabled.
                checkin_tools = build_memory_tools(
                    store,
                    get_active_session_id=lambda: "sess-1",
                    include_checkins=True,
                )
                all_names = {t.name for t in checkin_tools}
                self.assertEqual(
                    all_names,
                    {
                        "get_patient_fact",
                        "list_patient_facts",
                        "log_cognitive_checkin",
                        "propose_memory_candidate",
                        "list_unverified_notes",
                    },
                )
                for forbidden in ("set", "update", "delete", "write", "upsert", "create"):
                    self.assertFalse(
                        any(forbidden in name and "fact" in name for name in all_names),
                        f"Mutating fact tool must not be exposed: {all_names}",
                    )

                by_name = {t.name: t for t in checkin_tools}
                lookup = await by_name["get_patient_fact"].handler({"key": "favorite_music"})
                self.assertEqual(lookup, {"found": True, "key": "favorite_music", "value": "Classical piano"})

                missing = await by_name["get_patient_fact"].handler({"key": "unknown_key"})
                self.assertFalse(missing["found"])

                listing = await by_name["list_patient_facts"].handler({"category": "preferences"})
                self.assertEqual(listing["count"], 1)

                # Tool invocation must leave static patient_facts unchanged.
                self.assertEqual(store.get_patient_fact("favorite_music"), "Classical piano")

        asyncio.run(_scenario())

    def test_checkin_tool_and_session_persistence_round_trip(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db_path = Path(tmp) / "assistant.db"
                store = SQLiteMemoryStore(db_path)
                store.initialize()

                # Reject logging when no active session exists.
                no_session_tools = {
                    t.name: t
                    for t in build_memory_tools(
                        store,
                        get_active_session_id=lambda: None,
                        include_checkins=True,
                    )
                }
                rejected = await no_session_tools["log_cognitive_checkin"].handler(
                    {
                        "category": "mood",
                        "question_label": "feeling",
                        "response_text": "relaxed",
                    }
                )
                self.assertFalse(rejected["logged"])

                settings = load_settings(
                    environ={
                        "ENABLE_MEMORY": "true",
                        "ENABLE_CHECKINS": "true",
                        "ENABLE_POST_SESSION_ANALYSIS": "true",
                    }
                )
                orch_ref: list[SessionOrchestrator] = []

                async def _on_transcript(turn: TranscriptTurn) -> None:
                    await orch_ref[0].handle_transcript(turn)

                voice = MockVoiceSessionAdapter(on_transcript=_on_transcript)
                analyzer = _CapturingAnalyzer()
                orch = SessionOrchestrator(
                    settings,
                    trigger=_NoOpTrigger(),
                    display=_NoOpDisplay(),
                    voice=voice,
                    memory=store,
                    analyzer=analyzer,
                )
                orch_ref.append(orch)
                tools = build_memory_tools(
                    store,
                    get_active_session_id=lambda: orch.active_session_id,
                    include_checkins=True,
                )
                orch.set_tools(tools)

                await orch.handle_event(
                    SessionEvent(event_type=SessionEventType.START_SESSION, source="terminal")
                )
                session_id = orch.active_session_id
                self.assertIsNotNone(session_id)
                assert session_id is not None

                checkin_tool = {t.name: t for t in tools}["log_cognitive_checkin"]
                logged = await checkin_tool.handler(
                    {
                        "category": "orientation",
                        "question_label": "time_of_day",
                        "response_text": "Feels like a nice morning.",
                        "notes": "Calm response",
                    }
                )
                self.assertTrue(logged["logged"])

                await orch.handle_event(
                    SessionEvent(event_type=SessionEventType.END_SESSION, source="terminal")
                )

                # Re-open fresh SQLiteMemoryStore instance to confirm persistence on disk.
                reloaded = SQLiteMemoryStore(db_path)
                session = reloaded.get_session(session_id)
                self.assertIsNotNone(session)
                self.assertEqual(session["status"], "completed")  # type: ignore[index]
                self.assertIsNotNone(session["ended_at"])  # type: ignore[index]

                turns = reloaded.list_transcript_turns(session_id)
                self.assertEqual(len(turns), 1)

                checkins = reloaded.list_cognitive_checkins(session_id)
                self.assertEqual(len(checkins), 1)
                self.assertEqual(checkins[0]["category"], "orientation")

                self.assertEqual(analyzer.turns_count, 1)
                self.assertEqual(len(analyzer.checkins), 1)

                summary = reloaded.get_session_summary(session_id)
                self.assertIsNotNone(summary)
                self.assertEqual(summary["analyzer_model"], "capturing-test")  # type: ignore[index]

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()

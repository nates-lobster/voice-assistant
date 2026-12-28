"""Unit tests for schema v3 migration, phase-gated CVLT runner, and deterministic scorer."""

from __future__ import annotations

import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path

from care_assistant.assessments.analyzer import LocalAssessmentRubricAnalyzer
from care_assistant.assessments.registry import load_assessment_protocols
from care_assistant.assessments.tools import build_assessment_tools
from care_assistant.core.events import TranscriptTurn
from care_assistant.memory.sqlite_store import SCHEMA_VERSION, SQLiteMemoryStore


class CVLTPhaseGatedTests(unittest.TestCase):
    def test_v2_to_v3_migration_preserves_existing_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "assistant.db"
            # Simulate a pre-existing v2 database without phase-tracking columns.
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                INSERT INTO schema_meta (key, value) VALUES ('schema_version', '2');
                CREATE TABLE sessions (
                    session_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, ended_at TEXT,
                    trigger_source TEXT NOT NULL, model_name TEXT, prompt_version TEXT, status TEXT NOT NULL
                );
                INSERT INTO sessions VALUES ('s1', '2026-01-01T00:00:00Z', NULL, 'manual', 'm', 'v1', 'active');
                CREATE TABLE assessment_runs (
                    run_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    protocol_id TEXT NOT NULL,
                    protocol_version TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    exchange_transcript_json TEXT,
                    adherence_notes TEXT
                );
                INSERT INTO assessment_runs VALUES (
                    'r-old', 's1', 'word_recall_template_v1', '1.0', 'completed',
                    '2026-01-01T00:00:00Z', '2026-01-01T00:05:00Z', '[]', ''
                );
                """
            )
            conn.commit()
            conn.close()

            store = SQLiteMemoryStore(db_path)
            store.initialize()
            self.assertEqual(store.get_schema_version(), SCHEMA_VERSION)
            migrated = store.get_assessment_run("r-old")
            self.assertIsNotNone(migrated)
            assert migrated is not None
            self.assertEqual(migrated["current_phase_index"], 0)
            self.assertEqual(migrated["phase_log"], [])
            self.assertIsNone(migrated["resume_after"])

    def test_cvlt_and_exercise_protocols_load_and_hide_future_data(self) -> None:
        protocols = load_assessment_protocols(Path("assessments"))
        self.assertIn("cvlt_style_v1", protocols)
        self.assertIn("story_retell_exercise_v1", protocols)

        cvlt = protocols["cvlt_style_v1"]
        self.assertTrue(cvlt.phase_gated)
        self.assertEqual(cvlt.mode, "assessment")
        self.assertEqual(len(cvlt.word_lists["list_a"]), 16)
        self.assertEqual(len(cvlt.word_lists["list_b"]), 16)

        # Phase 0 payload MUST NOT leak rubric, future phases, or List B words.
        p0 = cvlt.to_phase_payload(0)
        self.assertNotIn("rubric", p0)
        self.assertNotIn("phases", p0)
        self.assertEqual(p0["phase"]["phase_id"], "trial_1")
        self.assertIn("kettle", p0["phase"]["stimuli"])
        self.assertNotIn("canoe", p0["phase"]["stimuli"])

        # Recognition phase MUST strip truth labels ('role') from live payload.
        rec_idx = next(i for i, p in enumerate(cvlt.phases) if p.phase_type == "recognition")
        p_rec = cvlt.to_phase_payload(rec_idx)
        for item in p_rec["phase"]["recognition_items"]:
            self.assertIn("word", item)
            self.assertNotIn("role", item)

        exercise = protocols["story_retell_exercise_v1"]
        self.assertEqual(exercise.mode, "exercise")
        self.assertTrue(exercise.phase_gated)

    def test_full_cross_session_cvlt_run_and_deterministic_scoring(self) -> None:
        async def _scenario() -> None:
            protocols = load_assessment_protocols(Path("assessments"))
            cvlt = protocols["cvlt_style_v1"]

            with tempfile.TemporaryDirectory() as tmp:
                store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
                store.initialize()
                store.start_session("sess-1", "wakeword", "mock", "v1")

                active_session = ["sess-1"]
                turns: list[TranscriptTurn] = []

                def _make_tools():
                    return {
                        t.name: t
                        for t in build_assessment_tools(
                            protocols,
                            store,
                            get_active_session_id=lambda: active_session[0],
                            get_session_turns=lambda: list(turns),
                        )
                    }

                def _say(text: str) -> None:
                    turns.append(TranscriptTurn(session_id=active_session[0], role="user", text=text))

                tools = _make_tools()
                started = await tools["start_assessment_run"].handler({"protocol_id": "cvlt_style_v1"})
                self.assertTrue(started["started"])
                self.assertTrue(started["phase_gated"])
                run_id = started["run_id"]

                # Trial 1: 4 words (includes adjacent kitchenware pair + 1 perseveration of kettle)
                _say("kettle ladle kettle maple flute")
                adv = await tools["advance_assessment_phase"].handler({"run_id": run_id})
                self.assertEqual(adv["protocol"]["phase"]["phase_id"], "trial_2")

                # Trial 2: 5 words
                _say("kettle ladle saucer maple cedar")
                await tools["advance_assessment_phase"].handler({"run_id": run_id})

                # Trial 3: 6 words
                _say("kettle ladle saucer maple cedar flute")
                await tools["advance_assessment_phase"].handler({"run_id": run_id})

                # Trial 4: 7 words
                _say("kettle ladle saucer maple cedar flute cello")
                await tools["advance_assessment_phase"].handler({"run_id": run_id})

                # Trial 5: 8 words (4 kitchenware + 4 trees -> strong semantic clustering)
                _say("kettle ladle saucer whisk maple cedar birch willow")
                await tools["advance_assessment_phase"].handler({"run_id": run_id})

                # List B interference: 3 List B words + 1 cross-list intrusion ("kettle")
                _say("canoe ginger robin kettle")
                await tools["advance_assessment_phase"].handler({"run_id": run_id})

                # Short-delay free recall: 6 List A words + 1 List B intrusion ("canoe")
                _say("kettle ladle maple cedar flute cello canoe")
                await tools["advance_assessment_phase"].handler({"run_id": run_id})

                # Short-delay cued recall: 7 List A words -> triggers 20-min cross-session delay!
                _say("kettle ladle saucer maple cedar flute drizzle")
                paused_res = await tools["advance_assessment_phase"].handler({"run_id": run_id})
                self.assertTrue(paused_res["paused_for_delay"])
                self.assertEqual(paused_res["delay_seconds"], 1200)
                self.assertIsNotNone(paused_res["resume_after"])

                # Simulate ending session 1 and starting a brand-new session 20 minutes later
                # (fresh tool instance with empty in-memory dict!).
                store.end_session("sess-1", status="completed")
                active_session[0] = "sess-2"
                turns.clear()
                store.start_session("sess-2", "scheduler:assessment_resume", "mock", "v1")
                tools2 = _make_tools()

                pending = await tools2["list_pending_assessment_runs"].handler({})
                self.assertEqual(pending["count"], 1)
                self.assertEqual(pending["runs"][0]["run_id"], run_id)

                resumed = await tools2["resume_assessment_run"].handler({"run_id": run_id})
                self.assertTrue(resumed["resumed"])
                self.assertEqual(resumed["protocol"]["phase"]["phase_id"], "long_delay_free")

                # Long-delay free recall: 6 List A words (6/8 = 75% retention vs Trial 5)
                _say("kettle ladle maple cedar flute drizzle")
                await tools2["advance_assessment_phase"].handler({"run_id": run_id})

                # Long-delay cued recall: 8 List A words
                _say("kettle ladle saucer whisk maple cedar flute cello")
                await tools2["advance_assessment_phase"].handler({"run_id": run_id})

                # Recognition phase: 2 hits (kettle, maple), 1 false positive (teapot)
                _say("yes kettle, no canoe, yes maple, yes teapot")
                finished = await tools2["finish_assessment_run"].handler(
                    {"run_id": run_id, "status": "completed"}
                )
                self.assertTrue(finished["saved"])

                stored_run = store.get_assessment_run(run_id)
                assert stored_run is not None
                self.assertEqual(len(stored_run["phase_log"]), 11)

                scorer = LocalAssessmentRubricAnalyzer()
                score = await scorer.score(stored_run, cvlt)
                m = score["metrics"]
                self.assertEqual(m["trial_1_count"], 4)
                self.assertEqual(m["trial_5_count"], 8)
                self.assertEqual(m["trials_1_5_total"], 30)
                self.assertEqual(m["learning_slope"], 4)
                self.assertEqual(m["list_b_interference_count"], 3)
                self.assertEqual(m["proactive_interference"], -1)
                self.assertEqual(m["short_delay_free_count"], 6)
                self.assertEqual(m["retroactive_interference"], -2)
                self.assertEqual(m["long_delay_free_count"], 6)
                self.assertEqual(m["long_delay_cued_count"], 8)
                self.assertEqual(m["long_delay_retention_pct"], 75.0)
                self.assertEqual(m["perseverations_count"], 1)
                self.assertEqual(m["cross_list_intrusions_count"], 2)
                self.assertEqual(m["recognition_hits"], 2)
                self.assertEqual(m["recognition_false_positives"], 1)
                self.assertEqual(m["recognition_discriminability"], 1)
                self.assertGreater(m["semantic_clustering_pairs"], 0)
                self.assertIn("non-diagnostic", score["summary_text"].lower())

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()

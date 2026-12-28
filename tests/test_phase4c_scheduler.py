"""Unit tests for Phase 4C scheduler, ProactivePolicyGate, and AdaptiveSchedulePlanner."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from care_assistant.assessments.registry import load_assessment_protocols
from care_assistant.assessments.tools import build_assessment_tools
from care_assistant.core.events import SessionEventType
from care_assistant.memory.sqlite_store import SCHEMA_VERSION, SQLiteMemoryStore
from care_assistant.scheduler import AdaptiveSchedulePlanner, ProactivePolicyGate, is_in_quiet_hours


class Phase4CSchedulerTests(unittest.TestCase):
    def test_quiet_hours_overnight_and_daytime(self) -> None:
        overnight = {"start": "21:00", "end": "08:00"}
        self.assertTrue(is_in_quiet_hours(datetime(2026, 1, 1, 22, 30, tzinfo=timezone.utc), overnight))
        self.assertTrue(is_in_quiet_hours(datetime(2026, 1, 1, 6, 15, tzinfo=timezone.utc), overnight))
        self.assertFalse(is_in_quiet_hours(datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc), overnight))

        daytime = {"start": "13:00", "end": "15:00"}
        self.assertTrue(is_in_quiet_hours(datetime(2026, 1, 1, 14, 0, tzinfo=timezone.utc), daytime))
        self.assertFalse(is_in_quiet_hours(datetime(2026, 1, 1, 15, 0, tzinfo=timezone.utc), daytime))

    def test_gate_enforces_quiet_hours_cooldown_daily_cap_and_priority(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
            store.initialize()
            self.assertEqual(store.get_schema_version(), SCHEMA_VERSION)

            gate = ProactivePolicyGate(
                store,
                quiet_hours={"start": "21:00", "end": "08:00"},
                global_cooldown_minutes=90,
                max_proactive_per_day=2,
            )

            now = datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)
            store.enqueue_scheduled_job(
                {
                    "job_id": "job-greet",
                    "task_type": "greeting",
                    "run_at": (now - timedelta(minutes=5)).isoformat(),
                    "expires_at": (now + timedelta(hours=2)).isoformat(),
                    "priority": 20,
                }
            )
            store.enqueue_scheduled_job(
                {
                    "job_id": "job-cvlt",
                    "task_type": "cvlt_check",
                    "protocol_id": "cvlt_style_v1",
                    "run_at": (now - timedelta(minutes=2)).isoformat(),
                    "expires_at": (now + timedelta(hours=2)).isoformat(),
                    "priority": 70,
                }
            )

            # Quiet hours block proactive trigger.
            self.assertIsNone(gate.evaluate_presence(now=datetime(2026, 6, 1, 22, 0, tzinfo=timezone.utc)))
            # Active session blocks proactive trigger.
            self.assertIsNone(gate.evaluate_presence(now=now, session_active=True))

            # Allowed -> picks highest priority job (cvlt_check over greeting).
            ev1 = gate.evaluate_presence(now=now)
            self.assertIsNotNone(ev1)
            assert ev1 is not None
            self.assertEqual(ev1.event_type, SessionEventType.START_SESSION)
            self.assertEqual(ev1.metadata["job_id"], "job-cvlt")
            self.assertEqual(ev1.metadata["intent"], "proactive")

            # Cooldown blocks immediate re-trigger for non-resume jobs.
            self.assertIsNone(gate.evaluate_presence(now=now + timedelta(minutes=15)))

            # Delayed assessment_resume bypasses general cooldown so 20-min recall works!
            resume_at = now + timedelta(minutes=20)
            gate.enqueue_assessment_resume(
                run_id="r-1",
                protocol_id="cvlt_style_v1",
                resume_after_iso=resume_at.isoformat(),
            )
            ev2 = gate.evaluate_presence(now=resume_at + timedelta(minutes=1))
            self.assertIsNotNone(ev2)
            assert ev2 is not None
            self.assertEqual(ev2.metadata["task_type"], "assessment_resume")

            # Daily cap (2) now blocks further proactive triggers for the day.
            self.assertIsNone(gate.evaluate_presence(now=now + timedelta(hours=4)))

    def test_decline_backoff_and_adaptive_planner(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
            store.initialize()
            gate = ProactivePolicyGate(store, base_backoff_minutes=30, max_attempts_per_job=3)

            base = datetime(2026, 6, 1, 14, 0, tzinfo=timezone.utc)
            store.enqueue_scheduled_job(
                {
                    "job_id": "job-1",
                    "task_type": "daily_checkin",
                    "run_at": base.isoformat(),
                    "expires_at": (base + timedelta(hours=1)).isoformat(),
                }
            )
            ev = gate.evaluate_presence(now=base)
            self.assertIsNotNone(ev)
            res = gate.record_outcome("job-1", "declined", now=base + timedelta(minutes=2))
            self.assertTrue(res["rescheduled"])
            self.assertEqual(res["backoff_minutes"], 30)

            # Seed history: repeated declines at 14:00, completions at 10:00.
            for i in range(3):
                store.enqueue_scheduled_job(
                    {
                        "job_id": f"hist-rej-{i}",
                        "task_type": "daily_checkin",
                        "run_at": f"2026-05-2{i}T14:00:00+00:00",
                        "expires_at": f"2026-05-2{i}T15:00:00+00:00",
                        "status": "declined",
                    }
                )
            for i in range(3):
                store.enqueue_scheduled_job(
                    {
                        "job_id": f"hist-ok-{i}",
                        "task_type": "daily_checkin",
                        "run_at": f"2026-05-2{i}T10:00:00+00:00",
                        "expires_at": f"2026-05-2{i}T11:00:00+00:00",
                        "status": "completed",
                    }
                )

            planner = AdaptiveSchedulePlanner(store, min_samples=2)
            plan = planner.analyze_and_update_preferences(
                quiet_hours={"start": "21:00", "end": "08:00"}
            )
            self.assertTrue(plan["updated"])
            self.assertEqual(plan["preferred_hour"], 10)
            self.assertIn(14, plan["avoid_hours"])
            pref = store.get_interaction_preference("adaptive_proactive_timing")
            self.assertIsNotNone(pref)
            assert pref is not None
            self.assertIn("14:00", pref["rationale"])

    def test_cvlt_delay_checkpoint_enqueues_assessment_resume_job(self) -> None:
        async def _scenario() -> None:
            protocols = load_assessment_protocols(Path("assessments"))
            with tempfile.TemporaryDirectory() as tmp:
                store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
                store.initialize()
                store.start_session("sess-cvlt", "manual", "mock", "v1")
                gate = ProactivePolicyGate(store)

                tools = {
                    t.name: t
                    for t in build_assessment_tools(
                        protocols,
                        store,
                        get_active_session_id=lambda: "sess-cvlt",
                        get_session_turns=list,
                        on_delay_scheduled=lambda run_id, protocol_id, resume_iso: (
                            gate.enqueue_assessment_resume(
                                run_id=run_id,
                                protocol_id=protocol_id,
                                resume_after_iso=resume_iso,
                            )
                        ),
                    )
                }

                started = await tools["start_assessment_run"].handler({"protocol_id": "cvlt_style_v1"})
                run_id = started["run_id"]
                # Advance through trials 1..5, list_b, short_delay_free -> short_delay_cued.
                paused = None
                for _ in range(8):
                    paused = await tools["advance_assessment_phase"].handler({"run_id": run_id})
                assert paused is not None
                self.assertTrue(paused["paused_for_delay"])
                self.assertIn("scheduled_job_id", paused)

                pending_jobs = store.list_scheduled_jobs(status="pending")
                self.assertEqual(len(pending_jobs), 1)
                self.assertEqual(pending_jobs[0]["task_type"], "assessment_resume")
                self.assertEqual(pending_jobs[0]["context"]["run_id"], run_id)

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()

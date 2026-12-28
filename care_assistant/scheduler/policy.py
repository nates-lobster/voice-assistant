"""Deterministic anti-annoyance gate controlling proactive session triggers.

Guarantees:
- Caregiver quiet hours and daily caps are strictly enforced.
- Presence detection ONLY triggers a session when a scheduled job is due AND
  global/per-job cooldowns have elapsed.
- Wakeword and manual commands always bypass this gate.
- Declines / no-answers apply exponential backoff so the assistant never nags.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from care_assistant.core.events import SessionEvent, SessionEventType
from care_assistant.memory.sqlite_store import SQLiteMemoryStore

DEFAULT_TASK_PRIORITIES: dict[str, int] = {
    "assessment_resume": 100,
    "reminder": 85,
    "cvlt_check": 70,
    "memory_exercise": 60,
    "daily_checkin": 50,
    "greeting": 20,
}


def _parse_iso(ts: str) -> datetime:
    parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_hhmm(value: str) -> tuple[int, int]:
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Expected HH:MM time string, got {value!r}")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Invalid HH:MM time string: {value!r}")
    return hour, minute


def is_in_quiet_hours(now: datetime, quiet_hours: dict[str, str] | None) -> bool:
    """Return True if `now` falls inside the configured `[start, end)` quiet window."""
    if not quiet_hours:
        return False
    start_str = str(quiet_hours.get("start", "")).strip()
    end_str = str(quiet_hours.get("end", "")).strip()
    if not start_str or not end_str:
        return False
    sh, sm = _parse_hhmm(start_str)
    eh, em = _parse_hhmm(end_str)
    current_min = now.hour * 60 + now.minute
    start_min = sh * 60 + sm
    end_min = eh * 60 + em
    if start_min == end_min:
        return False
    if start_min < end_min:
        return start_min <= current_min < end_min
    # Overnight window (e.g., 21:00 -> 08:00).
    return current_min >= start_min or current_min < end_min


class ProactivePolicyGate:
    """Evaluates whether presence detection may start a proactive voice session."""

    def __init__(
        self,
        store: SQLiteMemoryStore,
        *,
        quiet_hours: dict[str, str] | None = None,
        global_cooldown_minutes: int = 90,
        max_proactive_per_day: int = 3,
        base_backoff_minutes: int = 30,
        max_attempts_per_job: int = 3,
    ) -> None:
        self.store = store
        self.quiet_hours = quiet_hours or {"start": "21:00", "end": "08:00"}
        self.global_cooldown_minutes = max(0, int(global_cooldown_minutes))
        self.max_proactive_per_day = max(0, int(max_proactive_per_day))
        self.base_backoff_minutes = max(5, int(base_backoff_minutes))
        self.max_attempts_per_job = max(1, int(max_attempts_per_job))
        self._last_proactive_at: datetime | None = None
        self._proactive_day: str = ""
        self._proactive_count_today: int = 0

    def _sync_day_counter(self, now: datetime) -> None:
        day_key = now.strftime("%Y-%m-%d")
        if day_key != self._proactive_day:
            self._proactive_day = day_key
            self._proactive_count_today = 0

    def expire_stale_jobs(self, now: datetime | None = None) -> int:
        ref = now or datetime.now(timezone.utc)
        expired = 0
        for job in self.store.list_scheduled_jobs(status="pending", limit=200):
            if ref > _parse_iso(job["expires_at"]):
                self.store.update_scheduled_job(job["job_id"], status="expired")
                expired += 1
        return expired

    def enqueue_assessment_resume(
        self,
        *,
        run_id: str,
        protocol_id: str,
        resume_after_iso: str,
        window_minutes: int = 20,
    ) -> str:
        """Queue a high-priority proactive job to resume a delayed assessment run."""
        resume_dt = _parse_iso(resume_after_iso)
        expires_dt = resume_dt + timedelta(minutes=max(5, int(window_minutes)))
        job_id = f"job-resume-{run_id}"
        self.store.enqueue_scheduled_job(
            {
                "job_id": job_id,
                "rule_id": None,
                "task_type": "assessment_resume",
                "protocol_id": protocol_id,
                "run_at": resume_dt.isoformat(),
                "expires_at": expires_dt.isoformat(),
                "status": "pending",
                "priority": DEFAULT_TASK_PRIORITIES["assessment_resume"],
                "context": {"run_id": run_id},
            }
        )
        return job_id

    def evaluate_presence(
        self,
        *,
        now: datetime | None = None,
        session_active: bool = False,
        source: str = "sensor_pir",
    ) -> SessionEvent | None:
        """Decide whether a presence signal should trigger a proactive session now.

        Returns a `SessionEvent` with proactive metadata if allowed, else `None`.
        """
        ref = now or datetime.now(timezone.utc)
        self._sync_day_counter(ref)

        if session_active:
            return None
        if is_in_quiet_hours(ref, self.quiet_hours):
            return None
        if self._proactive_count_today >= self.max_proactive_per_day:
            return None

        self.expire_stale_jobs(ref)

        due_jobs = [
            job
            for job in self.store.list_scheduled_jobs(status="pending", limit=50)
            if _parse_iso(job["run_at"]) <= ref <= _parse_iso(job["expires_at"])
        ]
        if not due_jobs:
            return None

        # Pick highest priority, then earliest run_at.
        due_jobs.sort(key=lambda j: (-int(j["priority"]), j["run_at"]))
        selected = due_jobs[0]

        # Delayed assessment resumption uses a shorter cooldown exemption so a 20-min
        # recall check isn't blocked by the 90-min general anti-nagging cooldown.
        is_resume = selected["task_type"] == "assessment_resume"
        if not is_resume and self._last_proactive_at is not None:
            elapsed_min = (ref - self._last_proactive_at).total_seconds() / 60.0
            if elapsed_min < self.global_cooldown_minutes:
                return None

        attempts = int(selected.get("attempt_count", 0)) + 1
        self.store.update_scheduled_job(
            selected["job_id"],
            status="triggered",
            attempt_count=attempts,
        )
        self._last_proactive_at = ref
        self._proactive_count_today += 1

        return SessionEvent(
            event_type=SessionEventType.START_SESSION,
            source=f"scheduler:{selected['task_type']}",
            metadata={
                "intent": "proactive",
                "trigger_origin": source,
                "job_id": selected["job_id"],
                "task_type": selected["task_type"],
                "protocol_id": selected["protocol_id"],
                "context": selected.get("context", {}),
            },
        )

    def record_outcome(
        self,
        job_id: str,
        outcome: str,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Record outcome of a triggered job and apply exponential backoff if declined."""
        ref = now or datetime.now(timezone.utc)
        clean = outcome.strip().lower()
        jobs = self.store.list_scheduled_jobs(limit=200)
        job = next((j for j in jobs if j["job_id"] == job_id), None)
        if job is None:
            return {"updated": False, "error": f"Unknown job_id {job_id!r}"}

        if clean == "completed":
            self.store.update_scheduled_job(job_id, status="completed")
            return {"updated": True, "status": "completed"}

        if clean in {"declined", "deferred", "no_answer"}:
            attempts = int(job.get("attempt_count", 1))
            # Respect backoff cooldown globally so another job doesn't immediately nag.
            self._last_proactive_at = ref
            if attempts >= self.max_attempts_per_job:
                self.store.update_scheduled_job(job_id, status=clean)
                return {"updated": True, "status": clean, "rescheduled": False}

            backoff_min = self.base_backoff_minutes * (2 ** max(0, attempts - 1))
            new_run = ref + timedelta(minutes=backoff_min)
            old_expires = _parse_iso(job["expires_at"])
            new_expires = max(old_expires, new_run + timedelta(minutes=30))
            self.store.update_scheduled_job(
                job_id,
                status="pending",
                run_at=new_run.isoformat(),
                expires_at=new_expires.isoformat(),
            )
            return {
                "updated": True,
                "status": "pending",
                "rescheduled": True,
                "backoff_minutes": backoff_min,
                "run_at": new_run.isoformat(),
            }

        self.store.update_scheduled_job(job_id, status="expired")
        return {"updated": True, "status": "expired"}

    @staticmethod
    def new_job_id(task_type: str) -> str:
        return f"job-{task_type}-{uuid.uuid4().hex[:8]}"

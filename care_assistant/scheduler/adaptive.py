"""Adaptive timing planner (runs strictly outside the live voice loop).

Caregivers set target frequency, quiet hours, and hard daily caps via `schedule_rules`.
This planner reads historical `scheduled_jobs` outcomes to adjust preferred time-of-day
windows to fit the user's routine and liking — always staying inside caregiver bounds
and recording a clear human-readable rationale in `interaction_preferences`.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from care_assistant.memory.sqlite_store import SQLiteMemoryStore
from care_assistant.scheduler.policy import is_in_quiet_hours


def _parse_hour(iso_ts: str) -> int:
    dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    return dt.hour


class AdaptiveSchedulePlanner:
    """Adjusts preferred proactive windows based on completed vs. declined outcomes."""

    def __init__(self, store: SQLiteMemoryStore, *, min_samples: int = 2) -> None:
        self.store = store
        self.min_samples = max(1, int(min_samples))

    def analyze_and_update_preferences(
        self,
        *,
        quiet_hours: dict[str, str] | None = None,
        candidate_hours: tuple[int, ...] = (9, 11, 14, 16, 18),
    ) -> dict[str, Any]:
        """Score hour buckets from past jobs and persist preferred window + rationale."""
        jobs = self.store.list_scheduled_jobs(limit=500)
        stats: dict[int, dict[str, int]] = defaultdict(lambda: {"completed": 0, "rejected": 0})
        for job in jobs:
            status = str(job.get("status", "")).lower()
            if status not in {"completed", "declined", "deferred", "no_answer"}:
                continue
            hour = _parse_hour(job["run_at"])
            if status == "completed":
                stats[hour]["completed"] += 1
            else:
                stats[hour]["rejected"] += 1

        if not stats:
            return {"updated": False, "reason": "No completed or declined jobs yet."}

        # Filter out quiet hours so recommendations never violate caregiver bounds.
        allowed_hours = []
        for h in sorted(set(candidate_hours) | set(stats.keys())):
            probe = datetime(2026, 1, 1, h, 0, tzinfo=timezone.utc)
            if not is_in_quiet_hours(probe, quiet_hours):
                allowed_hours.append(h)
        if not allowed_hours:
            return {"updated": False, "reason": "No candidate hours outside quiet hours."}

        avoid_hours: list[int] = []
        scored: list[tuple[float, int, int, int]] = []
        for h in allowed_hours:
            comp = stats[h]["completed"]
            rej = stats[h]["rejected"]
            total = comp + rej
            if total >= self.min_samples and rej > comp:
                avoid_hours.append(h)
            # Light Laplace smoothing so unseen hours stay neutral (0.5).
            score = (comp + 1.0) / (total + 2.0)
            scored.append((score, comp, -rej, h))

        scored.sort(key=lambda item: (item[0], item[1], item[2], -item[3]), reverse=True)
        best_hour = scored[0][3]
        rationale = (
            f"Preferred hour set to {best_hour:02d}:00 based on past outcomes "
            f"(completed={stats[best_hour]['completed']}, declined/deferred={stats[best_hour]['rejected']})."
        )
        if avoid_hours:
            avoid_str = ", ".join(f"{h:02d}:00" for h in sorted(avoid_hours))
            rationale += f" Avoiding {avoid_str} due to repeated declines/no-answers."

        pref_value = {
            "preferred_hour": best_hour,
            "avoid_hours": sorted(avoid_hours),
            "hour_stats": {str(h): dict(stats[h]) for h in sorted(stats.keys())},
        }
        self.store.set_interaction_preference(
            "adaptive_proactive_timing",
            pref_value,
            rationale=rationale,
        )
        return {
            "updated": True,
            "preferred_hour": best_hour,
            "avoid_hours": sorted(avoid_hours),
            "rationale": rationale,
        }

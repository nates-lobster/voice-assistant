"""Adaptive timing planner (runs strictly outside the live voice loop).

Caregivers set target frequency, quiet hours, and hard daily caps via `schedule_rules`
and `scheduled_checkins`. This planner reads historical `scheduled_jobs` outcomes
and recent session timestamps to adjust preferred time-of-day windows to fit the
user's routine and liking — always staying inside caregiver bounds and recording a
clear human-readable rationale in `interaction_preferences` and `scheduled_checkins`.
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
        """Score hour buckets from past jobs & sessions and persist preferred window."""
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

        # Also incorporate completed session timestamps when scheduled_jobs are sparse.
        if not stats:
            for sess in self.store.list_sessions(limit=200):
                if sess.get("status") == "completed" and sess.get("started_at"):
                    try:
                        hour = _parse_hour(str(sess["started_at"]))
                        stats[hour]["completed"] += 1
                    except ValueError:
                        continue

        if not stats:
            return {"updated": False, "reason": "No completed or declined jobs or sessions yet."}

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

    def auto_adjust_checkins(
        self,
        *,
        quiet_hours: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Auto-adjust eligible scheduled check-ins to match the user's active routine window."""
        analysis = self.analyze_and_update_preferences(quiet_hours=quiet_hours)
        if not analysis.get("updated"):
            return {"adjusted_count": 0, "preferred_hour": None, "reason": analysis.get("reason", "Insufficient routine history.")}

        best_hour = int(analysis["preferred_hour"])
        avoid_set = set(int(h) for h in analysis.get("avoid_hours", []))
        checkins = self.store.list_scheduled_checkins(status="scheduled", limit=200)
        adjusted: list[dict[str, Any]] = []

        for chk in checkins:
            rec = str(chk.get("recurrence", "once")).lower()
            if rec not in {"routine_auto", "daily"}:
                continue
            raw_at = str(chk.get("scheduled_at", ""))
            try:
                dt = datetime.fromisoformat(raw_at.replace("Z", "+00:00"))
            except ValueError:
                continue
            if dt.hour in avoid_set or (rec == "routine_auto" and abs(dt.hour - best_hour) >= 2):
                new_dt = dt.replace(hour=best_hour, minute=0, second=0, microsecond=0)
                new_iso = new_dt.isoformat()
                reason = (
                    f"Shifted from {dt.hour:02d}:00 to {best_hour:02d}:00 based on routine engagement history."
                )
                updated = self.store.update_scheduled_checkin(
                    int(chk["id"]),
                    scheduled_at=new_iso,
                    auto_adjusted=True,
                    auto_reason=reason,
                )
                if updated:
                    adjusted.append(updated)

        return {
            "adjusted_count": len(adjusted),
            "preferred_hour": best_hour,
            "avoid_hours": sorted(avoid_set),
            "rationale": analysis["rationale"],
            "adjusted_items": adjusted,
        }

"""Async background HTTPS sync worker (strictly outside the live voice loop).

Reads pending records from `sync_outbox`, pushes batches to `POST /api/sync/push`,
acknowledges hub-confirmed IDs, and pulls caregiver-approved updates from
`GET /api/sync/pull?device_id=...&cursor=...`.

If the hub is unreachable or offline, the worker backs off exponentially and never
raises into or slows down the local voice engine.
"""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Protocol

from care_assistant.memory.sqlite_store import SQLiteMemoryStore

logger = logging.getLogger(__name__)


class SyncTransport(Protocol):
    """Injectable transport seam so tests run cleanly without real HTTPS servers."""

    def push(
        self,
        *,
        device_id: str,
        events: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """POST outbound batch and return JSON dict containing `acked_ids`."""
        ...

    def pull(
        self,
        *,
        device_id: str,
        cursor: str,
    ) -> dict[str, Any]:
        """GET remote caregiver updates since `cursor`."""
        ...


@dataclass(frozen=True)
class SyncResult:
    """Outcome summary of one background push/pull sync cycle."""

    pushed: int = 0
    acked: int = 0
    pulled_facts: int = 0
    pulled_candidate_notes: int = 0
    pulled_schedule_rules: int = 0
    new_cursor: str = ""
    error: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.error


class HttpSyncTransport:
    """Stdlib `urllib` HTTPS JSON transport authenticated via device Bearer token."""

    def __init__(
        self,
        *,
        server_url: str,
        device_token: str,
        timeout_s: float = 10.0,
    ) -> None:
        self.server_url = server_url.strip().rstrip("/")
        self.device_token = device_token.strip()
        self.timeout_s = max(1.0, float(timeout_s))

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {self.device_token}",
        }

    def push(
        self,
        *,
        device_id: str,
        events: list[dict[str, Any]],
    ) -> dict[str, Any]:
        url = f"{self.server_url}/api/sync/push"
        body = json.dumps({"device_id": device_id, "events": events}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=self._headers(), method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def pull(
        self,
        *,
        device_id: str,
        cursor: str,
    ) -> dict[str, Any]:
        qs = urllib.parse.urlencode({"device_id": device_id, "cursor": cursor})
        url = f"{self.server_url}/api/sync/pull?{qs}"
        req = urllib.request.Request(url, headers=self._headers(), method="GET")
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8"))


class SyncWorker:
    """Periodic push/pull worker with exponential retry backoff."""

    def __init__(
        self,
        store: SQLiteMemoryStore,
        *,
        device_id: str,
        transport: SyncTransport,
        interval_s: float = 60.0,
        batch_size: int = 50,
        max_backoff_s: float = 600.0,
    ) -> None:
        self.store = store
        self.device_id = device_id.strip()
        self.transport = transport
        self.interval_s = max(5.0, float(interval_s))
        self.batch_size = max(1, int(batch_size))
        self.max_backoff_s = max(self.interval_s, float(max_backoff_s))

        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._consecutive_failures = 0

    def next_delay_s(self) -> float:
        """Compute sleep interval using capped exponential backoff on failures."""
        if self._consecutive_failures <= 0:
            return self.interval_s
        factor = 2 ** min(self._consecutive_failures, 8)
        return min(self.max_backoff_s, self.interval_s * factor)

    def sync_once_blocking(self) -> SyncResult:
        """Run one synchronous push+pull cycle (intended for worker thread or tests)."""
        pushed = 0
        acked = 0
        pulled_facts = 0
        pulled_notes = 0
        pulled_rules = 0
        cursor = self.store.get_sync_state(self.device_id)["last_pulled_cursor"]

        try:
            pending = self.store.list_pending_sync_events(limit=self.batch_size)
            if pending:
                pushed = len(pending)
                push_resp = self.transport.push(device_id=self.device_id, events=pending)
                raw_acked = push_resp.get("acked_ids")
                if isinstance(raw_acked, list):
                    valid_ids = {int(ev["id"]) for ev in pending}
                    to_ack = [int(eid) for eid in raw_acked if int(eid) in valid_ids]
                    acked = self.store.ack_sync_events(to_ack)

            pull_resp = self.transport.pull(device_id=self.device_id, cursor=cursor)
            applied = self.store.apply_remote_sync_pull(
                patient_facts=pull_resp.get("patient_facts") or [],
                candidate_notes=pull_resp.get("candidate_notes") or [],
                schedule_rules=pull_resp.get("schedule_rules") or [],
            )
            pulled_facts = applied["patient_facts"]
            pulled_notes = applied["candidate_notes"]
            pulled_rules = applied["schedule_rules"]

            next_cursor = str(pull_resp.get("cursor", cursor) or "")
            self.store.update_sync_state(self.device_id, last_pulled_cursor=next_cursor)
            self._consecutive_failures = 0
            return SyncResult(
                pushed=pushed,
                acked=acked,
                pulled_facts=pulled_facts,
                pulled_candidate_notes=pulled_notes,
                pulled_schedule_rules=pulled_rules,
                new_cursor=next_cursor,
            )
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as exc:
            self._consecutive_failures += 1
            logger.warning(
                "Sync cycle failed (attempt %d, next retry in %.0fs): %s",
                self._consecutive_failures,
                self.next_delay_s(),
                exc,
            )
            return SyncResult(
                pushed=pushed,
                acked=acked,
                new_cursor=cursor,
                error=str(exc),
            )

    async def sync_once(self) -> SyncResult:
        """Run one sync cycle off the asyncio event loop."""
        return await asyncio.to_thread(self.sync_once_blocking)

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(), name="sync-worker")

    async def stop(self) -> None:
        self._stop_event.set()
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            await self.sync_once()
            delay = self.next_delay_s()
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
            except asyncio.TimeoutError:
                continue

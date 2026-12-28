"""Unit tests for Phase 5B schema v5 sync outbox, SyncWorker, and SyncHubServer RBAC."""

from __future__ import annotations

import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from care_assistant.core.config import ConfigError, load_settings
from care_assistant.memory.sqlite_store import SCHEMA_VERSION, SQLiteMemoryStore
from care_assistant.sync import HttpSyncTransport, SyncWorker
from hub.server import SyncHubServer
from hub.store import HubStore


class _FlakyTransport:
    def __init__(self) -> None:
        self.fail = True
        self.pushed_batches: list[list[dict[str, Any]]] = []

    def push(self, *, device_id: str, events: list[dict[str, Any]]) -> dict[str, Any]:
        del device_id
        if self.fail:
            raise OSError("network offline")
        self.pushed_batches.append(events)
        return {"ok": True, "acked_ids": [ev["id"] for ev in events]}

    def pull(self, *, device_id: str, cursor: str) -> dict[str, Any]:
        del device_id, cursor
        if self.fail:
            raise OSError("network offline")
        return {
            "cursor": "7",
            "patient_facts": [
                {
                    "fact_key": "favorite_tea",
                    "category": "preference",
                    "fact_value": "Chamomile",
                    "source": "caregiver_approved",
                }
            ],
            "candidate_notes": [],
            "schedule_rules": [],
        }


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    token: str = "",
) -> dict[str, Any]:
    headers: dict[str, str] = {"Accept": "application/json"}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


class Phase5BSyncAndHubTests(unittest.TestCase):
    def test_sync_config_validation(self) -> None:
        with self.assertRaises(ConfigError):
            load_settings(environ={"ENABLE_SYNC": "true"})
        with self.assertRaises(ConfigError):
            load_settings(environ={"SYNC_INTERVAL_S": "1"})
        settings = load_settings(
            environ={
                "ENABLE_SYNC": "true",
                "SYNC_SERVER_URL": "https://sync.example.com/",
                "SYNC_DEVICE_ID": "pi-living-room",
                "SYNC_DEVICE_TOKEN": "tok-test-only",
                "SYNC_INTERVAL_S": "30",
            }
        )
        self.assertTrue(settings.features.enable_sync)
        self.assertEqual(settings.sync_server_url, "https://sync.example.com")
        self.assertEqual(settings.sync_interval_s, 30)
        summary = settings.redacted_summary()
        self.assertTrue(summary["sync_configured"])
        self.assertNotIn("tok-test-only", str(summary))

    def test_schema_v5_outbox_and_worker_backoff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
            store.initialize()
            self.assertEqual(store.get_schema_version(), SCHEMA_VERSION)
            self.assertGreaterEqual(SCHEMA_VERSION, 5)

            eid = store.enqueue_sync_event(
                "session_summary",
                "sess-1",
                {"summary_text": "Warm synthetic check-in."},
            )
            self.assertEqual(len(store.list_pending_sync_events()), 1)

            transport = _FlakyTransport()
            worker = SyncWorker(
                store,
                device_id="dev-1",
                transport=transport,
                interval_s=10.0,
                max_backoff_s=80.0,
            )

            # Failure backs off exponentially and preserves outbox item.
            failed = worker.sync_once_blocking()
            self.assertFalse(failed.ok)
            self.assertEqual(worker.next_delay_s(), 20.0)
            self.assertEqual(len(store.list_pending_sync_events()), 1)

            # Recovery pushes, acks, pulls remote fact, advances cursor, and resets backoff.
            transport.fail = False
            ok = worker.sync_once_blocking()
            self.assertTrue(ok.ok)
            self.assertEqual(ok.pushed, 1)
            self.assertEqual(ok.acked, 1)
            self.assertEqual(ok.pulled_facts, 1)
            self.assertEqual(ok.new_cursor, "7")
            self.assertEqual(worker.next_delay_s(), 10.0)
            self.assertEqual(store.list_pending_sync_events(), [])
            self.assertEqual(store.get_patient_fact("favorite_tea"), "Chamomile")
            self.assertEqual(store.get_sync_state("dev-1")["last_pulled_cursor"], "7")
            self.assertEqual(transport.pushed_batches[0][0]["id"], eid)

    def test_end_to_end_sync_worker_with_hub_server_and_rbac(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dev_store = SQLiteMemoryStore(tmp_path / "device.db")
            dev_store.initialize()
            dev_store.start_session("s-sync", "terminal", "mock")
            cand_id = dev_store.add_memory_candidate(
                session_id="s-sync",
                proposed_key="garden_flower",
                category="interest",
                proposed_value="Roses",
            )
            dev_store.enqueue_sync_event(
                "memory_candidate",
                str(cand_id),
                {"proposed_key": "garden_flower", "proposed_value": "Roses"},
            )

            hub_store = HubStore(tmp_path / "hub.db")
            hub_store.initialize()
            hub_store.register_device(device_id="pi-01", raw_token="dev-secret-1", label="Living Room")
            hub_store.create_caregiver(
                user_id="cg-editor",
                email="editor@example.com",
                password="correct-horse-battery",
            )
            hub_store.grant_device_access(user_id="cg-editor", device_id="pi-01", access_role="editor")
            hub_store.create_caregiver(
                user_id="cg-viewer",
                email="viewer@example.com",
                password="viewer-password-123",
            )
            hub_store.grant_device_access(user_id="cg-viewer", device_id="pi-01", access_role="viewer")

            server = SyncHubServer(store=hub_store, host="127.0.0.1", port=0, token_secret="test-secret")
            server.start()
            try:
                # Invalid device token is rejected.
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    _http_json(f"{server.url}/api/sync/pull?device_id=pi-01", token="wrong")
                self.assertEqual(ctx.exception.code, 401)

                # Caregiver logins return signed tokens scoped by RBAC.
                editor_login = _http_json(
                    f"{server.url}/api/auth/login",
                    method="POST",
                    payload={"email": "editor@example.com", "password": "correct-horse-battery"},
                )
                viewer_login = _http_json(
                    f"{server.url}/api/auth/login",
                    method="POST",
                    payload={"email": "viewer@example.com", "password": "viewer-password-123"},
                )

                # Viewer can list devices but cannot push caregiver updates.
                devices_resp = _http_json(f"{server.url}/api/devices", token=viewer_login["token"])
                self.assertEqual(devices_resp["devices"][0]["device_id"], "pi-01")
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    _http_json(
                        f"{server.url}/api/devices/pi-01/updates",
                        method="POST",
                        token=viewer_login["token"],
                        payload={"kind": "patient_facts", "payload": {"fact_key": "k", "category": "c", "fact_value": "v"}},
                    )
                self.assertEqual(ctx.exception.code, 403)

                # Editor queues approved fact, candidate note, and schedule rule.
                for kind, payload in (
                    (
                        "patient_facts",
                        {
                            "fact_key": "garden_flower",
                            "category": "interest",
                            "fact_value": "Roses",
                            "source": "caregiver_approved",
                        },
                    ),
                    (
                        "candidate_notes",
                        {
                            "id": cand_id,
                            "status": "approved",
                            "caregiver_note": "Confirmed by daughter",
                        },
                    ),
                    (
                        "schedule_rules",
                        {
                            "rule_id": "daily-morning",
                            "task_type": "daily_checkin",
                            "target_frequency": "1/day",
                            "priority": 50,
                        },
                    ),
                ):
                    res = _http_json(
                        f"{server.url}/api/devices/pi-01/updates",
                        method="POST",
                        token=editor_login["token"],
                        payload={"kind": kind, "payload": payload},
                    )
                    self.assertTrue(res["ok"])

                # Device SyncWorker pushes outbox & pulls all 3 caregiver updates.
                worker = SyncWorker(
                    dev_store,
                    device_id="pi-01",
                    transport=HttpSyncTransport(server_url=server.url, device_token="dev-secret-1"),
                )
                result = worker.sync_once_blocking()
                self.assertTrue(result.ok)
                self.assertEqual(result.pushed, 1)
                self.assertEqual(result.acked, 1)
                self.assertEqual(result.pulled_facts, 1)
                self.assertEqual(result.pulled_candidate_notes, 1)
                self.assertEqual(result.pulled_schedule_rules, 1)

                self.assertEqual(dev_store.get_patient_fact("garden_flower"), "Roses")
                self.assertEqual(dev_store.list_memory_candidates(status="approved")[0]["caregiver_note"], "Confirmed by daughter")
                self.assertEqual(dev_store.list_schedule_rules()[0]["rule_id"], "daily-morning")
                self.assertEqual(len(hub_store.list_synced_events("pi-01")), 1)
            finally:
                server.stop()


if __name__ == "__main__":
    unittest.main()

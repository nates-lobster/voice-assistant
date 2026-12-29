"""Phase 5 unit tests: WebBridgeState, WebDisplayAdapter, local HTTP bridge, and config flags."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
import urllib.request
from pathlib import Path

from care_assistant.core.config import ConfigError, load_settings
from care_assistant.core.events import SessionState, TranscriptTurn
from care_assistant.display.composite import CompositeDisplayAdapter
from care_assistant.display.terminal import NoOpDisplayAdapter
from care_assistant.display.web import WebBridgeState, WebDisplayAdapter
from care_assistant.memory.sqlite_store import SQLiteMemoryStore
from care_assistant.tools.web_lookup import build_web_lookup_tools
from care_assistant.web.server import LocalWebBridgeServer


class Phase5Tests(unittest.TestCase):
    def test_config_validates_web_dashboard_settings(self) -> None:
        with self.assertRaises(ConfigError):
            load_settings(environ={"WEB_PORT": "99999"})
        settings = load_settings(
            environ={
                "ENABLE_WEB_DASHBOARD": "true",
                "WEB_HOST": "0.0.0.0",
                "WEB_PORT": "8899",
                "WEB_STATIC_DIR": "dist",
            }
        )
        self.assertTrue(settings.features.enable_web_dashboard)
        self.assertEqual(settings.web_host, "0.0.0.0")
        self.assertEqual(settings.web_port, 8899)
        self.assertEqual(settings.redacted_summary()["web_bridge"], "http://0.0.0.0:8899")

    def test_web_display_adapter_updates_bridge_snapshot_and_sse_queue(self) -> None:
        async def _scenario() -> None:
            bridge = WebBridgeState(app_name="demo-care")
            sub = bridge.subscribe()
            display = CompositeDisplayAdapter([NoOpDisplayAdapter(), WebDisplayAdapter(bridge)])

            await display.show_status(SessionState.LISTENING, "Mic ready")
            await display.show_transcript(TranscriptTurn("s-1", "user", "Hello there"))
            await display.show_notice("Saved note")

            snap = bridge.snapshot()
            self.assertEqual(snap["state"], "listening")
            self.assertEqual(snap["session_id"], "s-1")
            self.assertEqual(len(snap["recent_turns"]), 1)
            self.assertEqual(snap["recent_turns"][0]["text"], "Hello there")
            self.assertEqual(snap["notice"], "Saved note")

            # Subscriber received status, transcript, and notice SSE payloads.
            events = [sub.get_nowait(), sub.get_nowait(), sub.get_nowait()]
            self.assertTrue(events[0].startswith("event: status\n"))
            self.assertTrue(events[1].startswith("event: transcript\n"))
            self.assertTrue(events[2].startswith("event: notice\n"))
            bridge.unsubscribe(sub)

        asyncio.run(_scenario())

    def test_local_web_bridge_serves_sqlite_overview_review_and_facts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "assistant.db"
            static_dir = tmp_path / "dist"
            static_dir.mkdir()
            (static_dir / "index.html").write_text("<html><body>Dashboard</body></html>", encoding="utf-8")

            store = SQLiteMemoryStore(db_path)
            store.initialize()
            store.upsert_patient_fact("preferred_name", "identity", "Elena")
            store.start_session("sess-1", "wakeword:hey_jarvis", "gemini-live")
            store.append_transcript(TranscriptTurn("sess-1", "user", "I love strawberry jam."))
            store.end_session("sess-1")
            store.save_session_summary(
                {
                    "session_id": "sess-1",
                    "summary_text": "Warm brief chat. Non-diagnostic observation.",
                    "highlights": ["Mentioned jam"],
                    "indicators": {},
                    "analyzer_model": "local",
                }
            )
            cand_id = store.add_memory_candidate(
                session_id="sess-1",
                proposed_key="favorite_jam",
                category="preference",
                proposed_value="Strawberry jam",
                confidence="unverified",
            )

            bridge = WebBridgeState(app_name="test-app")
            received_actions: list[dict[str, object]] = []
            server = LocalWebBridgeServer(
                host="127.0.0.1",
                port=0,
                bridge_state=bridge,
                store=store,
                static_dir=static_dir,
                on_client_action=received_actions.append,
            )
            server.start()
            try:
                base = server.url

                # Static SPA shell serves cleanly.
                with urllib.request.urlopen(f"{base}/") as resp:
                    self.assertIn("Dashboard", resp.read().decode("utf-8"))

                # Overview reflects real SQLite counts.
                with urllib.request.urlopen(f"{base}/api/overview") as resp:
                    overview = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(overview["db_connected"])
                self.assertEqual(overview["counts"]["sessions"], 1)
                self.assertEqual(overview["counts"]["pending_candidates"], 1)
                self.assertEqual(overview["counts"]["verified_facts"], 1)

                # Approve & promote candidate via POST.
                req = urllib.request.Request(
                    f"{base}/api/memory/candidates/{cand_id}/review",
                    data=json.dumps(
                        {
                            "decision": "approved",
                            "caregiver_note": "Confirmed by family",
                            "promote_to_fact": True,
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req) as resp:
                    result = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(result["ok"])
                self.assertTrue(result["promoted"])
                self.assertEqual(store.get_patient_fact("favorite_jam"), "Strawberry jam")

                # Session detail returns summary & transcript.
                with urllib.request.urlopen(f"{base}/api/sessions/sess-1") as resp:
                    detail = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(detail["session"]["session_id"], "sess-1")
                self.assertEqual(detail["turns"][0]["text"], "I love strawberry jam.")

                # Tablet visual prompt updates SSE snapshot state.
                prompt_req = urllib.request.Request(
                    f"{base}/api/tablet/prompt",
                    data=json.dumps({"visual_prompt": {"title": "Words", "items": ["apple", "river"]}}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(prompt_req) as resp:
                    self.assertTrue(json.loads(resp.read().decode("utf-8"))["ok"])
                self.assertEqual(bridge.snapshot()["visual_prompt"]["title"], "Words")

                # Tablet touch action forwards to on_client_action callback.
                action_req = urllib.request.Request(
                    f"{base}/api/action",
                    data=json.dumps({"type": "start_session"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(action_req) as resp:
                    self.assertTrue(json.loads(resp.read().decode("utf-8"))["ok"])
                self.assertEqual(received_actions, [{"type": "start_session"}])
            finally:
                server.stop()

    def test_web_lookup_tools_declare_expected_schemas(self) -> None:
        tools = {t.name: t for t in build_web_lookup_tools()}
        self.assertEqual(set(tools.keys()), {"get_local_weather", "lookup_web_topic", "search_images"})
        self.assertIn("location", tools["get_local_weather"].to_function_declaration()["parameters"]["properties"])
        self.assertIn("topic", tools["lookup_web_topic"].to_function_declaration()["parameters"]["properties"])


if __name__ == "__main__":
    unittest.main()

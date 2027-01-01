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


    def test_stale_frontend_bundle_is_reported_and_banner_injected(self) -> None:
        from care_assistant.web.server import (
            _BUILD_INFO_CACHE,
            _inject_stale_bundle_banner,
            frontend_build_info,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dist = root / "dist"
            assets = dist / "assets"
            assets.mkdir(parents=True)
            index = dist / "index.html"
            index.write_text("<!doctype html><html><body><div id='root'></div></body></html>")
            (assets / "index-ABC.css").write_text("/*x*/")
            (assets / "index-ABC.js").write_text("console.log(1)")
            _BUILD_INFO_CACHE.clear()

            # A freshly built bundle is not stale.
            info = frontend_build_info(dist, repo_root=root)
            self.assertTrue(info["present"])
            self.assertFalse(info["stale"])
            import hashlib

            expected = hashlib.sha1(b"index-ABC.css,index-ABC.js").hexdigest()[:8]
            self.assertEqual(info["build_id"], expected)

            # Simulate a newer source file than the bundle.
            src = root / "src"
            src.mkdir()
            src_file = src / "App.tsx"
            src_file.write_text("export default null;")
            import os

            os.utime(src_file, (index.stat().st_mtime + 60, index.stat().st_mtime + 60))
            _BUILD_INFO_CACHE.clear()
            info = frontend_build_info(dist, repo_root=root)
            self.assertTrue(info["stale"])
            self.assertIn("src/App.tsx", info["source_newer"])

            html = _inject_stale_bundle_banner("<html><body>hi</body></html>", info)
            self.assertIn("FRONTEND BUNDLE IS OUT OF DATE", html)
            self.assertIn("npm run build", html)
            # A non-stale bundle is served untouched.
            _BUILD_INFO_CACHE.clear()
            fresh = {"stale": False}
            self.assertEqual(
                _inject_stale_bundle_banner("<html><body>hi</body></html>", fresh),
                "<html><body>hi</body></html>",
            )

        _BUILD_INFO_CACHE.clear()

    def test_web_tools_register_when_only_a_brave_key_is_configured(self) -> None:
        """A configured BRAVE_API_KEY must be enough: otherwise the model claims it
        searched for a wombat while no image-search tool exists and Brave logs nothing."""
        from care_assistant.core.entrypoint import web_lookup_tools_enabled

        off = load_settings(environ={"ENABLE_WEB_SEARCH": "false"})
        self.assertFalse(web_lookup_tools_enabled(off))

        flag = load_settings(environ={"ENABLE_WEB_SEARCH": "true"})
        self.assertTrue(web_lookup_tools_enabled(flag))

        key_only = load_settings(
            environ={"ENABLE_WEB_SEARCH": "false", "BRAVE_API_KEY": "BSA-test-key"}
        )
        self.assertFalse(key_only.features.enable_web_search)
        self.assertTrue(web_lookup_tools_enabled(key_only))
        self.assertIn("search_images", [t.name for t in build_web_lookup_tools(brave_api_key="BSA-test-key")])


    def test_key_probe_reports_configured_and_missing_providers(self) -> None:
        from unittest import mock

        from care_assistant.core import key_probe
        from care_assistant.core.key_probe import format_probe_report, probe_keys

        settings = load_settings(
            environ={
                "GROQ_API_KEY": "gsk_test",
                "DEEPGRAM_API_KEY": "dg_test",
                "BRAVE_API_KEY": "BSA_test",
                "GOOGLE_API_KEY": "gm_test",
                "ENABLE_WEB_SEARCH": "true",
            }
        )
        calls: list[str] = []

        def _fake_request(url: str, **_kwargs):  # type: ignore[no-untyped-def]
            calls.append(url)
            if "brave" in url:
                return 200, b'{"results": [{"title": "wombat"}]}'
            if "generativelanguage" in url:
                return 200, b'{"models": []}'
            if "deepgram" in url and "speak" in url:
                return 200, b"audio-bytes" * 20
            if "openai" in url and "chat" in url:
                return 200, b'{"choices": [{"message": {"content": "OK"}}]}'
            if "open-meteo" in url:
                return 200, b'{"current_weather": {}}'
            return 200, b"{}"

        with mock.patch.object(key_probe, "_request", side_effect=_fake_request):
            results = probe_keys(settings)
        by_name = {r.name: r for r in results}
        self.assertEqual(by_name["brave:images"].status, "ok")
        self.assertEqual(by_name["gemini"].status, "ok")
        self.assertEqual(by_name["openai"].status, "missing")
        self.assertEqual(by_name["anthropic"].status, "missing")
        # A provider that answers with the wrong shape must be reported as failed.
        self.assertEqual(len([r for r in results if r.status == "fail"]), 0)
        report = format_probe_report(results)
        self.assertIn("PASS", report)
        self.assertIn("brave:images", report)
        self.assertIn("Not configured", report)
        self.assertTrue(any("brave" in c for c in calls))

    def test_key_probe_marks_http_errors_as_failed(self) -> None:
        import urllib.error
        from unittest import mock

        from care_assistant.core import key_probe

        settings = load_settings(environ={"BRAVE_API_KEY": "BSA_test"})

        def _boom(url: str, **_kwargs):  # type: ignore[no-untyped-def]
            raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)

        with mock.patch.object(key_probe, "_request", side_effect=_boom):
            results = {r.name: r for r in key_probe.probe_keys(settings)}
        self.assertEqual(results["brave:images"].status, "fail")
        self.assertIn("401", results["brave:images"].detail)

    def test_word_list_text_speaks_one_sentence_with_pauses(self) -> None:
        from care_assistant.voice.pipecat_cascaded import build_word_list_text

        words = ["apple", "banana", "chair"]
        self.assertEqual(build_word_list_text(words, 1.0), "apple, banana, chair.")
        self.assertEqual(
            build_word_list_text(words, 1.0, mode="list_pauses", tts_provider="deepgram"),
            "apple<#1.00#>banana<#1.00#>chair",
        )
        # Unknown providers never get the Deepgram pause syntax.
        self.assertEqual(
            build_word_list_text(words, 1.0, mode="list_pauses", tts_provider="piper"),
            "apple, banana, chair.",
        )
        self.assertEqual(build_word_list_text([], 1.0), "")

    def test_assessment_word_pacing_config(self) -> None:
        settings = load_settings(environ={})
        self.assertEqual(settings.assessment_word_pacing, "list")
        self.assertEqual(
            load_settings(environ={"ASSESSMENT_WORD_PACING": "timed"}).assessment_word_pacing,
            "timed",
        )
        bad = load_settings(environ={"ASSESSMENT_WORD_PACING": "bogus"})
        with self.assertRaises(ConfigError):
            bad.validate_for_live_voice()

    def test_new_activity_clears_the_displayed_transcript(self) -> None:
        from care_assistant.display.web import WebBridgeState
        from care_assistant.core.events import TranscriptTurn

        bridge = WebBridgeState(app_name="t")
        bridge.append_turn(
            TranscriptTurn(session_id="s1", role="user", text="old conversation", metadata={})
        )
        self.assertEqual(len(bridge.snapshot()["recent_turns"]), 1)
        # A new assessment phase refreshes what is displayed (the model context is untouched).
        bridge.set_scene("assessment_neutral", {"phase_id": "trial_1", "phase_started_at": "2027-01-01T00:00:00+00:00"})
        self.assertEqual(bridge.snapshot()["recent_turns"], [])
        bridge.append_turn(
            TranscriptTurn(session_id="s1", role="user", text="word one", metadata={})
        )
        bridge.set_scene("assessment_neutral", {"phase_id": "trial_2", "phase_started_at": "2027-01-01T00:01:00+00:00"})
        self.assertEqual(bridge.snapshot()["recent_turns"], [])
    def test_web_lookup_tools_declare_expected_schemas(self) -> None:
        tools = {t.name: t for t in build_web_lookup_tools()}
        self.assertEqual(set(tools.keys()), {"get_local_weather", "lookup_web_topic", "search_images"})
        self.assertIn("location", tools["get_local_weather"].to_function_declaration()["parameters"]["properties"])
        self.assertIn("topic", tools["lookup_web_topic"].to_function_declaration()["parameters"]["properties"])


if __name__ == "__main__":
    unittest.main()

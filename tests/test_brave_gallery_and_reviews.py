"""Tests for Brave Search integration, local Caregiver Gallery, and urgent-first review cards."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from care_assistant.analysis.post_session import (
    NON_DIAGNOSTIC_NOTICE,
    LocalTranscriptSummaryAnalyzer,
    enforce_non_diagnostic_guardrails,
)
from care_assistant.core.events import TranscriptTurn
from care_assistant.display.web import WebBridgeState
from care_assistant.memory.sqlite_store import SQLiteMemoryStore
from care_assistant.tools.home_commands import build_home_command_tools
from care_assistant.tools.web_lookup import (
    build_web_lookup_tools,
    extract_youtube_id,
    fetch_brave_images,
    fetch_brave_llm_context,
    fetch_brave_videos,
)
from care_assistant.web.server import LocalWebBridgeServer


class _FakeDisplay:
    def __init__(self) -> None:
        self.scenes: list[tuple[str, dict]] = []

    async def show_scene(self, scene: str, payload: dict) -> None:
        self.scenes.append((scene, payload))


class BraveSearchTests(unittest.TestCase):
    def test_extract_youtube_id_variants(self) -> None:
        self.assertEqual(extract_youtube_id("https://www.youtube.com/watch?v=xNN7iTA57jM"), "xNN7iTA57jM")
        self.assertEqual(extract_youtube_id("https://youtu.be/bn9F19Hi1Lk?t=30"), "bn9F19Hi1Lk")
        self.assertEqual(extract_youtube_id("https://youtube.com/shorts/Qm846KdZN_c"), "Qm846KdZN_c")
        self.assertEqual(extract_youtube_id("https://www.youtube-nocookie.com/embed/L_LUpnjgPso"), "L_LUpnjgPso")
        self.assertIsNone(extract_youtube_id("https://vimeo.com/123456"))
        self.assertIsNone(extract_youtube_id("not-a-url"))

    def test_fetch_brave_endpoints_pass_safesearch_and_key(self) -> None:
        captured: list[tuple[str, str]] = []

        def fake_get(url: str, api_key: str, *, timeout_s: float = 6.0) -> dict:
            captured.append((url, api_key))
            if "/llm/context" in url:
                return {
                    "grounding": {
                        "generic": [
                            {
                                "title": "American Robin",
                                "url": "https://www.allaboutbirds.org/guide/American_Robin",
                                "snippets": ["American robins are familiar songbirds across North America."],
                            }
                        ]
                    }
                }
            if "/images/search" in url:
                return {
                    "results": [
                        {
                            "title": "Blue Hydrangea",
                            "url": "https://example.com/hydrangeas",
                            "thumbnail": {"src": "https://imgs.search.brave.com/thumb.jpg"},
                            "properties": {"url": "https://example.com/full.jpg"},
                            "meta_url": {"hostname": "www.example.com"},
                        }
                    ]
                }
            if "/videos/search" in url:
                return {
                    "results": [
                        {
                            "title": "Peaceful Birdsong",
                            "url": "https://www.youtube.com/watch?v=Qm846KdZN_c",
                            "description": "Garden birds singing softly.",
                            "thumbnail": {"src": "https://imgs.search.brave.com/vid.jpg"},
                            "video": {"duration": "15:00", "creator": "Nature Cam", "publisher": "YouTube"},
                        },
                        {
                            "title": "Skipped Non-YouTube",
                            "url": "https://vimeo.com/9999999",
                        },
                    ]
                }
            return {}

        with patch("care_assistant.tools.web_lookup._brave_get_json", side_effect=fake_get):
            ctx = fetch_brave_llm_context("American robin", "test-key")
            imgs = fetch_brave_images("blue hydrangea", "test-key", count=4)
            vids = fetch_brave_videos("garden birds", "test-key", count=4)

        self.assertTrue(ctx["found"])
        self.assertEqual(ctx["source"], "Brave Search")
        self.assertEqual(ctx["sources"][0]["source"], "allaboutbirds.org")

        self.assertEqual(len(imgs), 1)
        self.assertEqual(imgs[0]["image_url"], "https://imgs.search.brave.com/thumb.jpg")
        self.assertEqual(imgs[0]["full_url"], "https://example.com/full.jpg")
        self.assertEqual(imgs[0]["source"], "example.com")

        self.assertEqual(len(vids), 1)
        self.assertEqual(vids[0]["embed_url"], "https://www.youtube-nocookie.com/embed/Qm846KdZN_c")
        self.assertEqual(vids[0]["creator"], "Nature Cam")

        for url, key in captured:
            self.assertEqual(key, "test-key")
            self.assertIn("safesearch=strict", url)

    def test_lookup_web_topic_prefers_brave_and_falls_back_to_wikipedia(self) -> None:
        topic_cards: list[dict] = []

        async def on_topic(card: dict) -> None:
            topic_cards.append(card)

        tools = {
            t.name: t
            for t in build_web_lookup_tools(brave_api_key="brave-key", on_topic_card=on_topic)
        }
        brave_payload = {
            "found": True,
            "title": "Oregon Coast",
            "summary": "The Oregon Coast stretches along the Pacific Ocean.",
            "source": "Brave Search",
            "sources": [{"title": "Visit Oregon", "url": "https://traveloregon.com", "source": "traveloregon.com"}],
        }
        with patch("care_assistant.tools.web_lookup.fetch_brave_llm_context", return_value=brave_payload):
            res = asyncio.run(tools["lookup_web_topic"].handler({"topic": "Oregon coast"}))
        self.assertTrue(res["found"])
        self.assertEqual(res["source"], "Brave Search")
        self.assertEqual(topic_cards[-1]["web_card"]["title"], "Oregon Coast")

        wiki_payload = {
            "found": True,
            "title": "Oregon Coast",
            "summary": "Fallback summary from Wikipedia.",
            "source": "Wikipedia",
        }
        with (
            patch(
                "care_assistant.tools.web_lookup.fetch_brave_llm_context",
                side_effect=urllib.error.URLError("offline"),
            ),
            patch("care_assistant.tools.web_lookup._fetch_topic_summary", return_value=wiki_payload),
        ):
            res_fb = asyncio.run(tools["lookup_web_topic"].handler({"topic": "Oregon coast"}))
        self.assertTrue(res_fb["found"])
        self.assertEqual(res_fb["source"], "Wikipedia")

    def test_search_images_prefers_caregiver_gallery_over_brave(self) -> None:
        shown: list[dict] = []

        async def on_images(card: dict) -> None:
            shown.append(card)

        def gallery_lookup(kind: str, query: str) -> list[dict]:
            if kind == "image" and "beach" in query.lower():
                return [{"id": "img1", "title": "Kids at the beach", "description": "Summer trip"}]
            return []

        tools = {
            t.name: t
            for t in build_web_lookup_tools(
                brave_api_key="brave-key",
                gallery_lookup=gallery_lookup,
                on_images_card=on_images,
            )
        }
        with patch("care_assistant.tools.web_lookup.fetch_brave_images") as mock_brave:
            res = asyncio.run(tools["search_images"].handler({"query": "beach"}))
        mock_brave.assert_not_called()
        self.assertEqual(res["source"], "gallery")
        self.assertEqual(shown[-1]["images"]["items"][0]["image_url"], "/api/gallery/img1/media")

        with patch(
            "care_assistant.tools.web_lookup.fetch_brave_images",
            return_value=[{"id": "b0", "title": "Red Cardinal", "image_url": "https://img/cardinal.jpg"}],
        ) as mock_brave:
            res_web = asyncio.run(tools["search_images"].handler({"query": "cardinal"}))
        mock_brave.assert_called_once()
        self.assertEqual(res_web["source"], "brave")
        self.assertEqual(shown[-1]["images"]["source"], "Brave Images")


class HomeCommandsGalleryPriorityTests(unittest.TestCase):
    def test_play_music_and_videos_check_gallery_then_brave_then_offline(self) -> None:
        display = _FakeDisplay()

        def gallery_lookup(kind: str, query: str) -> list[dict]:
            if kind == "music" and "chopin" in query.lower():
                return [{"id": "mus1", "title": "Chopin Nocturne", "description": "Uploaded MP3"}]
            if kind == "video" and "maya" in query.lower():
                return [{"id": "vid1", "title": "Maya Piano Recital", "description": "Family video"}]
            if kind == "image":
                return [{"id": "pic1", "title": "Family Picnic", "description": "Park photo"}]
            return []

        brave_calls: list[str] = []

        def fake_video_search(query: str) -> list[dict]:
            brave_calls.append(query)
            return [
                {
                    "id": "yt-abc12345678",
                    "title": f"Result for {query}",
                    "embed_url": "https://www.youtube-nocookie.com/embed/abc12345678",
                    "watch_url": "https://www.youtube.com/watch?v=abc12345678",
                    "source": "YouTube",
                }
            ]

        tools = {
            t.name: t
            for t in build_home_command_tools(
                display,
                gallery_lookup=gallery_lookup,
                brave_api_key="brave-key",
                video_searcher=fake_video_search,
            )
        }

        # Gallery music wins over Brave and ambient tracks.
        r_mus = asyncio.run(tools["play_music"].handler({"action": "play", "query": "Chopin"}))
        self.assertEqual(r_mus["source"], "gallery")
        self.assertEqual(display.scenes[-1][0], "media")
        self.assertEqual(display.scenes[-1][1]["media"]["track"]["audio_url"], "/api/gallery/mus1/media")
        self.assertEqual(brave_calls, [])

        # Specific artist/song not in gallery uses Brave video search.
        r_song = asyncio.run(tools["play_music"].handler({"action": "play", "query": "Frank Sinatra Fly Me to the Moon"}))
        self.assertEqual(r_song["source"], "youtube_search")
        self.assertEqual(display.scenes[-1][0], "video")
        self.assertEqual(len(brave_calls), 1)

        # Ambient mood request stays completely offline.
        r_amb = asyncio.run(tools["play_music"].handler({"action": "play", "query": "soft rain"}))
        self.assertEqual(r_amb["track"], "Windowpane Rain")
        self.assertEqual(display.scenes[-1][0], "media")
        self.assertEqual(len(brave_calls), 1)

        # Gallery video wins over Brave.
        r_vid = asyncio.run(tools["show_videos"].handler({"topic": "Maya recital"}))
        self.assertEqual(r_vid["source"], "gallery")
        self.assertEqual(display.scenes[-1][1]["video"]["selected"]["local_url"], "/api/gallery/vid1/media")

        # show_gallery renders images cleanly.
        r_gal = asyncio.run(tools["show_gallery"].handler({"kind": "image", "query": "picnic"}))
        self.assertTrue(r_gal["found"])
        self.assertEqual(display.scenes[-1][0], "images")
        self.assertEqual(display.scenes[-1][1]["images"]["items"][0]["id"], "pic1")


class SummaryAndReviewItemsTests(unittest.TestCase):
    def test_conversation_summary_omits_disclaimer_and_redacts_clinical_claims(self) -> None:
        cleaned = enforce_non_diagnostic_guardrails(
            {
                "session_id": "s1",
                "summary_text": "Speaker felt tired. Definitely not diagnosed with anything.",
                "highlights": ["Chatted about garden"],
                "indicators": {},
            }
        )
        self.assertNotIn(NON_DIAGNOSTIC_NOTICE, cleaned["summary_text"])
        self.assertIn("[redacted non-diagnostic boundary]", cleaned["summary_text"])
        self.assertTrue(cleaned["indicators"]["non_diagnostic"])

    def test_local_analyzer_prioritizes_review_items_urgent_first(self) -> None:
        analyzer = LocalTranscriptSummaryAnalyzer()
        turns = [
            TranscriptTurn(session_id="s1", role="user", text="My granddaughter Maya started college."),
            TranscriptTurn(session_id="s1", role="user", text="I felt a bit dizzy this morning."),
            TranscriptTurn(session_id="s1", role="user", text="I slipped in the hallway earlier."),
            TranscriptTurn(
                session_id="s1",
                role="assistant",
                text="Please drink some water and let your caregiver know if you feel unsteady.",
            ),
        ]
        summary = asyncio.run(
            analyzer.analyze(
                session_id="s1",
                turns=turns,
                checkins=[{"category": "mood", "response_text": "Feeling calm now."}],
            )
        )
        self.assertNotIn(NON_DIAGNOSTIC_NOTICE, summary["summary_text"])
        items = summary["review_items"]
        self.assertGreaterEqual(len(items), 4)
        self.assertEqual(items[0]["urgency"], "urgent")
        self.assertEqual(items[1]["urgency"], "high")
        ranks = {"urgent": 0, "high": 1, "medium": 2, "low": 3}
        self.assertEqual([ranks[i["urgency"]] for i in items], sorted(ranks[i["urgency"]] for i in items))


class WebBridgeGalleryAndReviewApiTests(unittest.TestCase):
    def test_gallery_upload_range_delete_and_review_actions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "test.db"
            gallery_dir = root / "gallery"
            store = SQLiteMemoryStore(db_path)
            store.initialize()
            store.start_session(session_id="s1", trigger_source="terminal", model_name="test-model")
            low_id = store.add_review_item(
                session_id="s1",
                kind="wellness_note",
                urgency="low",
                title="Low note",
                detail="Calm afternoon.",
            )
            urgent_id = store.add_review_item(
                session_id="s1",
                kind="concern",
                urgency="urgent",
                title="Urgent fall note",
                detail="Mentioned slipping.",
            )

            bridge_state = WebBridgeState(app_name="test-app")
            server = LocalWebBridgeServer(
                host="127.0.0.1",
                port=0,
                bridge_state=bridge_state,
                store=store,
                gallery_dir=gallery_dir,
            )
            server.start()
            base = server.url
            try:
                # Upload raw bytes
                upload_url = f"{base}/api/gallery/upload?kind=music&title=Test+Song&description=Soft+tune&tags=piano&filename=song.mp3"
                req = urllib.request.Request(
                    upload_url,
                    data=b"0123456789ABCDEF",
                    headers={"Content-Type": "audio/mpeg"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    uploaded = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(uploaded["ok"])
                item_id = uploaded["item"]["id"]

                # List gallery
                with urllib.request.urlopen(f"{base}/api/gallery", timeout=5) as resp:
                    listed = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(listed["items"]), 1)
                self.assertEqual(listed["items"][0]["title"], "Test Song")

                # Byte-range request returns 206 Partial Content
                range_req = urllib.request.Request(
                    f"{base}/api/gallery/{item_id}/media",
                    headers={"Range": "bytes=0-3"},
                )
                with urllib.request.urlopen(range_req, timeout=5) as resp:
                    self.assertEqual(resp.status, 206)
                    self.assertEqual(resp.read(), b"0123")
                    self.assertEqual(resp.headers.get("Content-Range"), "bytes 0-3/16")

                # Push scene to tablet
                scene_req = urllib.request.Request(
                    f"{base}/api/tablet/scene",
                    data=json.dumps({"scene": "images", "scene_payload": {"images": {"query": "Family", "items": []}}}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(scene_req, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                self.assertEqual(bridge_state.snapshot()["scene"], "images")

                # Overview returns urgent-first review items & counts
                with urllib.request.urlopen(f"{base}/api/overview", timeout=5) as resp:
                    ov = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(ov["counts"]["gallery_items"], 1)
                self.assertEqual(ov["counts"]["pending_review_items"], 2)
                self.assertEqual(ov["counts"]["urgent_review_items"], 1)
                self.assertEqual([r["id"] for r in ov["review_items"]], [urgent_id, low_id])

                # Resolve urgent review item
                act_req = urllib.request.Request(
                    f"{base}/api/review-items/{urgent_id}/action",
                    data=json.dumps({"status": "resolved", "caregiver_note": "Called and confirmed okay."}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(act_req, timeout=5) as resp:
                    self.assertTrue(json.loads(resp.read().decode("utf-8"))["ok"])

                with urllib.request.urlopen(f"{base}/api/review-items?status=pending", timeout=5) as resp:
                    pending = json.loads(resp.read().decode("utf-8"))["items"]
                self.assertEqual([r["id"] for r in pending], [low_id])

                # Delete gallery item removes DB row and file
                del_req = urllib.request.Request(f"{base}/api/gallery/{item_id}", method="DELETE")
                with urllib.request.urlopen(del_req, timeout=5) as resp:
                    self.assertTrue(json.loads(resp.read().decode("utf-8"))["ok"])
                self.assertEqual(store.list_gallery_items(), [])
            finally:
                server.stop()

    def test_fact_review_verify_contextualize_reject_and_session_context(self) -> None:
        from care_assistant.core.config import load_settings
        from care_assistant.core.orchestrator import SessionOrchestrator

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "test.db"
            store = SQLiteMemoryStore(db_path)
            store.initialize()
            store.start_session(session_id="s1", trigger_source="terminal", model_name="test-model")

            true_id = store.add_review_item(
                session_id="s1",
                kind="fact_review",
                urgency="medium",
                title="Dinner preference",
                detail='Speaker said: "I love Friday cheese pizza"',
            )
            hallucination_id = store.add_review_item(
                session_id="s1",
                kind="fact_review",
                urgency="medium",
                title="Cousins on porch",
                detail='Speaker said: "My cousins are sitting on the porch right now"',
            )
            misheard_id = store.add_review_item(
                session_id="s1",
                kind="fact_review",
                urgency="medium",
                title="Misheard detail",
                detail='Speaker said: "Background TV noise"',
            )

            bridge_state = WebBridgeState(app_name="test-app")
            server = LocalWebBridgeServer(
                host="127.0.0.1",
                port=0,
                bridge_state=bridge_state,
                store=store,
            )
            server.start()
            base = server.url
            try:
                # 1. Verify (True) promotes into patient_facts
                verify_req = urllib.request.Request(
                    f"{base}/api/review-items/{true_id}/action",
                    data=json.dumps({"status": "verified", "caregiver_note": "Confirmed favorite"}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(verify_req, timeout=5) as resp:
                    verify_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(verify_res["promoted"])
                facts = store.list_patient_facts()
                self.assertTrue(any("Friday cheese pizza" in f["fact_value"] for f in facts))

                # 2. Add Context saves empathetic guidance WITHOUT adding to patient_facts
                ctx_req = urllib.request.Request(
                    f"{base}/api/review-items/{hallucination_id}/action",
                    data=json.dumps(
                        {
                            "status": "contextualized",
                            "caregiver_note": "Recurring hallucination; validate feelings gently without refuting.",
                        }
                    ).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(ctx_req, timeout=5) as resp:
                    ctx_res = json.loads(resp.read().decode("utf-8"))
                self.assertFalse(ctx_res["promoted"])
                self.assertFalse(any("porch" in f["fact_value"].lower() for f in store.list_patient_facts()))
                cands = store.list_memory_candidates(status="contextualized")
                self.assertEqual(len(cands), 1)
                self.assertIn("without refuting", cands[0]["caregiver_note"])

                # 3. Reject marks rejected and leaves facts & contextualized guidance untouched
                rej_req = urllib.request.Request(
                    f"{base}/api/review-items/{misheard_id}/action",
                    data=json.dumps({"status": "rejected", "caregiver_note": "TV audio"}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(rej_req, timeout=5) as resp:
                    rej_res = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(rej_res["status"], "rejected")
                self.assertEqual(len(store.list_patient_facts()), 1)
                self.assertEqual(len(store.list_memory_candidates(status="contextualized")), 1)
            finally:
                server.stop()

            # 4. Orchestrator injects contextualized caregiver guidance into next session prompt
            settings = load_settings(
                env_file=None,
                environ={"ENABLE_MEMORY": "true", "PROMPTS_DIR": "prompts"},
            )

            class _StubVoice:
                async def start(self, **kwargs) -> None:
                    return None

                async def stop(self) -> None:
                    return None

                async def set_paused(self, paused: bool) -> None:
                    return None

            class _StubTrigger:
                async def start(self, callback) -> None:
                    return None

                async def stop(self) -> None:
                    return None

            orch = SessionOrchestrator(
                settings=settings,
                voice=_StubVoice(),
                trigger=_StubTrigger(),
                display=_FakeDisplay(),
                memory=store,
            )
            ctx_prompt = orch._build_session_context()
            self.assertIn("Caregiver guidance for recurring perceptions, hallucinations", ctx_prompt)
            self.assertIn("validate feelings gently without refuting", ctx_prompt)


if __name__ == "__main__":
    unittest.main()

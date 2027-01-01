"""Unit tests for Phase 5A WebDisplayAdapter (HTTP + SSE kiosk) and CompositeDisplayAdapter."""

from __future__ import annotations

import asyncio
import json
import unittest

from care_assistant.core.events import SessionState, TranscriptTurn
from care_assistant.display import CompositeDisplayAdapter, WebDisplayAdapter
from care_assistant.display.terminal import NoOpDisplayAdapter


async def _http_request(
    port: int,
    method: str,
    path: str,
    body: bytes = b"",
) -> tuple[str, bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        headers = f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        if body:
            headers += f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
        headers += "Connection: close\r\n\r\n"
        writer.write(headers.encode("latin-1") + body)
        await writer.drain()
        raw = await reader.read()
        head, _, payload = raw.partition(b"\r\n\r\n")
        status_line = head.decode("latin-1").splitlines()[0]
        return status_line, payload
    finally:
        writer.close()
        await writer.wait_closed()


class Phase5AWebDisplayTests(unittest.TestCase):
    def test_web_display_serves_kiosk_state_and_receives_actions(self) -> None:
        async def _scenario() -> None:
            actions: list[dict] = []

            async def _on_action(action: dict) -> None:
                actions.append(action)

            display = WebDisplayAdapter(
                host="127.0.0.1",
                port=0,
                app_name="test-care",
                on_client_action=_on_action,
            )
            await display.start()
            try:
                status, html = await _http_request(display.bound_port, "GET", "/")
                self.assertIn("200 OK", status)
                self.assertIn(b"test-care", html)

                await display.show_status(SessionState.LISTENING, "Listening...")
                await display.show_transcript(
                    TranscriptTurn(session_id="s1", role="assistant", text="Hello there!")
                )
                await display.show_scene(
                    "choices",
                    {"options": [{"id": "yes", "label": "Yes"}, {"id": "later", "label": "Later"}]},
                )

                status, body = await _http_request(display.bound_port, "GET", "/api/state")
                self.assertIn("200 OK", status)
                snap = json.loads(body.decode("utf-8"))
                self.assertEqual(snap["state"], "listening")
                self.assertEqual(snap["scene"], "choices")
                self.assertEqual(len(snap["recent_turns"]), 1)
                self.assertEqual(len(snap["scene_payload"]["options"]), 2)

                # Reserved Phase 6+ call scene is accepted cleanly.
                await display.show_scene("incoming_call", {"caller": "Daughter"})
                self.assertEqual(display.snapshot()["scene"], "incoming_call")

                # Client touch action POST forwards to callback.
                action_body = json.dumps({"type": "choice_selected", "id": "yes"}).encode("utf-8")
                status, resp = await _http_request(
                    display.bound_port,
                    "POST",
                    "/api/action",
                    body=action_body,
                )
                self.assertIn("200 OK", status)
                self.assertEqual(json.loads(resp.decode("utf-8")), {"ok": True})
                self.assertEqual(actions, [{"type": "choice_selected", "id": "yes"}])

                # Unknown route returns 404.
                status, _ = await _http_request(display.bound_port, "GET", "/nope")
                self.assertIn("404", status)
            finally:
                await display.stop()

        asyncio.run(_scenario())

    def test_web_display_merges_streaming_turns_and_clears_on_new_session(self) -> None:
        async def _scenario() -> None:
            display = WebDisplayAdapter(host="127.0.0.1", port=0, app_name="test-care")
            await display.show_status(SessionState.LISTENING, "Listening...")
            await display.show_transcript(
                TranscriptTurn(session_id="s1", role="assistant", text="Hello", metadata={"streaming": True})
            )
            await display.show_transcript(
                TranscriptTurn(session_id="s1", role="assistant", text="Hello there", metadata={"streaming": True})
            )
            await display.show_transcript(
                TranscriptTurn(session_id="s1", role="assistant", text="Hello there")
            )
            turns = display.snapshot()["recent_turns"]
            self.assertEqual(len(turns), 1)
            self.assertEqual(turns[0]["text"], "Hello there")
            self.assertFalse(turns[0]["streaming"])

            # New session id starts a new dialog.
            await display.show_transcript(
                TranscriptTurn(session_id="s2", role="user", text="Good morning")
            )
            turns = display.snapshot()["recent_turns"]
            self.assertEqual(len(turns), 1)
            self.assertEqual(turns[0]["session_id"], "s2")

            # Waking from idle/ended also clears the dialog.
            await display.show_status(SessionState.ENDED, "Ended")
            await display.show_status(SessionState.CONNECTING, "Waking")
            self.assertEqual(display.snapshot()["recent_turns"], [])

        asyncio.run(_scenario())

    def test_composite_display_isolates_child_errors(self) -> None:
        async def _scenario() -> None:
            class _BrokenDisplay:
                async def show_status(self, state: SessionState, message: str = "") -> None:
                    raise RuntimeError("boom")

                async def show_transcript(self, turn: TranscriptTurn) -> None:
                    raise RuntimeError("boom")

                async def show_notice(self, message: str) -> None:
                    raise RuntimeError("boom")

            web = WebDisplayAdapter(host="127.0.0.1", port=0)
            comp = CompositeDisplayAdapter([_BrokenDisplay(), NoOpDisplayAdapter(), web])
            await comp.show_status(SessionState.RESPONDING, "Speaking...")
            await comp.show_scene("assessment_neutral", {"label": "Take your time"})
            snap = web.snapshot()
            self.assertEqual(snap["state"], "responding")
            self.assertEqual(snap["scene"], "assessment_neutral")

        asyncio.run(_scenario())

    def test_web_display_merges_user_chunks_and_ends_clear_the_dialog(self) -> None:
        async def _scenario() -> None:
            display = WebDisplayAdapter(host="127.0.0.1", port=0, app_name="test-care")
            await display.show_status(SessionState.LISTENING, "Listening...")

            for chunk in ["Hi", "Hi how", "Hi how are you"]:
                await display.show_transcript(
                    TranscriptTurn(
                        session_id="s1",
                        role="user",
                        text=chunk,
                        metadata={"streaming": True, "turn_id": "user-1"},
                    )
                )
            await display.show_transcript(
                TranscriptTurn(
                    session_id="s1",
                    role="user",
                    text="Hi how are you",
                    metadata={"streaming": False, "turn_id": "user-1"},
                )
            )
            await display.show_transcript(
                TranscriptTurn(
                    session_id="s1",
                    role="assistant",
                    text="I am well",
                    metadata={"streaming": False, "turn_id": "assistant-2"},
                )
            )
            # One row per turn: word chunks never become one line per word.
            rows = display.snapshot()["recent_turns"]
            self.assertEqual([r["text"] for r in rows], ["Hi how are you", "I am well"])
            self.assertEqual([r["role"] for r in rows], ["user", "assistant"])

            # Ending the conversation clears the dialog on screen.
            await display.show_status(SessionState.ENDED, "Ended")
            self.assertEqual(display.snapshot()["recent_turns"], [])
            self.assertEqual(display.snapshot()["session_id"], "s1")

        asyncio.run(_scenario())

    def test_kiosk_html_hides_scrollbars_everywhere(self) -> None:
        display = WebDisplayAdapter(host="127.0.0.1", port=0, app_name="test-care")
        html = display._load_index_html()
        self.assertIn("*::-webkit-scrollbar { width: 0; height: 0; display: none; }", html)
        self.assertIn(".caption::-webkit-scrollbar { display: none; }", html)


if __name__ == "__main__":
    unittest.main()

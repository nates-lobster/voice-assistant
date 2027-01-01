"""Phase 4D unit tests: touch-to-activate kiosk buttons and action routing."""

from __future__ import annotations

import asyncio
import json
import unittest
from pathlib import Path

from care_assistant.core.config import load_settings
from care_assistant.core.entrypoint import _create_orchestrator, get_tool_status_cue
from care_assistant.core.events import SessionEvent, SessionEventType, SessionState
from care_assistant.core.orchestrator import SessionOrchestrator
from care_assistant.display.web import WebDisplayAdapter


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


class _OrderRecordingVoice:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def start(self, session_id: str, system_prompt: str, tools=()) -> None:  # type: ignore[no-untyped-def]
        del session_id, system_prompt, tools
        self.log.append("voice.start")

    async def set_paused(self, paused: bool) -> None:
        self.log.append(f"voice.pause:{paused}")

    async def stop(self) -> None:
        self.log.append("voice.stop")


class _OrderRecordingTrigger:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def start(self, emit) -> None:  # type: ignore[no-untyped-def]
        del emit

    async def pause(self) -> None:
        self.log.append("trigger.pause")

    async def resume(self) -> None:
        self.log.append("trigger.resume")

    async def stop(self) -> None:
        pass


class _RecordingOrchestrator(SessionOrchestrator):
    def __init__(self, *args, **kwargs) -> None:  # type: ignore[no-untyped-def]
        super().__init__(*args, **kwargs)
        self.events: list[SessionEvent] = []

    async def handle_event(self, event: SessionEvent) -> None:
        self.events.append(event)
        await super().handle_event(event)


class Phase4DTouchKioskTests(unittest.TestCase):
    def test_kiosk_html_contains_touch_controls(self) -> None:
        async def _scenario() -> None:
            display = WebDisplayAdapter(host="127.0.0.1", port=0, app_name="test-care")
            await display.start()
            try:
                status, html = await _http_request(display.bound_port, "GET", "/")
                self.assertIn("200 OK", status)
                self.assertIn(b"Tap to Talk", html)
                self.assertIn(b"start_session", html)
                self.assertIn(b"pause_audio", html)
                self.assertIn(b"end_session", html)
                self.assertIn(b"Pause", html)
                self.assertIn(b"Resume", html)
                self.assertIn(b"End", html)
                self.assertIn(b"assessment_neutral", html)
                # The kiosk web display carries the same hard-coded assessment gate as the
                # React tablet screen: a Next/Done button plus the phase stepper.
                self.assertIn(b'id="assessment-actions"', html)
                self.assertIn(b'id="assessment-next-btn"', html)
                self.assertIn(b'id="phase-progress"', html)
                self.assertIn(b'id="phase-progress-fill"', html)
                self.assertIn(b"assessment_next", html)
                self.assertIn(b"assessment_continue", html)
                self.assertIn(b'id="mascot"', html)
                self.assertNotIn(b"idle-mascot", html)
                self.assertNotIn(b"active-mascot", html)
                self.assertIn(b"createJellyMascot", html)
                self.assertIn(b"sampleStatePose", html)
                self.assertIn(b"drawMorphEye", html)
                self.assertIn(b"drawMorphMouth", html)
                self.assertIn(b"ANIMATION_VARIANTS", html)
                self.assertIn(b"COLOR_THEMES", html)
                self.assertNotIn(b"playHum", html)
                self.assertNotIn(b"mute-btn", html)
                self.assertIn(b'role="button"', html)
            finally:
                await display.stop()

        asyncio.run(_scenario())

    def test_tool_status_cues_return_contextual_messages(self) -> None:
        self.assertIn("look that up", get_tool_status_cue("lookup_web_topic").lower())
        self.assertIn("weather", get_tool_status_cue("get_local_weather").lower())
        self.assertIn("notes", get_tool_status_cue("get_patient_fact").lower())
        self.assertIn("moment", get_tool_status_cue("unknown_tool_xyz").lower())

    def test_touch_actions_emit_events_and_keep_wakeword_handoff_order(self) -> None:
        async def _scenario() -> None:
            log: list[str] = []
            settings = load_settings(
                environ={"PROMPTS_DIR": str(Path("prompts")), "ENABLE_MEMORY": "false"}
            )
            display = WebDisplayAdapter(host="127.0.0.1", port=0)
            orch = _RecordingOrchestrator(
                settings,
                trigger=_OrderRecordingTrigger(log),
                display=display,
                voice=_OrderRecordingVoice(log),
            )
            display.on_client_action = orch.handle_client_action

            await display.start()
            try:
                body = json.dumps({"type": "start_session"}).encode("utf-8")
                status, _ = await _http_request(
                    display.bound_port, "POST", "/api/action", body
                )
                self.assertIn("200 OK", status)
                self.assertEqual(len(orch.events), 1)
                self.assertEqual(orch.events[0].event_type, SessionEventType.START_SESSION)
                self.assertEqual(orch.events[0].source, "display:touch")
                self.assertEqual(orch.state, SessionState.LISTENING)

                pause_body = json.dumps({"type": "pause_audio", "paused": True}).encode("utf-8")
                await _http_request(display.bound_port, "POST", "/api/action", pause_body)
                self.assertEqual(orch.events[-1].event_type, SessionEventType.PAUSE_AUDIO)
                self.assertEqual(orch.events[-1].source, "display:touch")
                self.assertTrue(orch.events[-1].metadata["paused"])
                self.assertEqual(orch.state, SessionState.PAUSED)

                resume_body = json.dumps({"type": "pause_audio", "paused": False}).encode("utf-8")
                await _http_request(display.bound_port, "POST", "/api/action", resume_body)
                self.assertFalse(orch.events[-1].metadata["paused"])
                self.assertEqual(orch.state, SessionState.LISTENING)

                end_body = json.dumps({"type": "end_session"}).encode("utf-8")
                await _http_request(display.bound_port, "POST", "/api/action", end_body)
                self.assertEqual(orch.events[-1].event_type, SessionEventType.END_SESSION)
                self.assertEqual(orch.events[-1].source, "display:touch")
                self.assertEqual(
                    log,
                    [
                        "trigger.pause",
                        "voice.start",
                        "voice.pause:True",
                        "voice.pause:False",
                        "voice.stop",
                        "trigger.resume",
                    ],
                )
            finally:
                await display.stop()

        asyncio.run(_scenario())

    def test_choice_selected_resolves_pending_choice_wait(self) -> None:
        async def _scenario() -> None:
            settings = load_settings(
                environ={"PROMPTS_DIR": str(Path("prompts")), "ENABLE_MEMORY": "false"}
            )
            display = WebDisplayAdapter(host="127.0.0.1", port=0)
            orch = SessionOrchestrator(
                settings,
                trigger=_OrderRecordingTrigger([]),
                display=display,
                voice=_OrderRecordingVoice([]),
            )
            display.on_client_action = orch.handle_client_action
            await display.start()
            try:
                wait_task = asyncio.create_task(orch.wait_for_choice(timeout_s=2.0))
                await asyncio.sleep(0)
                body = json.dumps(
                    {"type": "choice_selected", "id": "yes", "label": "Yes"}
                ).encode("utf-8")
                await _http_request(display.bound_port, "POST", "/api/action", body)
                choice = await wait_task
                self.assertEqual(choice, {"id": "yes", "label": "Yes"})
                timed_out = await orch.wait_for_choice(timeout_s=0.01)
                self.assertIsNone(timed_out)
            finally:
                await display.stop()

        asyncio.run(_scenario())

    def test_entrypoint_wires_web_touch_actions_to_orchestrator(self) -> None:
        async def _scenario() -> None:
            settings = load_settings(
                environ={
                    "PROMPTS_DIR": str(Path("prompts")),
                    "ENABLE_MEMORY": "false",
                    "ENABLE_DISPLAY_ADAPTER": "false",
                    "ENABLE_WEB_DISPLAY": "true",
                    "WEB_DISPLAY_HOST": "127.0.0.1",
                    "WEB_DISPLAY_PORT": "0",
                }
            )
            orch = _create_orchestrator(settings, dry_run=True)
            display = orch.display
            self.assertIsInstance(display, WebDisplayAdapter)
            assert isinstance(display, WebDisplayAdapter)
            await display.start()
            try:
                body = json.dumps({"type": "start_session"}).encode("utf-8")
                await _http_request(display.bound_port, "POST", "/api/action", body)
                self.assertEqual(orch.state, SessionState.LISTENING)
                self.assertIsNotNone(orch.active_session_id)
                end_body = json.dumps({"type": "end_session"}).encode("utf-8")
                await _http_request(display.bound_port, "POST", "/api/action", end_body)
                self.assertEqual(orch.state, SessionState.IDLE)
            finally:
                await display.stop()

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()

"""Unit tests for Phase 5C weather formatting, Phase 5D screen tools, and Phase 6 call hooks."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from typing import Any

from care_assistant.assessments.registry import load_assessment_protocols
from care_assistant.assessments.tools import build_assessment_tools
from care_assistant.comms import (
    CALL_SIGNAL_TYPES,
    CallSignalEnvelope,
    NoOpCallAdapter,
)
from care_assistant.display.tools import build_screen_tools
from care_assistant.display.web import WebDisplayAdapter
from care_assistant.memory.sqlite_store import SQLiteMemoryStore
from care_assistant.tools.web_lookup import format_weather_summary


class Phase5CDAndPhase6Tests(unittest.TestCase):
    def test_weather_summary_formatter_and_kiosk_setter(self) -> None:
        summary = format_weather_summary(
            {
                "found": True,
                "location": "Portland, Oregon, United States",
                "temperature_f": 61.4,
                "high_f": 67.2,
                "low_f": 49.8,
            }
        )
        self.assertEqual(summary, "Portland · 61°F · H:67° L:50°")
        self.assertEqual(format_weather_summary({"found": False}), "")

        async def _scenario() -> None:
            display = WebDisplayAdapter(host="127.0.0.1", port=0)
            await display.set_weather(summary)
            self.assertEqual(display.snapshot()["scene_payload"]["weather"], summary)

        asyncio.run(_scenario())

    def test_present_screen_choices_tool_with_tap_and_fallback(self) -> None:
        async def _scenario() -> None:
            display = WebDisplayAdapter(host="127.0.0.1", port=0)

            async def _fake_wait(timeout_s: float | None) -> dict[str, Any] | None:
                del timeout_s
                return {"id": "yes", "label": "Yes"}

            tools = {t.name: t for t in build_screen_tools(display, wait_for_choice=_fake_wait)}
            result = await tools["present_screen_choices"].handler(
                {
                    "prompt": "Would you like to play a quick word game?",
                    "options": ["Yes", "Maybe later"],
                    "wait_timeout_s": 5,
                }
            )
            self.assertTrue(result["shown"])
            self.assertEqual(result["selected"], {"id": "yes", "label": "Yes"})
            # Returns to active view cleanly after a tap.
            self.assertEqual(display.snapshot()["scene"], "active")

            # Without kiosk display attached, degrades gracefully to verbal mode.
            plain_tools = {t.name: t for t in build_screen_tools(object())}
            fallback = await plain_tools["present_screen_choices"].handler({"options": ["Yes", "No"]})
            self.assertFalse(fallback["shown"])

        asyncio.run(_scenario())

    def test_assessment_tools_emit_neutral_and_yes_no_display_policies(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
                store.initialize()
                store.start_session("s-cvlt", "terminal", "mock")
                protocols = load_assessment_protocols("assessments")
                self.assertIn("cvlt_style_v1", protocols)

                scenes: list[tuple[str, dict[str, Any]]] = []

                async def _on_scene(scene: str, payload: dict[str, Any]) -> None:
                    scenes.append((scene, payload))

                tools = {
                    t.name: t
                    for t in build_assessment_tools(
                        protocols,
                        store,
                        get_active_session_id=lambda: "s-cvlt",
                        get_session_turns=lambda: [],
                        on_phase_display=_on_scene,
                    )
                }

                start_res = await tools["start_assessment_run"].handler({"protocol_id": "cvlt_style_v1"})
                self.assertTrue(start_res["started"])
                self.assertEqual(scenes[0][0], "assessment_neutral")
                # The tablet gets hard-coded buttons + a phase stepper, not just text.
                first_payload = scenes[0][1]
                self.assertEqual(
                    first_payload["assessment_buttons"], {"next": True, "done": True}
                )
                self.assertEqual(first_payload["phase_index"], 0)
                self.assertGreaterEqual(first_payload["phase_total"], 5)
                self.assertEqual(len(first_payload["phase_steps"]), first_payload["phase_total"])
                self.assertIn("Press Done", first_payload["instruction"])

                await tools["finish_assessment_run"].handler(
                    {"run_id": start_res["run_id"], "status": "aborted"}
                )
                self.assertEqual(scenes[-1][0], "active")

        asyncio.run(_scenario())


    def test_model_cannot_advance_before_the_speaker_presses_done(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
                store.initialize()
                store.start_session("s-gate", "terminal", "mock")
                protocols = load_assessment_protocols("assessments")
                tools = {
                    t.name: t
                    for t in build_assessment_tools(
                        protocols,
                        store,
                        get_active_session_id=lambda: "s-gate",
                        get_session_turns=lambda: [],
                        set_assessment_hold=lambda _held: None,
                    )
                }
                start_res = await tools["start_assessment_run"].handler({"protocol_id": "cvlt_style_v1"})
                run_id = start_res["run_id"]

                # The model tries to move on while the speaker is still on this phase.
                early = await tools["advance_assessment_phase"].handler({"run_id": run_id})
                self.assertFalse(early["advanced"])
                self.assertTrue(early["waiting_for_speaker"])
                self.assertNotIn("error", early)

                # The speaker presses Done -> the gate opens and the phase advances.
                from care_assistant.assessments.tools import release_assessment_gate

                release_assessment_gate()
                later = await tools["advance_assessment_phase"].handler({"run_id": run_id})
                self.assertTrue(later["advanced"])
                self.assertEqual(later["protocol"]["phase_index"], 1)

                await tools["finish_assessment_run"].handler({"run_id": run_id, "status": "aborted"})

        asyncio.run(_scenario())


    def test_speaker_saying_they_are_done_also_opens_the_gate(self) -> None:
        from care_assistant.assessments.tools import release_assessment_gate
        from care_assistant.core.events import TranscriptTurn

        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                store = SQLiteMemoryStore(Path(tmp) / "assistant.db")
                store.initialize()
                store.start_session("s-gate2", "terminal", "mock")
                protocols = load_assessment_protocols("assessments")
                turns: list[TranscriptTurn] = []
                tools = {
                    t.name: t
                    for t in build_assessment_tools(
                        protocols,
                        store,
                        get_active_session_id=lambda: "s-gate2",
                        get_session_turns=lambda: list(turns),
                        set_assessment_hold=lambda _held: None,
                    )
                }
                start_res = await tools["start_assessment_run"].handler({"protocol_id": "cvlt_style_v1"})
                run_id = start_res["run_id"]
                # The speaker finishes the phase out loud instead of pressing Done.
                turns.append(
                    TranscriptTurn(
                        session_id="s-gate2",
                        role="user",
                        text="Apple, banana, chair — that's all I remember.",
                        timestamp="2027-01-01T00:00:00+00:00",
                    )
                )
                result = await tools["advance_assessment_phase"].handler({"run_id": run_id})
                self.assertTrue(result["advanced"])
                await tools["finish_assessment_run"].handler({"run_id": run_id, "status": "aborted"})
            release_assessment_gate()

        asyncio.run(_scenario())

    def test_phase6_call_signal_envelope_and_noop_adapter(self) -> None:
        self.assertEqual(
            CALL_SIGNAL_TYPES,
            frozenset({"call.offer", "call.answer", "call.ice", "call.end", "call.decline"}),
        )
        env = CallSignalEnvelope(
            signal_type="call.offer",
            call_id="c-123",
            device_id="pi-01",
            caller="Daughter",
        )
        self.assertEqual(env.to_dict()["type"], "call.offer")
        with self.assertRaises(ValueError):
            CallSignalEnvelope(signal_type="call.invalid", call_id="c", device_id="pi-01")

        async def _scenario() -> None:
            adapter = NoOpCallAdapter()
            async def _handler(_env: CallSignalEnvelope) -> None:
                pass
            await adapter.start(_handler)
            await adapter.answer("c-123")
            await adapter.decline("c-123")
            await adapter.end("c-123")
            await adapter.stop()

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()

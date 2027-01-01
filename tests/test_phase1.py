"""Phase 1 unit tests (stdlib only; runnable with both pytest and unittest)."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from typing import Any

from care_assistant.core.config import ConfigError, load_settings
from care_assistant.core.entrypoint import run_check
from care_assistant.core.events import SessionEvent, SessionEventType, SessionState, TranscriptTurn
from care_assistant.core.orchestrator import SessionOrchestrator
from care_assistant.core.prompts import (
    PromptLoadError,
    append_tool_catalog,
    build_tool_catalog,
    load_system_prompt,
)
from care_assistant.triggers.terminal import parse_terminal_command
from care_assistant.voice.mock import MockVoiceSessionAdapter


class _FakeTrigger:
    def __init__(self) -> None:
        self.started = False
        self.stopped = False

    async def start(self, emit) -> None:  # type: ignore[no-untyped-def]
        self.started = True

    async def stop(self) -> None:
        self.stopped = True


class _FakeDisplay:
    def __init__(self) -> None:
        self.statuses: list[tuple[SessionState, str]] = []
        self.transcripts: list[TranscriptTurn] = []
        self.notices: list[str] = []

    async def show_status(self, state: SessionState, message: str = "") -> None:
        self.statuses.append((state, message))

    async def show_transcript(self, turn: TranscriptTurn) -> None:
        self.transcripts.append(turn)

    async def show_notice(self, message: str) -> None:
        self.notices.append(message)


class _RecordingAnalyzer:
    def __init__(self, voice: MockVoiceSessionAdapter) -> None:
        self.voice = voice
        self.called_after_stop = False
        self.seen_turn_count = 0

    async def analyze(
        self,
        session_id: str,
        turns,
        checkins,
    ) -> dict[str, Any]:
        # Must run strictly AFTER the live voice session stops.
        self.called_after_stop = self.voice.stopped and not self.voice.started
        self.seen_turn_count = len(turns)
        return {
            "session_id": session_id,
            "summary_text": "Synthetic test summary.",
            "highlights": [],
            "indicators": {},
            "analyzer_model": "fake",
        }


class Phase1Tests(unittest.TestCase):
    def test_load_settings_parses_env_and_fallback_key(self) -> None:
        settings = load_settings(
            environ={
                "APP_NAME": "custom-codename",
                "GEMINI_API_KEY": "test-key-value",
                "GOOGLE_API_KEY": "",
                "SILENCE_TIMEOUT_MS": "2200",
                "ALLOW_BARGE_IN": "false",
                "INPUT_DEVICE_INDEX": "2",
                "OUTPUT_DEVICE_INDEX": "",
                "ENABLE_MEMORY": "true",
                "ENABLE_CHECKINS": "true",
            }
        )
        self.assertEqual(settings.app_name, "custom-codename")
        self.assertEqual(settings.gemini_api_key, "test-key-value")
        self.assertEqual(settings.silence_timeout_ms, 2200)
        self.assertFalse(settings.allow_barge_in)
        self.assertEqual(settings.input_device_index, 2)
        self.assertIsNone(settings.output_device_index)
        self.assertTrue(settings.features.enable_memory)
        self.assertTrue(settings.features.enable_checkins)

    def test_load_settings_rejects_invalid_values(self) -> None:
        with self.assertRaises(ConfigError):
            load_settings(environ={"SILENCE_TIMEOUT_MS": "50"})
        with self.assertRaises(ConfigError):
            load_settings(environ={"ALLOW_BARGE_IN": "maybe"})
        with self.assertRaises(ConfigError):
            load_settings(environ={"INPUT_DEVICE_INDEX": "usb-mic"})

    def test_redacted_summary_hides_api_key(self) -> None:
        settings = load_settings(environ={"GOOGLE_API_KEY": "super-secret-token"})
        summary = settings.redacted_summary()
        self.assertTrue(summary["api_key_configured"])
        self.assertNotIn("super-secret-token", str(summary))

    def test_load_system_prompt_composes_markdown(self) -> None:
        base_prompt = load_system_prompt(Path("prompts"), include_checkins=False)
        self.assertIn("Companion Persona", base_prompt)
        self.assertIn("Safety & Non-Diagnostic Boundaries", base_prompt)
        self.assertNotIn("Cognitive Check-In Script", base_prompt)

        full_prompt = load_system_prompt(Path("prompts"), include_checkins=True)
        self.assertIn("Cognitive Check-In Script", full_prompt)


    def test_tool_catalog_lists_exactly_the_registered_tools(self) -> None:
        class _Tool:
            def __init__(self, name: str, description: str) -> None:
                self.name = name
                self.description = description

        tools = (
            _Tool("show_gallery", "Open saved family photos."),
            _Tool("play_music", "Play music."),
        )
        catalog = build_tool_catalog(tools)
        self.assertIn("## Available tools", catalog)
        self.assertIn("`show_gallery` — Open saved family photos.", catalog)
        self.assertIn("`play_music` — Play music.", catalog)
        # The catalog is the only place tool names come from, so no stray names.
        self.assertEqual(catalog.count("- `"), 2)

        # Duplicate names collapse; empty tool sets render nothing at all.
        dup = build_tool_catalog((_Tool("play_music", "Play music."), _Tool("play_music", "Again.")))
        self.assertEqual(dup.count("- `"), 1)
        self.assertEqual(build_tool_catalog(()), "")
        self.assertEqual(build_tool_catalog(None), "")

    def test_append_tool_catalog_keeps_prompt_and_appends_section(self) -> None:
        class _Tool:
            name = "set_timer"
            description = "Set a timer."

        prompt = "Base prompt."
        with_tools = append_tool_catalog(prompt, (_Tool(),))
        self.assertTrue(with_tools.startswith("Base prompt."))
        self.assertIn("## Available tools", with_tools)
        self.assertIn("`set_timer`", with_tools)
        self.assertIn("never invent a tool name", with_tools)
        # No tools -> the prompt is untouched.
        self.assertEqual(append_tool_catalog(prompt, ()), prompt)

    def test_persona_prompt_does_not_hardcode_tool_names(self) -> None:
        persona = Path("prompts/persona.md").read_text(encoding="utf-8")
        # The hard-coded list drifted from what is actually registered (e.g.
        # `search_images` is only registered with ENABLE_WEB_SEARCH=true), which is
        # what makes models invent tool names like `show_images`.
        self.assertNotIn("`search_images`", persona)
        self.assertNotIn("`show_gallery`", persona)
        self.assertIn("Available tools", persona)

    def test_load_system_prompt_missing_file_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(PromptLoadError):
                load_system_prompt(Path(tmp))

    def test_parse_terminal_commands(self) -> None:
        self.assertEqual(
            parse_terminal_command("start").event_type, SessionEventType.START_SESSION  # type: ignore[union-attr]
        )
        pause = parse_terminal_command("p")
        self.assertIsNotNone(pause)
        self.assertTrue(pause.metadata["paused"])  # type: ignore[union-attr]
        resume = parse_terminal_command("resume")
        self.assertIsNotNone(resume)
        self.assertFalse(resume.metadata["paused"])  # type: ignore[union-attr]
        quit_ev = parse_terminal_command("q")
        self.assertIsNotNone(quit_ev)
        self.assertTrue(quit_ev.metadata["exit_app"])  # type: ignore[union-attr]
        self.assertIsNone(parse_terminal_command("unknown"))

    def test_orchestrator_lifecycle_and_post_session_order(self) -> None:
        async def _scenario() -> None:
            settings = load_settings(
                environ={
                    "ENABLE_MEMORY": "false",
                    "ENABLE_CHECKINS": "true",
                    "ENABLE_POST_SESSION_ANALYSIS": "true",
                }
            )
            trigger = _FakeTrigger()
            display = _FakeDisplay()
            orch_ref: list[SessionOrchestrator] = []

            async def _on_transcript(turn: TranscriptTurn) -> None:
                await orch_ref[0].handle_transcript(turn)

            voice = MockVoiceSessionAdapter(on_transcript=_on_transcript)
            analyzer = _RecordingAnalyzer(voice)
            orch = SessionOrchestrator(
                settings,
                trigger=trigger,
                display=display,
                voice=voice,
                analyzer=analyzer,
            )
            orch_ref.append(orch)

            await orch.handle_event(
                SessionEvent(event_type=SessionEventType.START_SESSION, source="terminal")
            )
            self.assertTrue(voice.started)
            self.assertEqual(orch.state, SessionState.LISTENING)
            self.assertIn("Cognitive Check-In Script", voice.last_system_prompt)

            await orch.handle_event(
                SessionEvent(
                    event_type=SessionEventType.PAUSE_AUDIO,
                    source="terminal",
                    metadata={"paused": True},
                )
            )
            self.assertTrue(voice.paused)
            self.assertEqual(orch.state, SessionState.PAUSED)

            await orch.handle_event(
                SessionEvent(
                    event_type=SessionEventType.PAUSE_AUDIO,
                    source="terminal",
                    metadata={"paused": False},
                )
            )
            self.assertFalse(voice.paused)
            self.assertEqual(orch.state, SessionState.LISTENING)

            await orch.handle_event(
                SessionEvent(event_type=SessionEventType.END_SESSION, source="terminal")
            )
            self.assertTrue(voice.stopped)
            self.assertTrue(analyzer.called_after_stop)
            self.assertEqual(analyzer.seen_turn_count, 1)
            self.assertEqual(orch.state, SessionState.IDLE)

        asyncio.run(_scenario())

    def test_cli_check_passes_with_repo_prompts(self) -> None:
        settings = load_settings(environ={})
        self.assertEqual(run_check(settings), 0)


if __name__ == "__main__":
    unittest.main()

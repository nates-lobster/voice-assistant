"""Phase 0 contract checks (stdlib only; no optional dependencies required)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from care_assistant.analysis.base import NoOpPostSessionAnalyzer
from care_assistant.core.config import FeatureFlags, Settings
from care_assistant.core.events import SessionEvent, SessionEventType, SessionState, TranscriptTurn


def test_default_settings_are_decoupled_and_safe() -> None:
    settings = Settings()
    assert settings.app_name == "care-assistant"
    assert settings.audio_input_sample_rate == 16000
    assert settings.audio_output_sample_rate == 24000
    assert settings.features == FeatureFlags()
    assert settings.features.enable_memory is False
    assert settings.features.enable_web_search is False
    assert settings.features.enable_post_session_analysis is False


def test_session_event_and_turn_contracts() -> None:
    event = SessionEvent(event_type=SessionEventType.START_SESSION, source="terminal")
    assert event.event_type.value == "start_session"
    assert SessionState.IDLE.value == "idle"

    turn = TranscriptTurn(session_id="s-001", role="user", text="Hello there.")
    assert turn.session_id == "s-001"
    assert turn.role == "user"


def test_noop_post_session_analyzer() -> None:
    analyzer = NoOpPostSessionAnalyzer()
    result = asyncio.run(analyzer.analyze("s-001", [], []))
    assert result["session_id"] == "s-001"
    assert result["analyzer_model"] == "noop"


def test_external_prompt_files_exist() -> None:
    prompts_dir = Path("prompts")
    for name in ("persona.md", "safety_rules.md", "cognitive_checkin.md"):
        prompt_path = prompts_dir / name
        assert prompt_path.is_file(), f"Missing prompt file: {prompt_path}"
        assert prompt_path.read_text(encoding="utf-8").strip()

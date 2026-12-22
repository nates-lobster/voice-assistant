"""CLI entrypoint for the standalone voice assistant engine."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

from care_assistant.analysis.post_session import build_post_session_analyzer
from care_assistant.core.config import ConfigError, Settings, load_settings
from care_assistant.core.orchestrator import SessionOrchestrator
from care_assistant.core.prompts import PromptLoadError, load_system_prompt
from care_assistant.display.base import DisplayAdapter
from care_assistant.display.terminal import NoOpDisplayAdapter, TerminalDisplayAdapter
from care_assistant.memory.sqlite_store import SQLiteMemoryStore
from care_assistant.memory.tools import build_memory_tools
from care_assistant.triggers.terminal import TerminalTriggerAdapter
from care_assistant.voice.base import VoiceSessionAdapter
from care_assistant.voice.mock import MockVoiceSessionAdapter
from care_assistant.voice.pipecat_gemini import PipecatGeminiLiveAdapter


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the modular proactive voice care assistant engine."
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=Path(".env"),
        help="Path to the .env configuration file (default: .env).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Print redacted configuration summary, verify Markdown prompts, and exit.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run the interactive terminal loop with a simulated voice adapter (no API/mic).",
    )
    parser.add_argument(
        "--auto-start",
        action="store_true",
        help="Immediately emit start_session after startup.",
    )
    parser.add_argument(
        "--greet",
        action="store_true",
        help="Ask Gemini Live to speak a brief greeting after connecting (helps diagnose audio output).",
    )
    parser.add_argument(
        "--debug-frames",
        action="store_true",
        help="Print each unique frame class name emitted after Gemini Live once.",
    )
    return parser


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _create_display(settings: Settings) -> DisplayAdapter:
    if settings.features.enable_display_adapter:
        return TerminalDisplayAdapter()
    return NoOpDisplayAdapter()


def _create_orchestrator(
    settings: Settings,
    *,
    dry_run: bool,
    greet: bool = False,
    debug_frames: bool = False,
) -> SessionOrchestrator:
    display = _create_display(settings)
    trigger = TerminalTriggerAdapter()

    memory: SQLiteMemoryStore | None = None
    if settings.features.enable_memory:
        memory = SQLiteMemoryStore(settings.sqlite_db_path)
        memory.initialize()

    orchestrator_ref: list[SessionOrchestrator] = []

    async def _on_transcript(turn):  # type: ignore[no-untyped-def]
        if orchestrator_ref:
            await orchestrator_ref[0].handle_transcript(turn)

    voice: VoiceSessionAdapter
    if dry_run:
        voice = MockVoiceSessionAdapter(on_transcript=_on_transcript)
    else:
        voice = PipecatGeminiLiveAdapter(
            settings,
            on_transcript=_on_transcript,
            on_notice=display.show_notice,
            on_status=display.show_status,
            greet_on_start=greet,
            debug_frames=debug_frames,
        )

    analyzer = build_post_session_analyzer(settings)
    orchestrator = SessionOrchestrator(
        settings,
        trigger=trigger,
        display=display,
        voice=voice,
        memory=memory,
        analyzer=analyzer,
    )
    orchestrator_ref.append(orchestrator)

    if memory is not None:
        tools = build_memory_tools(
            memory,
            get_active_session_id=lambda: orchestrator.active_session_id,
            include_checkins=settings.features.enable_checkins,
        )
        orchestrator.set_tools(tools)

    return orchestrator


def run_check(settings: Settings) -> int:
    print(json.dumps(settings.redacted_summary(), indent=2))
    try:
        prompt = load_system_prompt(
            settings.prompts_dir,
            include_checkins=settings.features.enable_checkins,
            app_name=settings.app_name,
        )
    except PromptLoadError as exc:
        print(f"Prompt check failed: {exc}", file=sys.stderr)
        return 1

    print(f"Prompt check OK ({len(prompt)} characters loaded from {settings.prompts_dir}).")

    if settings.features.enable_memory:
        if settings.sqlite_db_path.is_file():
            store = SQLiteMemoryStore(settings.sqlite_db_path)
            fact_count = len(store.list_patient_facts())
            print(
                f"Memory check OK ({settings.sqlite_db_path}, {fact_count} verified patient fact(s))."
            )
        else:
            print(
                f"Memory enabled (DB will be initialized at {settings.sqlite_db_path} on start)."
            )
    else:
        print("Memory disabled (standalone voice loop mode).")

    if settings.features.enable_post_session_analysis:
        provider = settings.post_session_provider or "local"
        print(f"Post-session analysis enabled (provider={provider}).")
    else:
        print("Post-session analysis disabled.")

    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings(env_file=args.env_file)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    _configure_logging(settings.log_level)

    if args.check:
        return run_check(settings)

    if not args.dry_run:
        try:
            settings.validate_for_live_voice()
        except ConfigError as exc:
            print(f"Configuration error: {exc}", file=sys.stderr)
            print("Tip: run with --dry-run to test the terminal lifecycle locally.", file=sys.stderr)
            return 1

    orchestrator = _create_orchestrator(
        settings,
        dry_run=args.dry_run,
        greet=args.greet,
        debug_frames=args.debug_frames,
    )
    try:
        asyncio.run(orchestrator.run(auto_start=args.auto_start))
    except KeyboardInterrupt:
        print("\nInterrupted; exiting cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""CLI entrypoint for the standalone voice assistant engine."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from care_assistant.analysis.post_session import build_post_session_analyzer
from care_assistant.assessments.analyzer import build_assessment_analyzer
from care_assistant.assessments.registry import load_assessment_protocols
from care_assistant.assessments.tools import build_assessment_tools
from care_assistant.core.config import ConfigError, Settings, load_settings
from care_assistant.core.orchestrator import SessionOrchestrator
from care_assistant.core.prompts import PromptLoadError, load_system_prompt
from care_assistant.display.base import DisplayAdapter
from care_assistant.display.composite import CompositeDisplayAdapter
from care_assistant.display.terminal import NoOpDisplayAdapter, TerminalDisplayAdapter
from care_assistant.display.web import ClientActionCallback, WebDisplayAdapter
from care_assistant.memory.sqlite_store import SQLiteMemoryStore
from care_assistant.memory.tools import LiveToolSpec, build_memory_tools
from care_assistant.scheduler import ProactivePolicyGate
from care_assistant.triggers.base import TriggerAdapter
from care_assistant.triggers.composite import CompositeTriggerAdapter
from care_assistant.triggers.sensor import SensorTriggerAdapter
from care_assistant.triggers.terminal import TerminalTriggerAdapter
from care_assistant.triggers.wakeword import WakeWordTriggerAdapter
from care_assistant.voice.base import VoiceSessionAdapter
from care_assistant.voice.mock import MockVoiceSessionAdapter
from care_assistant.voice.pipecat_cascaded import PipecatCascadedAdapter
from care_assistant.voice.pipecat_gemini import PipecatGeminiLiveAdapter
from care_assistant.web.server import LocalWebBridgeServer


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
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Hands-free live demo mode: start only on wakeword/trigger, auto-return after conversation ends.",
    )
    parser.add_argument(
        "--web",
        action="store_true",
        help="Enable the localhost web bridge serving the caregiver dashboard and patient tablet view.",
    )
    return parser


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _create_display(
    settings: Settings,
    *,
    on_client_action: ClientActionCallback | None = None,
) -> DisplayAdapter:
    adapters: list[DisplayAdapter] = []
    if settings.features.enable_display_adapter:
        adapters.append(TerminalDisplayAdapter())
    if settings.features.enable_web_display:
        adapters.append(
            WebDisplayAdapter(
                host=settings.web_display_host,
                port=settings.web_display_port,
                app_name=settings.app_name,
                on_client_action=on_client_action,
            )
        )
    if not adapters:
        return NoOpDisplayAdapter()
    if len(adapters) == 1:
        return adapters[0]
    return CompositeDisplayAdapter(adapters)


def _create_trigger(settings: Settings, *, dry_run: bool) -> TriggerAdapter:
    triggers: list[TriggerAdapter] = [TerminalTriggerAdapter()]
    if dry_run or not settings.features.enable_triggers:
        return triggers[0]

    if settings.features.enable_sensor_trigger:
        triggers.append(
            SensorTriggerAdapter(
                sensor_type=settings.sensor_type or "pir",
                gpio_pin=settings.sensor_gpio_pin,
                echo_pin=settings.sensor_echo_pin,
                distance_threshold_m=settings.sensor_distance_threshold_m,
                cooldown_s=settings.sensor_cooldown_s,
                end_after_absence_s=settings.sensor_end_after_absence_s,
            )
        )
    if settings.features.enable_wakeword:
        triggers.append(
            WakeWordTriggerAdapter(
                provider=settings.wakeword_provider,
                model_name=settings.wakeword_model,
                threshold=settings.wakeword_threshold,
                cooldown_s=settings.wakeword_cooldown_s,
                sample_rate=settings.audio_input_sample_rate,
                input_device_index=settings.input_device_index,
                release_delay_ms=settings.wakeword_release_delay_ms,
            )
        )

    if len(triggers) == 1:
        return triggers[0]
    return CompositeTriggerAdapter(triggers)


def _create_orchestrator(
    settings: Settings,
    *,
    dry_run: bool,
    greet: bool = False,
    debug_frames: bool = False,
    bridge_state: WebBridgeState | None = None,
    memory_store: SQLiteMemoryStore | None = None,
) -> SessionOrchestrator:
    orchestrator_ref: list[SessionOrchestrator] = []

    async def _on_client_action(action: dict[str, Any]) -> None:
        if orchestrator_ref:
            await orchestrator_ref[0].handle_client_action(action)

    display = _create_display(settings, on_client_action=_on_client_action)
    trigger = _create_trigger(settings, dry_run=dry_run)

    memory: SQLiteMemoryStore | None = memory_store
    if memory is None and settings.features.enable_memory:
        memory = SQLiteMemoryStore(settings.sqlite_db_path)
        memory.initialize()

    async def _on_transcript(turn):  # type: ignore[no-untyped-def]
        if orchestrator_ref:
            await orchestrator_ref[0].handle_transcript(turn)

    voice: VoiceSessionAdapter
    if dry_run:
        voice = MockVoiceSessionAdapter(on_transcript=_on_transcript)
    elif settings.voice_pipeline_mode == "cascaded":
        voice = PipecatCascadedAdapter(
            settings,
            on_transcript=_on_transcript,
            on_notice=display.show_notice,
            on_status=display.show_status,
            debug_frames=debug_frames,
        )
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
    idle_timeout_s = settings.demo_idle_timeout_s if settings.demo_mode else 0.0
    orchestrator = SessionOrchestrator(
        settings,
        trigger=trigger,
        display=display,
        voice=voice,
        memory=memory,
        analyzer=analyzer,
        idle_timeout_s=idle_timeout_s,
    )
    orchestrator_ref.append(orchestrator)

    tools: list[LiveToolSpec] = []
    if memory is not None:
        tools.extend(
            build_memory_tools(
                memory,
                get_active_session_id=lambda: orchestrator.active_session_id,
                include_checkins=settings.features.enable_checkins,
            )
        )

    proactive_gate: ProactivePolicyGate | None = None
    if settings.features.enable_scheduler and memory is not None:
        proactive_gate = ProactivePolicyGate(
            memory,
            quiet_hours={
                "start": settings.scheduler_quiet_start,
                "end": settings.scheduler_quiet_end,
            },
            global_cooldown_minutes=settings.scheduler_cooldown_minutes,
            max_proactive_per_day=settings.scheduler_max_proactive_per_day,
        )

    if settings.features.enable_assessments and memory is not None:
        protocols = load_assessment_protocols(settings.assessments_dir)
        if protocols:
            on_delay = (
                (
                    lambda run_id, protocol_id, resume_iso: proactive_gate.enqueue_assessment_resume(
                        run_id=run_id,
                        protocol_id=protocol_id,
                        resume_after_iso=resume_iso,
                    )
                )
                if proactive_gate is not None
                else None
            )
            tools.extend(
                build_assessment_tools(
                    protocols,
                    memory,
                    get_active_session_id=lambda: orchestrator.active_session_id,
                    get_session_turns=orchestrator.get_session_turns,
                    on_delay_scheduled=on_delay,
                )
            )
            rubric_analyzer = (
                build_assessment_analyzer(settings)
                if settings.features.enable_post_session_analysis
                else None
            )
            orchestrator.set_assessment_scoring(protocols, rubric_analyzer)

    if settings.features.enable_web_search:
        tools.extend(build_web_lookup_tools())

    if settings.demo_mode or settings.features.enable_wakeword:
        async def _end_conversation(args: dict) -> dict:  # type: ignore[type-arg]
            reason = str(args.get("reason", "speaker_goodbye")).strip() or "speaker_goodbye"
            orchestrator.schedule_end_session(source=f"voice:{reason}")
            return {
                "ending": True,
                "note": (
                    "The session will stay open until you finish speaking your full goodbye, "
                    "then automatically return to wakeword standby."
                ),
            }

        tools.append(
            LiveToolSpec(
                name="end_conversation",
                description=(
                    "Gracefully end the current conversation and return to wakeword standby "
                    "ONLY after the speaker says goodbye or asks to stop chatting. "
                    "You may deliver your complete warm goodbye right after calling this tool; "
                    "the session automatically waits until your audio finishes playing."
                ),
                properties={
                    "reason": {
                        "type": "string",
                        "description": "Short label, e.g. 'speaker_goodbye'.",
                    }
                },
                required=(),
                handler=_end_conversation,
            )
        )

    if tools:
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

    if settings.voice_pipeline_mode == "cascaded":
        print(
            f"Voice pipeline mode: cascaded (stt={settings.stt_provider}, "
            f"llm={settings.cascade_llm_provider}, tts={settings.tts_provider}, "
            f"turn_detection={settings.turn_detection_mode})."
        )
    else:
        print("Voice pipeline mode: gemini_live (Pipecat + Gemini Live speech-to-speech).")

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

    if settings.features.enable_sensor_trigger:
        print(
            f"Sensor trigger enabled (type={settings.sensor_type}, gpio={settings.sensor_gpio_pin}, "
            f"cooldown={settings.sensor_cooldown_s:.1f}s)."
        )
    else:
        print("Sensor trigger disabled (terminal fallback active).")

    if settings.features.enable_wakeword:
        print(
            f"Wakeword trigger enabled (provider={settings.wakeword_provider}, "
            f"model={settings.wakeword_model}, threshold={settings.wakeword_threshold:.2f}, "
            f"release_delay={settings.wakeword_release_delay_ms}ms)."
        )
    else:
        print("Wakeword trigger disabled.")

    if settings.features.enable_assessments:
        protocols = load_assessment_protocols(settings.assessments_dir)
        print(
            f"Assessments enabled ({len(protocols)} protocol(s) loaded from {settings.assessments_dir}: "
            f"{', '.join(sorted(protocols.keys())) or 'none'})."
        )
    else:
        print("Assessments disabled.")

    if settings.features.enable_web_display:
        print(
            f"Web kiosk display enabled (http://{settings.web_display_host}:{settings.web_display_port})."
        )
    else:
        print("Web kiosk display disabled.")

    if settings.features.enable_scheduler:
        print(
            f"Scheduler enabled (quiet={settings.scheduler_quiet_start}-{settings.scheduler_quiet_end}, "
            f"cooldown={settings.scheduler_cooldown_minutes}m, "
            f"max_proactive_per_day={settings.scheduler_max_proactive_per_day})."
        )
    else:
        print("Scheduler disabled.")

    if settings.demo_mode:
        print(f"Demo mode enabled (idle_timeout={settings.demo_idle_timeout_s:.0f}s).")

    if settings.features.enable_web_dashboard:
        print(
            f"Web dashboard enabled (http://{settings.web_host}:{settings.web_port}, "
            f"static_dir={settings.web_static_dir})."
        )
    else:
        print("Web dashboard disabled.")

    if settings.features.enable_web_search:
        print("Web lookup tools enabled (weather + concise topic summaries).")
    else:
        print("Web lookup tools disabled.")

    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings(env_file=args.env_file)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    if args.demo:
        settings = replace(
            settings,
            demo_mode=True,
            features=replace(settings.features, enable_wakeword=True),
        )
    if args.web:
        settings = replace(
            settings,
            features=replace(settings.features, enable_web_dashboard=True),
        )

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

    if settings.features.enable_web_display:
        print(
            f"Web kiosk display enabled (http://{settings.web_display_host}:{settings.web_display_port})."
        )
    else:
        print("Web kiosk display disabled.")

    if settings.features.enable_scheduler:
        print(
            f"Scheduler enabled (quiet={settings.scheduler_quiet_start}-{settings.scheduler_quiet_end}, "
            f"cooldown={settings.scheduler_cooldown_minutes}m, "
            f"max_proactive_per_day={settings.scheduler_max_proactive_per_day})."
        )
    else:
        print("Scheduler disabled.")

    if settings.voice_pipeline_mode == "cascaded":
        print(
            f"Voice pipeline mode: cascaded (stt={settings.stt_provider}, "
            f"llm={settings.cascade_llm_provider}, tts={settings.tts_provider}, "
            f"turn_detection={settings.turn_detection_mode})."
        )

    if settings.demo_mode:
        print(
            f"Demo mode ready — waiting for wakeword '{settings.wakeword_model}' "
            "(type 'quit' to exit)."
        )
    elif settings.features.enable_wakeword:
        print(
            f"Wakeword mode ready — waiting for '{settings.wakeword_model}' "
            "(type 'end' to return to standby, 'quit' to exit)."
        )

    memory_store: SQLiteMemoryStore | None = None
    if settings.features.enable_memory:
        memory_store = SQLiteMemoryStore(settings.sqlite_db_path)
        memory_store.initialize()

    bridge_state: WebBridgeState | None = None
    web_server: LocalWebBridgeServer | None = None
    if settings.features.enable_web_dashboard:
        bridge_state = WebBridgeState(app_name=settings.app_name)
        web_server = LocalWebBridgeServer(
            host=settings.web_host,
            port=settings.web_port,
            bridge_state=bridge_state,
            store=memory_store,
            static_dir=settings.web_static_dir,
        )
        web_server.start()
        print(f"Caregiver dashboard: {web_server.url}")
        print(f"Patient tablet view: {web_server.url}/?view=tablet&kiosk=1")

    orchestrator = _create_orchestrator(
        settings,
        dry_run=args.dry_run,
        greet=args.greet,
        debug_frames=args.debug_frames,
        bridge_state=bridge_state,
        memory_store=memory_store,
    )
    try:
        asyncio.run(orchestrator.run(auto_start=(args.auto_start and not args.demo)))
    except KeyboardInterrupt:
        print("\nInterrupted; exiting cleanly.")
    finally:
        if web_server is not None:
            web_server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

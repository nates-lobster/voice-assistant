"""Session lifecycle orchestrator tying modular adapters together."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Sequence
from typing import Any

from care_assistant.analysis.base import NoOpPostSessionAnalyzer, PostSessionAnalyzer
from care_assistant.core.config import Settings
from care_assistant.core.events import SessionEvent, SessionEventType, SessionState, TranscriptTurn
from care_assistant.core.prompts import load_system_prompt
from care_assistant.display.base import DisplayAdapter
from care_assistant.memory.base import MemoryStore
from care_assistant.triggers.base import TriggerAdapter
from care_assistant.voice.base import VoiceSessionAdapter

logger = logging.getLogger(__name__)


class SessionOrchestrator:
    """Coordinates trigger events, display updates, live voice, and optional hooks.

    The core voice loop runs standalone even when `memory`, `analyzer`, or
    `tools` are omitted/disabled via feature flags.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        trigger: TriggerAdapter,
        display: DisplayAdapter,
        voice: VoiceSessionAdapter,
        memory: MemoryStore | None = None,
        analyzer: PostSessionAnalyzer | None = None,
        tools: Sequence[Any] = (),
    ) -> None:
        self.settings = settings
        self.trigger = trigger
        self.display = display
        self.voice = voice
        self.memory = memory
        self.analyzer: PostSessionAnalyzer = analyzer or NoOpPostSessionAnalyzer()
        self.tools = tuple(tools)

        self._state: SessionState = SessionState.IDLE
        self._active_session_id: str | None = None
        self._paused: bool = False
        self._turns: list[TranscriptTurn] = []
        self._stop_event = asyncio.Event()
        self._lock = asyncio.Lock()

    @property
    def state(self) -> SessionState:
        return self._state

    @property
    def active_session_id(self) -> str | None:
        return self._active_session_id

    def set_tools(self, tools: Sequence[Any]) -> None:
        """Register live tool specifications prior to starting a session."""
        self.tools = tuple(tools)

    async def handle_transcript(self, turn: TranscriptTurn) -> None:
        """Receive a side-channel transcript turn from the voice adapter."""
        self._turns.append(turn)
        if self.memory is not None and self.settings.features.enable_memory:
            self.memory.append_transcript(turn)
        await self.display.show_transcript(turn)

    async def handle_event(self, event: SessionEvent) -> None:
        """Process a trigger event (`start_session`, `pause_audio`, `end_session`)."""
        async with self._lock:
            if event.event_type is SessionEventType.START_SESSION:
                await self._start_session(event)
            elif event.event_type is SessionEventType.PAUSE_AUDIO:
                await self._toggle_pause(event)
            elif event.event_type is SessionEventType.END_SESSION:
                await self._end_session(event)

    async def run(self, *, auto_start: bool = False) -> None:
        """Start trigger listener and stay alive until shutdown is requested."""
        await self.display.show_status(
            SessionState.IDLE,
            f"{self.settings.app_name} ready.",
        )
        await self.trigger.start(self.handle_event)
        try:
            if auto_start:
                await self.handle_event(
                    SessionEvent(event_type=SessionEventType.START_SESSION, source="auto")
                )
            await self._stop_event.wait()
        finally:
            await self._shutdown()

    def request_shutdown(self) -> None:
        """Signal the orchestrator loop to terminate gracefully."""
        self._stop_event.set()

    async def _start_session(self, event: SessionEvent) -> None:
        if self._active_session_id is not None:
            if self._paused:
                self._paused = False
                await self.voice.set_paused(False)
                self._state = SessionState.LISTENING
                await self.display.show_status(self._state, "Audio resumed.")
                return
            await self.display.show_notice("A session is already active.")
            return

        session_id = uuid.uuid4().hex[:12]
        system_prompt = load_system_prompt(
            self.settings.prompts_dir,
            include_checkins=self.settings.features.enable_checkins,
            app_name=self.settings.app_name,
        )

        self._active_session_id = session_id
        self._paused = False
        self._turns = []

        if self.memory is not None and self.settings.features.enable_memory:
            self.memory.start_session(
                session_id=session_id,
                trigger_source=event.source,
                model_name=self.settings.gemini_live_model or "default",
                prompt_version="markdown-v1",
            )

        await self._pause_trigger()
        try:
            await self.voice.start(session_id=session_id, system_prompt=system_prompt, tools=self.tools)
        except Exception as exc:
            self._active_session_id = None
            self._state = SessionState.IDLE
            if self.memory is not None and self.settings.features.enable_memory:
                self.memory.end_session(session_id, status="error")
            await self._resume_trigger()
            await self.display.show_notice(f"Could not start live voice session: {exc}")
            logger.exception("Failed to start voice session %s", session_id)
            return

        self._state = SessionState.LISTENING
        await self.display.show_status(self._state, f"Session {session_id} started ({event.source}).")

    async def _toggle_pause(self, event: SessionEvent) -> None:
        if self._active_session_id is None:
            await self.display.show_notice("No active session to pause.")
            return

        requested_pause = event.metadata.get("paused")
        target_pause = (not self._paused) if requested_pause is None else bool(requested_pause)
        if target_pause == self._paused:
            return

        self._paused = target_pause
        await self.voice.set_paused(target_pause)
        self._state = SessionState.PAUSED if target_pause else SessionState.LISTENING
        label = "Audio paused." if target_pause else "Audio resumed."
        await self.display.show_status(self._state, label)

    async def _end_session(self, event: SessionEvent) -> None:
        if self._active_session_id is None:
            if event.metadata.get("exit_app"):
                self._stop_event.set()
            return

        session_id = self._active_session_id
        self._active_session_id = None
        self._paused = False

        try:
            await self.voice.stop()
        finally:
            if self.memory is not None and self.settings.features.enable_memory:
                self.memory.end_session(session_id, status="completed")

        self._state = SessionState.ENDED
        await self.display.show_status(self._state, f"Session {session_id} ended.")

        # Post-session analysis runs strictly AFTER the live voice loop has stopped.
        if self.settings.features.enable_post_session_analysis:
            try:
                checkins: list[dict[str, Any]] = []
                if self.memory is not None and self.settings.features.enable_memory:
                    checkins = self.memory.list_cognitive_checkins(session_id)
                summary = await self.analyzer.analyze(session_id, list(self._turns), checkins)
                if self.memory is not None and self.settings.features.enable_memory:
                    self.memory.save_session_summary(summary)
                preview = str(summary.get("summary_text", "")).strip()
                suffix = f" {preview}" if preview else ""
                await self.display.show_notice(
                    f"Post-session analysis completed for {session_id}.{suffix}"
                )
            except Exception as exc:
                logger.exception("Post-session analysis failed for %s", session_id)
                await self.display.show_notice(f"Post-session analysis skipped: {exc}")

        if event.metadata.get("exit_app"):
            self._stop_event.set()
        else:
            await self._resume_trigger()
            self._state = SessionState.IDLE

    async def _pause_trigger(self) -> None:
        pause_fn = getattr(self.trigger, "pause", None)
        if callable(pause_fn):
            await pause_fn()

    async def _resume_trigger(self) -> None:
        resume_fn = getattr(self.trigger, "resume", None)
        if callable(resume_fn):
            await resume_fn()

    async def _shutdown(self) -> None:
        try:
            if self._active_session_id is not None:
                await self._end_session(
                    SessionEvent(event_type=SessionEventType.END_SESSION, source="shutdown")
                )
        finally:
            await self.trigger.stop()

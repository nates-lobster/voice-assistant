"""Session lifecycle orchestrator tying modular adapters together."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from care_assistant.analysis.base import NoOpPostSessionAnalyzer, PostSessionAnalyzer
from care_assistant.core.config import Settings
from care_assistant.core.events import (
    SessionEvent,
    SessionEventType,
    SessionState,
    TranscriptTurn,
    same_dialog_turn,
)
from care_assistant.core.prompts import append_tool_catalog, load_system_prompt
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
        tool_factory: Callable[[str], Sequence[Any]] | None = None,
        assessment_protocols: dict[str, Any] | None = None,
        assessment_analyzer: Any | None = None,
        idle_timeout_s: float = 0.0,
    ) -> None:
        self.settings = settings
        self.trigger = trigger
        self.display = display
        self.voice = voice
        self.memory = memory
        self.analyzer: PostSessionAnalyzer = analyzer or NoOpPostSessionAnalyzer()
        self.tools = tuple(tools)
        self.tool_factory = tool_factory
        self.assessment_protocols: dict[str, Any] = dict(assessment_protocols or {})
        self.assessment_analyzer = assessment_analyzer
        self.idle_timeout_s = max(0.0, float(idle_timeout_s))

        self._attach_scene_listener()
        self._state: SessionState = SessionState.IDLE
        self._media_playing = False
        self._active_session_id: str | None = None
        self._active_tier: str = settings.care_tier
        self._paused: bool = False
        self._turns: list[TranscriptTurn] = []
        self._stop_event = asyncio.Event()
        self._lock = asyncio.Lock()
        self._idle_task: asyncio.Task[None] | None = None
        self._pending_end_task: asyncio.Task[None] | None = None
        self._pending_choice: asyncio.Future[dict[str, Any] | None] | None = None

    @property
    def state(self) -> SessionState:
        return self._state

    @property
    def active_session_id(self) -> str | None:
        return self._active_session_id

    def get_session_turns(self) -> list[TranscriptTurn]:
        """Return a snapshot of transcript turns recorded in the active session."""
        return list(self._turns)

    def set_tools(self, tools: Sequence[Any]) -> None:
        """Register live tool specifications prior to starting a session."""
        self.tools = tuple(tools)

    def set_assessment_scoring(
        self,
        protocols: dict[str, Any],
        analyzer: Any | None,
    ) -> None:
        """Attach loaded assessment protocols and optional post-session rubric scorer."""
        self.assessment_protocols = dict(protocols)
        self.assessment_analyzer = analyzer

    def _attach_scene_listener(self) -> None:
        """Ask the display adapter to report scene changes (media muting, etc.)."""
        adder = getattr(self.display, "add_scene_listener", None)
        if callable(adder):
            try:
                adder(self._on_display_scene)
            except Exception:
                logger.debug("add_scene_listener failed", exc_info=True)

    def _on_display_scene(self, scene: str, payload: dict[str, Any]) -> None:
        """Mute the microphone whenever media (video/music) is on screen."""
        del payload
        playing = str(scene or "").strip().lower() in {"media", "video"}
        self._set_media_playing(playing)

    def _set_media_playing(self, playing: bool) -> None:
        if playing == self._media_playing:
            return
        self._media_playing = bool(playing)
        setter = getattr(self.voice, "set_media_playing", None)
        if callable(setter):
            try:
                setter(bool(playing))
            except Exception:
                logger.debug("set_media_playing failed", exc_info=True)

    def reset_conversation_context(self, note: str = "") -> None:
        """Ask the voice adapter to drop the accumulated transcript (context stays usable)."""
        resetter = getattr(self.voice, "reset_conversation_context", None)
        if not callable(resetter):
            return
        try:
            result = resetter(note)
        except Exception:
            logger.debug("reset_conversation_context failed", exc_info=True)
            return
        if asyncio.iscoroutine(result):
            asyncio.ensure_future(result)

    def trim_conversation_context(self, keep_turns: int = 12) -> None:
        """Ask the voice adapter to condense old turns into a short recap."""
        trimmer = getattr(self.voice, "trim_conversation_context", None)
        if not callable(trimmer):
            return
        try:
            result = trimmer(keep_turns)
        except Exception:
            logger.debug("trim_conversation_context failed", exc_info=True)
            return
        if asyncio.iscoroutine(result):
            asyncio.ensure_future(result)

    def _release_assessment_gate(self) -> None:
        """Open the assessment advance gate after the speaker taps Done."""
        from care_assistant.assessments.tools import release_assessment_gate

        try:
            release_assessment_gate()
        except Exception:
            logger.debug("Could not release the assessment gate", exc_info=True)

    async def handle_client_action(self, action: dict[str, Any]) -> None:
        """Translate a kiosk screen touch action into a session event or choice."""
        action_type = str(action.get("type", "")).strip().lower()
        if action_type == "start_session":
            await self.handle_event(
                SessionEvent(event_type=SessionEventType.START_SESSION, source="display:touch")
            )
        elif action_type == "pause_audio":
            metadata: dict[str, Any] = {}
            if isinstance(action.get("paused"), bool):
                metadata["paused"] = action["paused"]
            await self.handle_event(
                SessionEvent(
                    event_type=SessionEventType.PAUSE_AUDIO,
                    source="display:touch",
                    metadata=metadata,
                )
            )
        elif action_type == "end_session":
            await self.handle_event(
                SessionEvent(event_type=SessionEventType.END_SESSION, source="display:touch")
            )
        elif action_type == "choice_selected":
            choice = {
                "id": str(action.get("id", "")).strip(),
                "label": str(action.get("label", "")).strip(),
            }
            future = self._pending_choice
            if future is None or future.done():
                logger.info("Screen choice selected with no pending prompt: %s", choice)
                return
            self._pending_choice = None
            future.set_result(choice)
        elif action_type == "media_playing":
            # The tablet reports when a video/music starts or stops so the microphone
            # can be muted while media is playing.
            self._set_media_playing(bool(action.get("playing")))
        elif action_type == "assessment_next":
            # Hard-coded "Next" button: the instructions/word list have finished and
            # the speaker is ready to answer. The hold stays ON — the model keeps
            # quiet while the speaker recalls — and the screen switches to the "Done"
            # button, which is what actually advances the phase.
            await self.display.show_notice("Go ahead — take your time, then press Done.")
        elif action_type == "assessment_continue":
            # Hard-coded "Done" button: the speaker finished answering, so release the
            # hold and nudge the model to advance to the next phase. The assessment
            # advance gate is opened first — until this call the model is refused any
            # attempt to advance on its own.
            release_gate = getattr(self, "_release_assessment_gate", None)
            if callable(release_gate):
                release_gate()
            hold_fn = getattr(self.voice, "set_assessment_hold", None)
            if callable(hold_fn):
                hold_fn(False)
            release_fn = getattr(self.voice, "release_assessment_turn", None)
            if callable(release_fn):
                await release_fn(
                    str(
                        action.get(
                            "prompt_text",
                            "I am finished with my answer. Call advance_assessment_phase now and "
                            "move to the next step.",
                        )
                    )
                )
            await self.display.show_notice("Continuing to next step…")
        else:
            logger.debug("Ignoring unknown kiosk action type %r", action_type)

    async def wait_for_choice(self, timeout_s: float | None = None) -> dict[str, Any] | None:
        """Wait for the next kiosk tap choice (used by screen-choice prompts)."""
        if self._pending_choice is not None and not self._pending_choice.done():
            self._finish_pending_choice(None)
        future: asyncio.Future[dict[str, Any] | None] = (
            asyncio.get_running_loop().create_future()
        )
        self._pending_choice = future
        try:
            if timeout_s is None:
                return await future
            try:
                return await asyncio.wait_for(future, timeout=timeout_s)
            except asyncio.TimeoutError:
                return None
        finally:
            if self._pending_choice is future:
                self._pending_choice = None

    def _finish_pending_choice(self, choice: dict[str, Any] | None) -> None:
        future = self._pending_choice
        self._pending_choice = None
        if future is not None and not future.done():
            future.set_result(choice)

    async def handle_transcript(self, turn: TranscriptTurn) -> None:
        """Receive a side-channel transcript turn from the voice adapter."""
        is_streaming = bool(turn.metadata.get("streaming"))
        if self._turns and same_dialog_turn(self._turns[-1], turn):
            # Streamed chunks replace the previous row of the same turn instead of
            # accumulating one entry per word.
            self._turns[-1] = turn
        else:
            self._turns.append(turn)

        if not is_streaming and self.memory is not None and self.settings.features.enable_memory:
            self.memory.append_transcript(turn)

        self._reset_idle_timer()
        await self.display.show_transcript(turn)

    def schedule_end_session(self, source: str = "voice_goodbye") -> None:
        """Schedule graceful session teardown (safe to invoke from inside live tool callbacks)."""
        session_id = self._active_session_id
        if not session_id:
            return
        if self._pending_end_task is not None and not self._pending_end_task.done():
            return
        self._pending_end_task = asyncio.create_task(self._delayed_end_session(session_id, source))

    async def _delayed_end_session(self, session_id: str, source: str) -> None:
        try:
            wait_fn = getattr(self.voice, "wait_for_speech_end", None)
            if callable(wait_fn):
                await wait_fn()
            else:
                await asyncio.sleep(1.5)
            if self._active_session_id == session_id:
                await self.handle_event(
                    SessionEvent(event_type=SessionEventType.END_SESSION, source=source)
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Delayed end_session failed for %s", session_id)
            await self.display.show_notice(f"Error ending session {session_id}: {exc}")
        finally:
            if self._pending_end_task is asyncio.current_task():
                self._pending_end_task = None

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
        """Start optional display server & trigger listener until shutdown is requested."""
        start_display = getattr(self.display, "start", None)
        if callable(start_display):
            await start_display()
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
        active_tier = self.settings.care_tier
        if self.memory is not None and callable(getattr(self.memory, "get_care_tier", None)):
            try:
                active_tier = str(self.memory.get_care_tier(default=self.settings.care_tier))
            except Exception:
                active_tier = self.settings.care_tier
        bridge = getattr(self.display, "bridge_state", None)
        if bridge is not None and callable(getattr(bridge, "set_care_tier", None)):
            bridge.set_care_tier(active_tier)

        system_prompt = load_system_prompt(
            self.settings.prompts_dir,
            include_checkins=self.settings.features.enable_checkins,
            app_name=self.settings.app_name,
            care_tier=active_tier,
        )
        session_context = self._build_session_context(care_tier=active_tier)
        if session_context:
            system_prompt = f"{system_prompt.rstrip()}\n\n---\n\n{session_context}"

        session_tools = tuple(self.tool_factory(active_tier)) if self.tool_factory is not None else self.tools
        # The prompt must advertise exactly the tools that are actually registered:
        # providers such as Groq reject any call to a name that is not in the
        # request's tool list, so a stale/hallucinated tool name aborts the turn.
        system_prompt = append_tool_catalog(system_prompt, session_tools)
        self._active_session_id = session_id
        self._active_tier = active_tier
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
            await self.voice.start(session_id=session_id, system_prompt=system_prompt, tools=session_tools)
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
        self._reset_idle_timer()
        await self._reset_stuck_scene("active")
        await self.display.show_status(self._state, f"Session {session_id} started ({event.source}).")

    def _get_display_snapshot(self) -> dict[str, Any] | None:
        bridge = getattr(self.display, "bridge_state", None)
        if bridge is not None and callable(getattr(bridge, "snapshot", None)):
            try:
                snap = bridge.snapshot()
                if isinstance(snap, dict):
                    return snap
            except Exception:
                return None
        snapshot_fn = getattr(self.display, "snapshot", None)
        if callable(snapshot_fn):
            try:
                snap = snapshot_fn()
                if isinstance(snap, dict):
                    return snap
            except Exception:
                return None
        # Check CompositeDisplayAdapter sub-adapters.
        for child in getattr(self.display, "adapters", ()) or ():
            child_bridge = getattr(child, "bridge_state", None)
            if child_bridge is not None and callable(getattr(child_bridge, "snapshot", None)):
                try:
                    snap = child_bridge.snapshot()
                    if isinstance(snap, dict):
                        return snap
                except Exception:
                    continue
            child_snap = getattr(child, "snapshot", None)
            if callable(child_snap):
                try:
                    snap = child_snap()
                    if isinstance(snap, dict):
                        return snap
                except Exception:
                    continue
        return None

    async def _reset_stuck_scene(self, target_scene: str) -> None:
        show_scene = getattr(self.display, "show_scene", None)
        if not callable(show_scene):
            return
        snap = self._get_display_snapshot()
        if snap is None:
            return
        current_scene = str(snap.get("scene", "")).strip().lower()
        if target_scene == "active" and current_scene == "assessment_neutral":
            weather = (snap.get("scene_payload") or {}).get("weather")
            await show_scene("active", {"weather": weather} if weather else {})
        elif target_scene == "idle" and current_scene and current_scene != "idle":
            weather = (snap.get("scene_payload") or {}).get("weather")
            await show_scene("idle", {"weather": weather} if weather else {})

    def _build_session_context(self, *, care_tier: str | None = None) -> str:
        now = datetime.now().astimezone()
        hour = now.hour
        if 5 <= hour < 12:
            part_of_day = "morning"
        elif 12 <= hour < 17:
            part_of_day = "afternoon"
        elif 17 <= hour < 21:
            part_of_day = "evening"
        else:
            part_of_day = "night"

        resolved_tier = (care_tier or self.settings.care_tier).strip().lower()
        if resolved_tier not in {"coach", "helper", "caretaker"}:
            resolved_tier = "caretaker"

        lines = [
            "## Current Context",
            "",
            f"- Active assistant tier: {resolved_tier}.",
            f"- Local date and time: {now.strftime('%A, %B')} {now.day}, {now.year} "
            f"at {now.strftime('%I:%M %p').lstrip('0')} ({part_of_day}).",
        ]

        snap = self._get_display_snapshot()
        if snap is not None:
            weather = str((snap.get("scene_payload") or {}).get("weather", "")).strip()
            if weather:
                lines.append(f"- Local weather: {weather}.")

        if self.memory is not None and self.settings.features.enable_memory:
            try:
                facts = list(self.memory.list_patient_facts())[:10]
            except Exception:
                facts = []
            if facts:
                if resolved_tier == "caretaker":
                    lines.append("- Verified profile details & routines (read-only):")
                else:
                    lines.append(
                        "- Personal profile details & preferences (directly updatable via upsert_patient_fact / delete_patient_fact):"
                    )
                for fact in facts:
                    key = getattr(fact, "fact_key", None) or (fact.get("fact_key") if isinstance(fact, dict) else "")
                    category = getattr(fact, "category", None) or (fact.get("category") if isinstance(fact, dict) else "")
                    value = getattr(fact, "fact_value", None) or (fact.get("fact_value") if isinstance(fact, dict) else "")
                    if value:
                        label = f"{category} / {key}" if category and key else (key or category or "note")
                        lines.append(f"  - {label}: {value}")

        if resolved_tier == "coach" and self.memory is not None and self.settings.features.enable_memory:
            try:
                recent_scores = list(self.memory.list_assessment_scores(limit=4))
            except Exception:
                recent_scores = []
            if recent_scores:
                lines.append("- Recent Brain Lab benchmarks (reference naturally to push or critique performance):")
                for sc in recent_scores:
                    pid = str(sc.get("protocol_id", "")).strip()
                    stext = str(sc.get("summary_text", "")).strip()
                    if pid and stext:
                        lines.append(f"  - {pid}: {stext}")

        if resolved_tier == "caretaker" and self.memory is not None and self.settings.features.enable_memory:
            list_candidates = getattr(self.memory, "list_memory_candidates", None)
            if callable(list_candidates):
                try:
                    guidance_items = list(list_candidates(status="contextualized", limit=8))
                except Exception:
                    guidance_items = []
                active_guidance = [
                    item
                    for item in guidance_items
                    if str(item.get("caregiver_note", "")).strip() or str(item.get("proposed_value", "")).strip()
                ]
                if active_guidance:
                    lines.append(
                        "- Caregiver guidance for recurring perceptions, hallucinations, or unverified beliefs "
                        "(NOT confirmed facts — do NOT argue or refute harshly, do NOT pretend hallucinations are physically real, "
                        "acknowledge feelings warmly and follow each note):"
                    )
                    for item in active_guidance:
                        topic = str(item.get("proposed_value", "")).strip() or str(item.get("proposed_key", "note")).strip()
                        note = str(item.get("caregiver_note", "")).strip()
                        if note:
                            lines.append(f"  - {topic} — Caregiver guidance: {note}")
                        else:
                            lines.append(f"  - {topic} — Respond gently without arguing or confirming as literal fact.")

        if self.memory is not None and self.settings.features.enable_memory:
            if resolved_tier in {"caretaker", "helper"}:
                list_due_notes = getattr(self.memory, "list_due_prompt_notes", None)
                if callable(list_due_notes):
                    try:
                        due_notes = list(list_due_notes(limit=8))
                    except Exception:
                        due_notes = []
                    active_notes = [
                        n for n in due_notes
                        if str(n.get("prompt_note", "")).strip() or str(n.get("title", "")).strip()
                    ]
                    if active_notes:
                        header = (
                            "- Caregiver Check-In Notes, Questions & Instructions for today (bring up naturally when appropriate):"
                            if resolved_tier == "caretaker"
                            else "- Today's personal reminders & routine items (mention concisely only if helpful):"
                        )
                        lines.append(header)
                        for item in active_notes:
                            cat = str(item.get("category", "checkin")).strip()
                            title = str(item.get("title", "")).strip()
                            note = str(item.get("prompt_note", "")).strip()
                            prio = str(item.get("priority", "medium")).strip()
                            detail = f"{title} — {note}" if note and title else (note or title)
                            lines.append(f"  - [{cat} / {prio}] {detail}")

            if resolved_tier in {"helper", "caretaker"}:
                list_checklists = getattr(self.memory, "list_checklists", None)
                if callable(list_checklists):
                    try:
                        checklists = [c for c in list_checklists() if c.get("enabled", True)]
                    except Exception:
                        checklists = []
                    if checklists:
                        titles = ", ".join(str(c.get("title", "Checklist")) for c in checklists[:5])
                        lines.append(
                            f"- Routine checklists available via show_checklist: {titles}."
                        )

            list_gallery = getattr(self.memory, "list_gallery_items", None)
            if callable(list_gallery):
                try:
                    gallery_items = list(list_gallery(limit=12))
                except Exception:
                    gallery_items = []
                if gallery_items:
                    sample_titles = ", ".join(
                        f"{i.get('title', 'item')} ({i.get('kind', 'media')})"
                        for i in gallery_items[:6]
                    )
                    gallery_label = "Caregiver gallery" if resolved_tier == "caretaker" else "Saved media library"
                    lines.append(
                        f"- {gallery_label} has {len(gallery_items)} saved item(s) available locally "
                        f"(check before web search): {sample_titles}."
                    )

        lines.append(
            "- Use these cues naturally when opening or continuing conversation "
            "(for example, time-of-day routines, outdoor weather, or favorite topics). "
            "Do not read them back like a list or invent details that are not listed."
        )
        return "\n".join(lines)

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
        self._cancel_idle_timer()
        self._cancel_pending_end_task()
        self._finish_pending_choice(None)

        try:
            await self.voice.stop()
        finally:
            if self.memory is not None and self.settings.features.enable_memory:
                self.memory.end_session(session_id, status="completed")

        self._state = SessionState.ENDED
        await self._reset_stuck_scene("idle")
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
                    add_review = getattr(self.memory, "add_review_item", None)
                    if callable(add_review) and self._active_tier == "caretaker":
                        for item in summary.get("review_items") or []:
                            try:
                                add_review(
                                    session_id=session_id,
                                    kind=str(item.get("kind", "follow_up")),
                                    item_type=str(item.get("item_type", "")),
                                    urgency=str(item.get("urgency", "medium")),
                                    title=str(item.get("title", "")),
                                    detail=str(item.get("detail", "")),
                                    follow_up_question=str(item.get("follow_up_question", "")),
                                    custom_options=item.get("custom_options") if isinstance(item.get("custom_options"), list) else None,
                                    suggested_action=str(item.get("suggested_action", "")),
                                    source=str(item.get("source", "post_session")),
                                )
                            except Exception:
                                continue
                preview = str(summary.get("summary_text", "")).strip()
                suffix = f" {preview}" if preview else ""
                await self.display.show_notice(
                    f"Post-session analysis completed for {session_id}.{suffix}"
                )
            except Exception as exc:
                logger.exception("Post-session analysis failed for %s", session_id)
                await self.display.show_notice(f"Post-session analysis skipped: {exc}")

        # Score any structured assessment runs captured during this session (post-session only).
        if (
            self.memory is not None
            and self.settings.features.enable_memory
            and self.assessment_analyzer is not None
            and self.assessment_protocols
        ):
            try:
                runs = self.memory.list_assessment_runs(session_id=session_id)
                for run in runs:
                    if run.get("status") not in {"completed", "aborted"}:
                        continue
                    protocol = self.assessment_protocols.get(run["protocol_id"])
                    if protocol is None:
                        continue
                    score = await self.assessment_analyzer.score(run, protocol)
                    self.memory.save_assessment_score(score)
                    await self.display.show_notice(
                        f"Scored assessment {run['protocol_id']} ({run['run_id']}): {score['summary_text']}"
                    )
            except Exception as exc:
                logger.exception("Post-session assessment scoring failed for %s", session_id)
                await self.display.show_notice(f"Assessment scoring skipped: {exc}")

        if event.metadata.get("exit_app"):
            self._stop_event.set()
        else:
            resumed_ok = await self._resume_trigger()
            self._state = SessionState.IDLE
            if self.settings.features.enable_wakeword:
                if resumed_ok:
                    await self.display.show_status(
                        self._state,
                        f"Waiting for wakeword '{self.settings.wakeword_model}'...",
                    )
                else:
                    await self.display.show_notice(
                        "Wakeword listener could not re-open the microphone; type 'start' to begin a new session or 'quit' to exit."
                    )

    def _reset_idle_timer(self) -> None:
        self._cancel_idle_timer()
        if self.idle_timeout_s <= 0 or not self._active_session_id:
            return
        expected_session_id = self._active_session_id
        self._idle_task = asyncio.create_task(self._watch_idle(expected_session_id))

    def _cancel_idle_timer(self) -> None:
        task = self._idle_task
        self._idle_task = None
        if task is not None and not task.done():
            task.cancel()

    def _cancel_pending_end_task(self) -> None:
        task = self._pending_end_task
        if task is None or task is asyncio.current_task():
            return
        self._pending_end_task = None
        if not task.done():
            task.cancel()

    async def _watch_idle(self, expected_session_id: str) -> None:
        try:
            await asyncio.sleep(self.idle_timeout_s)
            if self._active_session_id == expected_session_id and not self._paused:
                await self.handle_event(
                    SessionEvent(
                        event_type=SessionEventType.END_SESSION,
                        source="idle_timeout",
                    )
                )
        except asyncio.CancelledError:
            raise

    async def _pause_trigger(self) -> None:
        pause_fn = getattr(self.trigger, "pause", None)
        if callable(pause_fn):
            await pause_fn()

    async def _resume_trigger(self) -> bool:
        resume_fn = getattr(self.trigger, "resume", None)
        if not callable(resume_fn):
            return True
        try:
            await resume_fn()
            return True
        except Exception as exc:
            logger.exception("Failed to resume trigger after session end")
            await self.display.show_notice(f"Could not resume trigger: {exc}")
            return False

    async def _shutdown(self) -> None:
        self._cancel_idle_timer()
        self._cancel_pending_end_task()
        try:
            if self._active_session_id is not None:
                await self._end_session(
                    SessionEvent(
                        event_type=SessionEventType.END_SESSION,
                        source="shutdown",
                        metadata={"exit_app": True},
                    )
                )
        finally:
            await self.trigger.stop()
            stop_display = getattr(self.display, "stop", None)
            if callable(stop_display):
                await stop_display()

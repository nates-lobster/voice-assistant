"""Live administration-only tools for structured assessments & exercises.

Design principle:
- The live voice model NEVER sees the scoring rubric and NEVER grades/scores the speaker.
- For `phase_gated=True` protocols (e.g., CVLT-style multi-trial word recall), the live
  model receives **only one phase at a time** via `start_assessment_run` and
  `advance_assessment_phase`, preventing future word lists or hints from leaking.
- Phase boundaries and delayed pause state (`paused_for_delay`) are persisted to SQLite
  so long-delay recall (e.g., 20 minutes) survives ending and restarting a session.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from care_assistant.assessments.registry import AssessmentProtocol
from care_assistant.core.events import TranscriptTurn, utc_now_iso
from care_assistant.memory.base import MemoryStore
from care_assistant.memory.tools import LiveToolSpec

logger = logging.getLogger(__name__)


# Speaker-authorization gate: while a phase is on screen the model is NOT allowed to
# advance on its own. The gate opens only when the speaker taps the hard-coded "Done"
# button (or the run is cleared). This is what stops the model from moving on before the
# speaker finished, or stalling while it waits for the speaker.
_GATE: dict[str, bool] = {"held": False, "released": False}


def release_assessment_gate() -> None:
    """Open the advance gate (called when the speaker presses the Done button)."""
    _GATE["held"] = False
    _GATE["released"] = True


def _set_gate(held: bool) -> None:
    if held:
        _GATE["held"] = True
        _GATE["released"] = False
    else:
        _GATE["held"] = False


def _turns_to_payload(turns: list[TranscriptTurn]) -> list[dict[str, Any]]:
    return [
        {
            "role": turn.role,
            "text": turn.text,
            "timestamp": turn.timestamp,
        }
        for turn in turns
    ]


def build_assessment_tools(
    protocols: dict[str, AssessmentProtocol],
    memory: MemoryStore,
    *,
    get_active_session_id: Callable[[], str | None],
    get_session_turns: Callable[[], list[TranscriptTurn]],
    on_delay_scheduled: Callable[[str, str, str], str | None] | None = None,
    on_phase_display: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None,
    speak_timed_sequence: Callable[[list[str], float], Awaitable[None]] | None = None,
    speak_word_list: Callable[[list[str], float], Awaitable[None]] | None = None,
    set_assessment_hold: Callable[[bool], None] | None = None,
    on_context_reset: Callable[[str], Awaitable[None]] | None = None,
) -> tuple[LiveToolSpec, ...]:
    """Build administration-only live tools backed by loaded JSON protocols and SQLite."""

    active_runs: dict[str, dict[str, Any]] = {}

    def _toggle_hold(enabled: bool) -> None:
        if set_assessment_hold is not None:
            _set_gate(enabled)
            try:
                set_assessment_hold(enabled)
            except Exception:
                pass

    def _with_done_hint(text: str) -> str:
        """Make sure every phase tells the speaker what the on-screen button does."""
        base = (text or "").strip() or "Take all the time you need."
        if "done" in base.lower() and "press" in base.lower():
            return base
        return f"{base} Press Done when you are finished."

    def _phase_progress(phase: Any) -> dict[str, Any]:
        """Index/total + per-phase labels so the tablet can draw a real stepper."""
        phase_id = str(getattr(phase, "phase_id", ""))
        for protocol in protocols.values():
            ids = [str(getattr(p, "phase_id", "")) for p in protocol.phases]
            if phase_id not in ids:
                continue
            idx = ids.index(phase_id)
            return {
                "phase_index": idx,
                "phase_total": len(ids),
                "phase_steps": [
                    {
                        "phase_id": pid,
                        "label": str(getattr(p, "label", "") or "").strip()
                        or f"Step {i + 1}",
                    }
                    for i, (pid, p) in enumerate(zip(ids, protocol.phases))
                ],
            }
        return {}

    async def _reset_context(note: str) -> None:
        """Hand the model a compact log instead of a growing verbatim transcript.

        Long assessment runs otherwise accumulate a huge conversation that the model keeps
        re-reading — which is what produced "Failed to parse tool call arguments as JSON".
        """
        if on_context_reset is None or not note.strip():
            return
        try:
            await on_context_reset(note.strip())
        except Exception:
            logger.debug("assessment context reset failed", exc_info=True)

    def _phase_log_note(meta: dict[str, Any], next_index: int, protocol: Any) -> str:
        entries = meta.get("phase_log") or []
        done = []
        for entry in entries:
            turns = entry.get("turns") or []
            label = str(entry.get("phase_id") or entry.get("phase_index", "?"))
            done.append(f"{label} ({len(turns)} captured turn(s))")
        total = len(protocol.phases)
        current = protocol.phases[next_index] if 0 <= next_index < total else None
        lines = [
            f"Assessment run {meta.get('protocol_id', '')} is in progress.",
            "Completed phases so far: " + (", ".join(done) if done else "none"),
        ]
        if current is not None:
            lines.append(
                f"Now on phase {next_index + 1} of {total}: "
                f"{getattr(current, 'label', '') or getattr(current, 'phase_id', '')}."
            )
        lines.append(
            "The earlier conversation has been set aside to keep the context short; "
            "this note is your memory of what already happened. Do not re-ask anything "
            "that is already in this log."
        )
        return "\n".join(lines)

    async def _emit_phase_display(phase: Any, *, hold_immediately: bool = True) -> None:
        policy = str(getattr(phase, "display_policy", "neutral_only")).strip().lower()
        phase_id = str(getattr(phase, "phase_id", ""))
        # The screen always shows the phase immediately (stepper + hard-coded buttons),
        # including word-list phases: the model must never start speaking before the
        # speaker can see which phase this is. The buttons stay locked while the model
        # (or the hardware-timed reader) is talking.
        if policy != "yes_no_card" and hold_immediately:
            _toggle_hold(True)
        elif policy == "yes_no_card":
            _toggle_hold(False)

        if on_phase_display is None:
            return
        if policy == "yes_no_card":
            await on_phase_display(
                "choices",
                {
                    "prompt": "Was that word on the first list?",
                    "options": [
                        {"id": "yes", "label": "Yes"},
                        {"id": "no", "label": "No"},
                    ],
                    "phase_id": phase_id,
                },
            )
        else:
            # Distraction-free recall screen showing live spoken transcript + Next/Done gate.
            await on_phase_display(
                "assessment_neutral",
                {
                    "label": getattr(phase, "label", "") or "Listening — take your time",
                    "phase_label": getattr(phase, "label", "") or "",
                    "phase_id": phase_id,
                    "phase_started_at": utc_now_iso(),
                    "await_manual_continue": True,
                    **_phase_progress(phase),
                    # Hard-coded tablet buttons: "Next" unlocks when the model finishes
                    # reading the instructions, "Done" advances the phase.
                    "assessment_buttons": {"next": True, "done": True},
                    "instruction": _with_done_hint(getattr(phase, "instruction_to_speaker", "")),
                },
            )

    async def _clear_phase_display() -> None:
        _toggle_hold(False)
        if on_phase_display is not None:
            await on_phase_display("active", {})

    def _close_open_phase(meta: dict[str, Any], notes: str = "") -> None:
        turns = get_session_turns()
        phase_log: list[dict[str, Any]] = meta["phase_log"]
        if not phase_log:
            return
        current_entry = phase_log[-1]
        start_idx = int(meta["phase_start_index"])
        sliced = turns[start_idx:]
        current_entry["ended_at"] = utc_now_iso()
        current_entry["turns"] = _turns_to_payload(sliced)
        if notes:
            current_entry["notes"] = notes
        meta["accumulated_turns"].extend(current_entry["turns"])
        meta["phase_start_index"] = len(turns)

    def _protocol_when_to_use(p: AssessmentProtocol) -> str:
        pid = p.protocol_id.lower()
        if "cvlt" in pid:
            return (
                "Formal structured memory test (16-word list learning and recall). "
                "Use whenever the speaker asks for a 'memory test', 'cognitive test', or 'word list test'."
            )
        if "story_retell" in pid:
            return (
                "Optional short story recall exercise (Clara's bakery story). "
                "Use ONLY when the speaker specifically asks for a 'story exercise' or 'story recall' — "
                "NOT for general 'memory test' or casual memory chat."
            )
        if p.mode == "assessment":
            return "Structured memory assessment. Use only when the speaker explicitly asks for a test."
        return "Optional guided exercise. For casual open-ended memory chat, just converse naturally instead."

    async def _list_assessment_protocols(_args: dict[str, Any]) -> dict[str, Any]:
        return {
            "count": len(protocols),
            "note": (
                "For casual open-ended memory exercises (e.g. 'Tell me about yourself' or "
                "'What did you eat for dinner yesterday?'), do NOT start a protocol — just chat warmly. "
                "When the speaker asks for a 'memory test', pick cvlt_style_v1 (mode='assessment')."
            ),
            "protocols": [
                {
                    "protocol_id": p.protocol_id,
                    "version": p.version,
                    "title": p.title,
                    "mode": p.mode,
                    "phase_gated": p.phase_gated,
                    "total_phases": len(p.phases),
                    "description": p.description,
                    "when_to_use": _protocol_when_to_use(p),
                }
                for p in protocols.values()
            ],
        }

    async def _start_assessment_run(args: dict[str, Any]) -> dict[str, Any]:
        session_id = get_active_session_id()
        if not session_id:
            return {"started": False, "error": "No active session."}
        protocol_id = str(args.get("protocol_id", "")).strip()
        protocol = protocols.get(protocol_id)
        if protocol is None:
            return {
                "started": False,
                "error": f"Unknown protocol_id {protocol_id!r}. Available: {sorted(protocols.keys())}",
            }

        run_id = f"run-{uuid.uuid4().hex[:10]}"
        turns_now = get_session_turns()
        start_index = len(turns_now)
        initial_phase_log: list[dict[str, Any]] = []
        if protocol.phase_gated:
            first_phase = protocol.phases[0]
            initial_phase_log.append(
                {
                    "phase_id": first_phase.phase_id,
                    "phase_index": 0,
                    "started_at": utc_now_iso(),
                    "turns": [],
                }
            )

        active_runs[run_id] = {
            "session_id": session_id,
            "protocol_id": protocol.protocol_id,
            "start_index": start_index,
            "phase_start_index": start_index,
            "current_phase_index": 0,
            "phase_log": initial_phase_log,
            "accumulated_turns": [],
        }
        memory.start_assessment_run(
            run_id=run_id,
            session_id=session_id,
            protocol_id=protocol.protocol_id,
            protocol_version=protocol.version,
        )

        if protocol.phase_gated:
            memory.update_assessment_run_phase(
                run_id=run_id,
                current_phase_index=0,
                phase_log=initial_phase_log,
                status="in_progress",
            )
            await _emit_phase_display(protocol.phases[0])
            await _reset_context(_phase_log_note(active_runs[run_id], 0, protocol))
            phase_payload = protocol.to_phase_payload(0)
            read_hint = (
                " Because read_list=true, call read_phase_words_timed(run_id) FIRST: that tool "
                "speaks this phase's introduction out loud and then reads the word list at exact "
                "steady 1-second intervals. Do NOT read the introduction or the words yourself, "
                "and do NOT call advance_assessment_phase until the speaker presses Done."
                if protocol.phases[0].read_list and speak_timed_sequence is not None
                else ""
            )
            return {
                "started": True,
                "run_id": run_id,
                "phase_gated": True,
                "instruction": (
                    "Deliver ONLY this phase now. Follow administration_guidelines strictly. "
                    "Do NOT score, grade, diagnose, or reveal future lists. "
                    "The tablet shows hard-coded buttons: 'Next' unlocks when your instructions "
                    "finish being read, and 'Done' appears while the speaker answers. "
                    "Do NOT interrupt or advance while the user pauses to think — wait quietly "
                    "until the user presses Done on screen or explicitly confirms they are completely done."
                    f"{read_hint} "
                    "When the speaker finishes this phase, call advance_assessment_phase."
                ),
                "protocol": phase_payload,
            }

        return {
            "started": True,
            "run_id": run_id,
            "phase_gated": False,
            "instruction": (
                "Follow administration_guidelines strictly. Do NOT score, grade, diagnose, "
                "or coach during delivery. Call finish_assessment_run when all phases conclude "
                "or if the speaker asks to stop early."
            ),
            "protocol": protocol.to_live_payload(),
        }

    def _speaker_says_done(meta: dict[str, Any]) -> bool:
        """True when the latest user turn in this phase explicitly signals completion."""
        start_idx = int(meta.get("phase_start_index", 0))
        try:
            turns = get_session_turns()
        except Exception:
            return False
        for turn in reversed(turns[start_idx:]):
            if turn.role != "user":
                continue
            text = (turn.text or "").lower()
            if not text:
                continue
            return any(
                phrase in text
                for phrase in (
                    "that's all",
                    "thats all",
                    "that is all",
                    "that's everything",
                    "that is everything",
                    "i am done",
                    "i'm done",
                    "im done",
                    "all done",
                    "i am finished",
                    "i'm finished",
                    "nothing else",
                    "i don't remember any more",
                    "i do not remember any more",
                    "no more words",
                    "that's it",
                    "thats it",
                )
            )
        return False

    async def _advance_assessment_phase(args: dict[str, Any]) -> dict[str, Any]:
        run_id = str(args.get("run_id", "")).strip()
        phase_notes = str(args.get("phase_notes", "")).strip()
        meta = active_runs.get(run_id)
        if meta is None:
            return {"advanced": False, "error": f"No active in-memory run {run_id!r} (try resume_assessment_run if paused for delay)."}
        protocol = protocols.get(meta["protocol_id"])
        if protocol is None:
            return {"advanced": False, "error": f"Protocol {meta['protocol_id']!r} not loaded."}

        current_idx = int(meta["current_phase_index"])
        current_phase = protocol.phases[current_idx]
        # Voice-only escape hatch: the speaker explicitly saying they are done counts as
        # pressing Done (no tablet attached, or they never touched it).
        if _GATE["held"] and not _GATE["released"] and _speaker_says_done(meta):
            _GATE["released"] = True
        if _GATE["held"] and not _GATE["released"]:
            return {
                "advanced": False,
                "waiting_for_speaker": True,
                "instruction": (
                    "The speaker has NOT finished this phase yet — the tablet still shows the "
                    "'Next'/'Done' button for this phase. Do NOT advance, do NOT ask the next "
                    "question. Stay on this phase and wait quietly until the speaker presses "
                    "Done on the tablet (that sends the continue signal)."
                ),
            }
        _toggle_hold(False)
        _close_open_phase(meta, notes=phase_notes)

        next_idx = current_idx + 1
        if next_idx >= len(protocol.phases):
            memory.update_assessment_run_phase(
                run_id=run_id,
                current_phase_index=current_idx,
                phase_log=meta["phase_log"],
                exchange_transcript=meta["accumulated_turns"],
            )
            await _clear_phase_display()
            return {
                "advanced": False,
                "all_phases_complete": True,
                "run_id": run_id,
                "instruction": "All phases are complete. Call finish_assessment_run with status='completed'.",
            }

        # Check if the completed phase requests a cross-session long delay before the next phase.
        if current_phase.next_delay_seconds > 0:
            resume_dt = datetime.now(timezone.utc) + timedelta(
                seconds=current_phase.next_delay_seconds
            )
            resume_iso = resume_dt.isoformat()
            memory.update_assessment_run_phase(
                run_id=run_id,
                current_phase_index=next_idx,
                phase_log=meta["phase_log"],
                status="paused_for_delay",
                resume_after=resume_iso,
                exchange_transcript=meta["accumulated_turns"],
                adherence_notes=phase_notes,
            )
            active_runs.pop(run_id, None)
            await _clear_phase_display()
            scheduled_job_id: str | None = None
            if on_delay_scheduled is not None:
                scheduled_job_id = on_delay_scheduled(run_id, protocol.protocol_id, resume_iso)
            payload: dict[str, Any] = {
                "advanced": True,
                "paused_for_delay": True,
                "run_id": run_id,
                "next_phase_index": next_idx,
                "delay_seconds": current_phase.next_delay_seconds,
                "resume_after": resume_iso,
                "instruction": (
                    f"Pause this activity warmly and let the speaker know you will check back "
                    f"after about {max(1, current_phase.next_delay_seconds // 60)} minute(s). "
                    "Do NOT preview the delayed questions."
                ),
            }
            if scheduled_job_id:
                payload["scheduled_job_id"] = scheduled_job_id
            return payload

        next_phase = protocol.phases[next_idx]
        meta["current_phase_index"] = next_idx
        meta["phase_log"].append(
            {
                "phase_id": next_phase.phase_id,
                "phase_index": next_idx,
                "started_at": utc_now_iso(),
                "turns": [],
            }
        )
        memory.update_assessment_run_phase(
            run_id=run_id,
            current_phase_index=next_idx,
            phase_log=meta["phase_log"],
            status="in_progress",
            exchange_transcript=meta["accumulated_turns"],
        )
        await _emit_phase_display(next_phase)
        await _reset_context(_phase_log_note(meta, next_idx, protocol))
        read_hint = (
            " Call read_phase_words_timed(run_id) FIRST: that tool speaks this phase's introduction "
            "out loud and then delivers the word list at exact steady timing. Do not read the "
            "introduction or the words yourself, and do not advance until the speaker presses Done."
            if next_phase.read_list and speak_timed_sequence is not None
            else ""
        )
        return {
            "advanced": True,
            "paused_for_delay": False,
            "run_id": run_id,
            "instruction": (
                "Deliver ONLY this phase now. Do NOT interrupt or rush while the user thinks; "
                "wait quietly until they press Done on screen or confirm they are done."
                f"{read_hint}"
            ).strip(),
            "protocol": protocol.to_phase_payload(next_idx),
        }

    async def _list_pending_assessment_runs(_args: dict[str, Any]) -> dict[str, Any]:
        paused = memory.list_assessment_runs(status="paused_for_delay")
        return {
            "count": len(paused),
            "runs": [
                {
                    "run_id": r["run_id"],
                    "protocol_id": r["protocol_id"],
                    "current_phase_index": r.get("current_phase_index", 0),
                    "resume_after": r.get("resume_after"),
                }
                for r in paused
            ],
        }

    async def _resume_assessment_run(args: dict[str, Any]) -> dict[str, Any]:
        run_id = str(args.get("run_id", "")).strip()
        stored = memory.get_assessment_run(run_id)
        if stored is None:
            return {"resumed": False, "error": f"Unknown run_id {run_id!r}."}
        if stored["status"] != "paused_for_delay":
            return {"resumed": False, "error": f"Run {run_id!r} is status={stored['status']!r}, not paused_for_delay."}
        protocol = protocols.get(stored["protocol_id"])
        if protocol is None:
            return {"resumed": False, "error": f"Protocol {stored['protocol_id']!r} not loaded."}

        phase_idx = int(stored.get("current_phase_index") or 0)
        phase = protocol.phases[phase_idx]
        phase_log = list(stored.get("phase_log") or [])
        phase_log.append(
            {
                "phase_id": phase.phase_id,
                "phase_index": phase_idx,
                "started_at": utc_now_iso(),
                "turns": [],
            }
        )
        turns_now = get_session_turns()
        active_runs[run_id] = {
            "session_id": get_active_session_id() or stored["session_id"],
            "protocol_id": protocol.protocol_id,
            "start_index": len(turns_now),
            "phase_start_index": len(turns_now),
            "current_phase_index": phase_idx,
            "phase_log": phase_log,
            "accumulated_turns": list(stored.get("exchange_transcript") or []),
        }
        memory.update_assessment_run_phase(
            run_id=run_id,
            current_phase_index=phase_idx,
            phase_log=phase_log,
            status="in_progress",
        )
        await _emit_phase_display(phase)
        return {
            "resumed": True,
            "run_id": run_id,
            "protocol": protocol.to_phase_payload(phase_idx),
        }

    async def _finish_assessment_run(args: dict[str, Any]) -> dict[str, Any]:
        run_id = str(args.get("run_id", "")).strip()
        status = str(args.get("status", "completed")).strip().lower() or "completed"
        adherence_notes = str(args.get("adherence_notes", "")).strip()
        if status not in {"completed", "aborted"}:
            status = "completed"

        meta = active_runs.pop(run_id, None)
        if meta is None:
            return {"saved": False, "error": f"Unknown or already-finished run_id {run_id!r}."}

        protocol = protocols.get(meta["protocol_id"])
        if protocol is not None and protocol.phase_gated:
            _close_open_phase(meta, notes=adherence_notes)
            exchange_payload = list(meta["accumulated_turns"])
            memory.finish_assessment_run(
                run_id=run_id,
                status=status,
                exchange_transcript=exchange_payload,
                adherence_notes=adherence_notes,
                phase_log=meta["phase_log"],
                current_phase_index=int(meta["current_phase_index"]),
            )
        else:
            turns = get_session_turns()
            sliced = turns[meta["start_index"] :]
            exchange_payload = _turns_to_payload(sliced)
            memory.finish_assessment_run(
                run_id=run_id,
                status=status,
                exchange_transcript=exchange_payload,
                adherence_notes=adherence_notes,
            )

        await _clear_phase_display()
        return {
            "saved": True,
            "run_id": run_id,
            "protocol_id": meta["protocol_id"],
            "status": status,
            "captured_turns": len(exchange_payload),
            "note": "Exchange transcript saved for separate post-session rubric analysis.",
        }

    async def _read_phase_words_timed(args: dict[str, Any]) -> dict[str, Any]:
        run_id = str(args.get("run_id", "")).strip()
        meta = active_runs.get(run_id)
        if meta is None:
            return {"spoken": False, "error": f"No active run {run_id!r}."}
        protocol = protocols.get(meta["protocol_id"])
        if protocol is None:
            return {"spoken": False, "error": f"Protocol {meta['protocol_id']!r} not loaded."}
        phase_idx = int(meta["current_phase_index"])
        phase = protocol.phases[phase_idx]
        words: list[str] = []
        if phase.stimuli_list and phase.stimuli_list in protocol.word_lists:
            words = [
                str(entry["word"]).strip()
                for entry in protocol.word_lists[phase.stimuli_list]
                if str(entry.get("word", "")).strip()
            ]
        elif phase.stimuli:
            words = [str(w).strip() for w in phase.stimuli if str(w).strip()]
        if not words:
            return {"spoken": False, "error": "Current phase has no word list to read."}
        if speak_timed_sequence is None:
            return {
                "spoken": False,
                "words": words,
                "error": "Hardware-timed sequence playback is unavailable in this voice mode.",
            }
        raw_gap = args.get("gap_s", 1.0)
        try:
            gap_s = max(0.3, min(4.0, float(raw_gap)))
        except (TypeError, ValueError):
            gap_s = 1.0
        # Always read the phase introduction out loud before the word list, so a model
        # that calls this tool immediately can never skip the instructions and jump
        # straight into the list.
        intro = str(getattr(phase, "instruction_to_speaker", "") or "").strip()
        if intro:
            await speak_timed_sequence([intro], gap_s=0.6)
        # Prefer the single-synthesis list reader (clear words, no slurring); fall back
        # to the per-word hardware-timed reader.
        if speak_word_list is not None:
            await speak_word_list(words, gap_s)
        else:
            await speak_timed_sequence(words, gap_s)
        _toggle_hold(True)
        if on_phase_display is not None and str(getattr(phase, "display_policy", "neutral_only")).strip().lower() != "yes_no_card":
            await on_phase_display(
                "assessment_neutral",
                {
                    "label": getattr(phase, "label", "") or "Listening — take your time",
                    "phase_label": getattr(phase, "label", "") or "",
                    "phase_id": str(getattr(phase, "phase_id", "")),
                    "phase_started_at": utc_now_iso(),
                    "await_manual_continue": True,
                    "assessment_buttons": {"next": True, "done": True},
                    **_phase_progress(phase),
                    "instruction": "Speak all the words you remember, then press Done when finished.",
                },
            )
        return {
            "spoken": True,
            "word_count": len(words),
            "gap_s": gap_s,
            "instruction": (
                "The introduction and the word list have both been read aloud at steady exact timing. "
                "Do NOT repeat the words and do NOT interrupt while the user thinks — invite the speaker "
                "to tell you every word they remember and press Done on screen when they are finished."
            ),
        }

    specs: list[LiveToolSpec] = [
        LiveToolSpec(
            name="list_assessment_protocols",
            description=(
                "List available structured verbal/cognitive activity protocols and exercises "
                "that can be administered on request."
            ),
            properties={},
            required=(),
            handler=_list_assessment_protocols,
        ),
        LiveToolSpec(
            name="start_assessment_run",
            description=(
                "Start administering a structured protocol strictly according to its guidelines. "
                "When the speaker asks for a 'memory test', use protocol_id='cvlt_style_v1'. "
                "Use 'story_retell_exercise_v1' ONLY if they specifically ask for a story recall exercise. "
                "Do NOT call this for casual open-ended memory conversation (such as talking about "
                "their day or what they ate yesterday). Never score or judge live."
            ),
            properties={
                "protocol_id": {
                    "type": "string",
                    "description": "Exact protocol_id returned by list_assessment_protocols.",
                }
            },
            required=("protocol_id",),
            handler=_start_assessment_run,
        ),
        LiveToolSpec(
            name="advance_assessment_phase",
            description=(
                "Save the current phase transcript slice and fetch the next phase of a "
                "phase-gated assessment or exercise."
            ),
            properties={
                "run_id": {
                    "type": "string",
                    "description": "Exact run_id returned by start_assessment_run or resume_assessment_run.",
                },
                "phase_notes": {
                    "type": "string",
                    "description": "Optional neutral note about delivery during the completed phase.",
                },
            },
            required=("run_id",),
            handler=_advance_assessment_phase,
        ),
        LiveToolSpec(
            name="list_pending_assessment_runs",
            description=(
                "List any paused delayed-recall assessment runs waiting to resume after a delay."
            ),
            properties={},
            required=(),
            handler=_list_pending_assessment_runs,
        ),
        LiveToolSpec(
            name="resume_assessment_run",
            description=(
                "Resume a previously paused delayed-recall assessment run right at its next phase."
            ),
            properties={
                "run_id": {
                    "type": "string",
                    "description": "Exact run_id returned by list_pending_assessment_runs.",
                }
            },
            required=("run_id",),
            handler=_resume_assessment_run,
        ),
        LiveToolSpec(
            name="finish_assessment_run",
            description=(
                "Save the completed or stopped assessment exchange transcript for separate "
                "post-session rubric scoring."
            ),
            properties={
                "run_id": {
                    "type": "string",
                    "description": "Exact run_id returned by start_assessment_run.",
                },
                "status": {
                    "type": "string",
                    "description": "'completed' or 'aborted'.",
                },
                "adherence_notes": {
                    "type": "string",
                    "description": "Optional neutral note about delivery (e.g. skipped phase or pause requested).",
                },
            },
            required=("run_id",),
            handler=_finish_assessment_run,
        ),
    ]
    if speak_timed_sequence is not None:
        specs.append(
            LiveToolSpec(
                name="read_phase_words_timed",
                description=(
                    "Read the current phase's word list aloud directly through TTS with exact "
                    "steady pauses between words (bypassing LLM pacing). Use this whenever a "
                    "phase has read_list=true."
                ),
                properties={
                    "run_id": {
                        "type": "string",
                        "description": "Exact run_id returned by start_assessment_run.",
                    },
                    "gap_s": {
                        "type": "number",
                        "description": "Pause in seconds between words (default 1.0).",
                    },
                },
                required=("run_id",),
                handler=_read_phase_words_timed,
            )
        )
    return tuple(specs)

"""Live administration-only tools for structured assessments.

Design principle:
- The live voice model NEVER sees the scoring rubric and NEVER grades/scores the speaker.
- It only lists protocols, receives verbatim delivery guidelines/stimuli, and saves the
  captured exchange transcript slice for separate post-session rubric analysis.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from care_assistant.assessments.registry import AssessmentProtocol
from care_assistant.core.events import TranscriptTurn
from care_assistant.memory.base import MemoryStore
from care_assistant.memory.tools import LiveToolSpec


def build_assessment_tools(
    protocols: dict[str, AssessmentProtocol],
    memory: MemoryStore,
    *,
    get_active_session_id: Callable[[], str | None],
    get_session_turns: Callable[[], list[TranscriptTurn]],
) -> tuple[LiveToolSpec, ...]:
    """Build administration-only live tools backed by loaded JSON protocols and SQLite."""

    active_runs: dict[str, dict[str, Any]] = {}

    async def _list_assessment_protocols(_args: dict[str, Any]) -> dict[str, Any]:
        return {
            "count": len(protocols),
            "protocols": [
                {
                    "protocol_id": p.protocol_id,
                    "version": p.version,
                    "title": p.title,
                    "description": p.description,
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
        start_index = len(get_session_turns())
        active_runs[run_id] = {
            "session_id": session_id,
            "protocol_id": protocol.protocol_id,
            "start_index": start_index,
        }
        memory.start_assessment_run(
            run_id=run_id,
            session_id=session_id,
            protocol_id=protocol.protocol_id,
            protocol_version=protocol.version,
        )
        return {
            "started": True,
            "run_id": run_id,
            "instruction": (
                "Follow administration_guidelines strictly. Do NOT score, grade, diagnose, "
                "or coach during delivery. Call finish_assessment_run when all phases conclude "
                "or if the speaker asks to stop early."
            ),
            "protocol": protocol.to_live_payload(),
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

        turns = get_session_turns()
        sliced = turns[meta["start_index"] :]
        exchange_payload = [
            {
                "role": turn.role,
                "text": turn.text,
                "timestamp": turn.timestamp,
            }
            for turn in sliced
        ]
        memory.finish_assessment_run(
            run_id=run_id,
            status=status,
            exchange_transcript=exchange_payload,
            adherence_notes=adherence_notes,
        )
        return {
            "saved": True,
            "run_id": run_id,
            "protocol_id": meta["protocol_id"],
            "status": status,
            "captured_turns": len(exchange_payload),
            "note": "Exchange transcript saved for separate post-session rubric analysis.",
        }

    return (
        LiveToolSpec(
            name="list_assessment_protocols",
            description=(
                "List available structured verbal/cognitive activity protocols that can be "
                "administered on request."
            ),
            properties={},
            required=(),
            handler=_list_assessment_protocols,
        ),
        LiveToolSpec(
            name="start_assessment_run",
            description=(
                "Start administering a structured activity strictly according to its protocol "
                "guidelines. Never score or judge the speaker during the live conversation."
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
    )

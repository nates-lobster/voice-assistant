"""Async live tool definitions backed by `MemoryStore`.

Security & hallucination guardrails:
- `patient_facts` is strictly READ-ONLY during live conversations.
  No create/update/delete fact tool is ever registered with Gemini Live.
- `log_cognitive_checkin` is registered ONLY when `ENABLE_CHECKINS=true`
  and writes append-only, non-diagnostic observations for the active session.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from care_assistant.memory.base import MemoryStore

AsyncToolHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class LiveToolSpec:
    """Provider-agnostic async tool specification passed to VoiceSessionAdapter."""

    name: str
    description: str
    properties: dict[str, dict[str, Any]]
    required: tuple[str, ...]
    handler: AsyncToolHandler

    def to_function_declaration(self) -> dict[str, Any]:
        """Return a standard JSON Schema function declaration dictionary."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": self.properties,
                "required": list(self.required),
            },
        }


def build_memory_tools(
    memory: MemoryStore,
    *,
    get_active_session_id: Callable[[], str | None],
    include_checkins: bool = False,
) -> tuple[LiveToolSpec, ...]:
    """Construct read-only patient fact tools plus optional check-in logger."""

    async def _get_patient_fact(args: dict[str, Any]) -> dict[str, Any]:
        key = str(args.get("key", "")).strip()
        if not key:
            return {"found": False, "error": "Missing required argument 'key'."}
        value = memory.get_patient_fact(key)
        if value is None:
            return {"found": False, "key": key, "value": None}
        return {"found": True, "key": key, "value": value}

    async def _list_patient_facts(args: dict[str, Any]) -> dict[str, Any]:
        raw_category = args.get("category")
        category = str(raw_category).strip() if raw_category is not None else None
        facts = memory.list_patient_facts(category=category or None)
        return {
            "count": len(facts),
            "facts": [
                {
                    "key": fact["fact_key"],
                    "category": fact["category"],
                    "value": fact["fact_value"],
                }
                for fact in facts
            ],
        }

    tools: list[LiveToolSpec] = [
        LiveToolSpec(
            name="get_patient_fact",
            description=(
                "Read-only lookup for a single verified personal profile fact by key. "
                "Use before referencing personal details so you do not guess or invent facts."
            ),
            properties={
                "key": {
                    "type": "string",
                    "description": "Exact fact key, e.g. 'preferred_name' or 'favorite_music'.",
                }
            },
            required=("key",),
            handler=_get_patient_fact,
        ),
        LiveToolSpec(
            name="list_patient_facts",
            description=(
                "Read-only list of verified personal profile facts, optionally filtered by "
                "category (e.g. 'identity', 'family', 'preferences', 'routine')."
            ),
            properties={
                "category": {
                    "type": "string",
                    "description": "Optional category filter.",
                }
            },
            required=(),
            handler=_list_patient_facts,
        ),
    ]

    if include_checkins:

        async def _log_cognitive_checkin(args: dict[str, Any]) -> dict[str, Any]:
            session_id = get_active_session_id()
            if not session_id:
                return {"logged": False, "error": "No active session."}
            category = str(args.get("category", "")).strip()
            question_label = str(args.get("question_label", "")).strip()
            response_text = str(args.get("response_text", "")).strip()
            notes = str(args.get("notes", "")).strip()
            if not category or not question_label or not response_text:
                return {
                    "logged": False,
                    "error": "Arguments 'category', 'question_label', and 'response_text' are required.",
                }
            memory.log_cognitive_checkin(
                session_id=session_id,
                category=category,
                question_label=question_label,
                response_text=response_text,
                notes=notes,
            )
            return {
                "logged": True,
                "session_id": session_id,
                "category": category,
                "question_label": question_label,
            }

        tools.append(
            LiveToolSpec(
                name="log_cognitive_checkin",
                description=(
                    "Append a brief, strictly non-diagnostic observation from a gentle "
                    "conversational check-in during the active session. Never record clinical "
                    "diagnoses or medical conclusions."
                ),
                properties={
                    "category": {
                        "type": "string",
                        "description": "Short topic label, e.g. 'orientation', 'recall', 'mood'.",
                    },
                    "question_label": {
                        "type": "string",
                        "description": "Brief label for the prompt asked.",
                    },
                    "response_text": {
                        "type": "string",
                        "description": "Concise summary of the speaker's reply.",
                    },
                    "notes": {
                        "type": "string",
                        "description": "Optional non-clinical conversational note.",
                    },
                },
                required=("category", "question_label", "response_text"),
                handler=_log_cognitive_checkin,
            )
        )

    return tuple(tools)

"""Async live tool definitions backed by `MemoryStore`.

Security & authority guardrails by tier:
- `caretaker` (and default `allow_direct_fact_writes=False`):
  `patient_facts` is strictly READ-ONLY during live conversations.
  No create/update/delete fact tool is registered with the voice model;
  new details or possible delusions go through `propose_memory_candidate`.
- `coach` / `helper` (`allow_direct_fact_writes=True`):
  Independent users hold direct authority over their own workspace and
  `patient_facts` (`upsert_patient_fact` / `delete_patient_fact`).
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
    allow_direct_fact_writes: bool = False,
    include_unverified_review_tools: bool | None = None,
    fact_source: str = "voice_self_update",
) -> tuple[LiveToolSpec, ...]:
    """Construct profile memory tools with tier-aware write permissions."""

    use_review_queue = (
        (not allow_direct_fact_writes)
        if include_unverified_review_tools is None
        else bool(include_unverified_review_tools)
    )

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

    read_desc_prefix = "Personal profile" if allow_direct_fact_writes else "Read-only"
    tools: list[LiveToolSpec] = [
        LiveToolSpec(
            name="get_patient_fact",
            description=(
                f"{read_desc_prefix} lookup for a single personal profile entry by key. "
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
                f"{read_desc_prefix} list of personal profile entries, optionally filtered by "
                "category (e.g. 'basic_facts', 'personality', 'routines', 'family')."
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

    if allow_direct_fact_writes:

        async def _upsert_patient_fact(args: dict[str, Any]) -> dict[str, Any]:
            key = str(args.get("key", "")).strip()
            category = str(args.get("category", "basic_facts")).strip() or "basic_facts"
            value = str(args.get("value", "")).strip()
            if not key or not value:
                return {"saved": False, "error": "Arguments 'key' and 'value' are required."}
            upsert_fn = getattr(memory, "upsert_patient_fact", None)
            if not callable(upsert_fn):
                return {"saved": False, "error": "Direct fact writes are unavailable in this store."}
            upsert_fn(key, category, value, source=fact_source)
            return {
                "saved": True,
                "key": key,
                "category": category,
                "value": value,
            }

        async def _delete_patient_fact(args: dict[str, Any]) -> dict[str, Any]:
            key = str(args.get("key", "")).strip()
            if not key:
                return {"deleted": False, "error": "Missing required argument 'key'."}
            delete_fn = getattr(memory, "delete_patient_fact", None)
            if not callable(delete_fn):
                return {"deleted": False, "error": "Fact deletion is unavailable in this store."}
            removed = bool(delete_fn(key))
            return {"deleted": removed, "key": key}

        tools.extend(
            (
                LiveToolSpec(
                    name="upsert_patient_fact",
                    description=(
                        "Save or update a personal profile detail, goal, preference, or routine "
                        "directly when the user shares or updates it (Coach/Helper self-authority)."
                    ),
                    properties={
                        "key": {
                            "type": "string",
                            "description": "Short snake_case key, e.g. 'preferred_name' or 'training_goal'.",
                        },
                        "category": {
                            "type": "string",
                            "description": "'basic_facts', 'personality', 'routines', 'family', or 'goals'.",
                        },
                        "value": {
                            "type": "string",
                            "description": "Concise detail value to save.",
                        },
                    },
                    required=("key", "value"),
                    handler=_upsert_patient_fact,
                ),
                LiveToolSpec(
                    name="delete_patient_fact",
                    description=(
                        "Delete a personal profile detail or outdated preference when the user asks "
                        "to remove or forget it."
                    ),
                    properties={
                        "key": {
                            "type": "string",
                            "description": "Exact fact key to delete.",
                        }
                    },
                    required=("key",),
                    handler=_delete_patient_fact,
                ),
            )
        )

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

    if use_review_queue:

        async def _propose_memory_candidate(args: dict[str, Any]) -> dict[str, Any]:
            proposed_key = str(args.get("proposed_key", "")).strip()
            category = str(args.get("category", "other")).strip() or "other"
            proposed_value = str(args.get("proposed_value", "")).strip()
            confidence = str(args.get("confidence", "unverified")).strip().lower() or "unverified"
            speaker_context = str(args.get("speaker_context", "")).strip()
            if not proposed_key or not proposed_value:
                return {
                    "queued": False,
                    "error": "Arguments 'proposed_key' and 'proposed_value' are required.",
                }
            candidate_id = memory.add_memory_candidate(
                session_id=get_active_session_id(),
                proposed_key=proposed_key,
                category=category,
                proposed_value=proposed_value,
                confidence=confidence,
                speaker_context=speaker_context,
            )
            return {
                "queued": True,
                "candidate_id": candidate_id,
                "status": "pending",
                "note": (
                    "Saved as unverified candidate for caregiver review. Verified patient_facts "
                    "were NOT modified."
                ),
            }

        async def _list_unverified_notes(args: dict[str, Any]) -> dict[str, Any]:
            raw_status = args.get("status")
            status_filter = str(raw_status).strip().lower() if raw_status else None
            candidates = memory.list_memory_candidates(status=status_filter, limit=25)
            return {
                "count": len(candidates),
                "guidance": (
                    "Treat 'pending' or 'needs_context' entries as UNVERIFIED — never state them "
                    "as confirmed fact, and follow any caregiver_note empathetically."
                ),
                "notes": [
                    {
                        "id": item["id"],
                        "key": item["proposed_key"],
                        "category": item["category"],
                        "value": item["proposed_value"],
                        "confidence": item["confidence"],
                        "status": item["status"],
                        "caregiver_note": item["caregiver_note"],
                    }
                    for item in candidates
                ],
            }

        tools.extend(
            (
                LiveToolSpec(
                    name="propose_memory_candidate",
                    description=(
                        "Save a new personal detail, preference, event, or unverified belief "
                        "mentioned by the speaker into the caregiver review queue WITHOUT modifying "
                        "verified patient_facts. Use category='unverified_belief' and "
                        "confidence='needs_context' when something may be a memory mix-up or delusion."
                    ),
                    properties={
                        "proposed_key": {
                            "type": "string",
                            "description": "Short key, e.g. 'favorite_food' or 'belief_visiting_brother'.",
                        },
                        "category": {
                            "type": "string",
                            "description": "'preference', 'personal', 'event', 'unverified_belief', or 'other'.",
                        },
                        "proposed_value": {
                            "type": "string",
                            "description": "Concise neutral summary of what the speaker shared.",
                        },
                        "confidence": {
                            "type": "string",
                            "description": "'unverified', 'low', or 'needs_context'.",
                        },
                        "speaker_context": {
                            "type": "string",
                            "description": "Optional brief context or quote from the conversation.",
                        },
                    },
                    required=("proposed_key", "proposed_value"),
                    handler=_propose_memory_candidate,
                ),
                LiveToolSpec(
                    name="list_unverified_notes",
                    description=(
                        "Read-only lookup of unverified memory candidates and caregiver context notes "
                        "so you can empathetically remember past mentions or beliefs without treating "
                        "them as verified facts."
                    ),
                    properties={
                        "status": {
                            "type": "string",
                            "description": "Optional filter: 'pending', 'contextualized', or 'approved'.",
                        }
                    },
                    required=(),
                    handler=_list_unverified_notes,
                ),
            )
        )

    return tuple(tools)

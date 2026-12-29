"""Optional post-session async reasoning adapters (strictly outside live voice loop).

Runs strictly AFTER `VoiceSessionAdapter.stop()` completes. Never import or call
these analyzers inside the real-time audio pipeline.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

from care_assistant.analysis.base import NoOpPostSessionAnalyzer, PostSessionAnalyzer
from care_assistant.core.config import Settings
from care_assistant.core.events import TranscriptTurn

NON_DIAGNOSTIC_NOTICE = (
    "Non-diagnostic observational summary only; not medical advice or a clinical assessment."
)

_URGENCY_RANK = {"urgent": 0, "high": 1, "medium": 2, "low": 3}

_DISALLOWED_CLINICAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bdiagnosed with\b", re.IGNORECASE),
    re.compile(r"\bclinical diagnosis\b", re.IGNORECASE),
    re.compile(r"\bprescribe\b", re.IGNORECASE),
    re.compile(r"\bstop taking (your )?medication\b", re.IGNORECASE),
    re.compile(r"\bincrease (your )?dosage\b", re.IGNORECASE),
    re.compile(r"\bdecrease (your )?dosage\b", re.IGNORECASE),
    re.compile(r"\bdefinitely has (alzheimer|dementia)\b", re.IGNORECASE),
)

_URGENT_CONCERN_PATTERNS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(r"\b(fell|fall|fallen|slipped|hit my head|can'?t get up)\b", re.IGNORECASE),
        "Possible fall mentioned",
        "Check in promptly to confirm safety and comfort.",
    ),
    (
        re.compile(r"\b(chest pain|can'?t breathe|short of breath|bleeding|fainted|passed out|emergency|call 911)\b", re.IGNORECASE),
        "Urgent safety or comfort concern",
        "Reach out right away to check in.",
    ),
    (
        re.compile(r"\b(lost|don'?t know where i am|scared to be alone|someone broke in)\b", re.IGNORECASE),
        "Distress or disorientation expressed",
        "Offer reassurance and check in personally.",
    ),
)

_HIGH_CONCERN_PATTERNS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(r"\b(dizzy|lightheaded|hurt|pain|ache|nauseous|sick|fever)\b", re.IGNORECASE),
        "Physical discomfort mentioned",
        "Follow up to see how they are feeling today.",
    ),
    (
        re.compile(r"\b(missed|forgot|skipped|ran out of|didn'?t take)\b.{0,28}\b(med|meds|medicine|pill|pills|medication)\b", re.IGNORECASE),
        "Medication routine mention",
        "Verify today's medication schedule.",
    ),
    (
        re.compile(r"\b(haven'?t eaten|didn'?t eat|no appetite|not drinking|thirsty|didn'?t sleep|couldn'?t sleep|up all night)\b", re.IGNORECASE),
        "Sleep, meal, or hydration note",
        "Check on meals, water, and rest.",
    ),
    (
        re.compile(r"\b(lonely|sad|crying|hopeless|overwhelmed|anxious|worried|frustrated)\b", re.IGNORECASE),
        "Emotional wellbeing note",
        "Consider a warm phone call or visit.",
    ),
)

_FACT_REVIEW_PATTERN = re.compile(
    r"\b(my daughter|my son|my wife|my husband|my sister|my brother|my cousin|grandkid|grandson|granddaughter|moved to|used to live|used to work|remember that i|favorite|birthday|allergic|doctor appointment|new hobby|saw someone|visitors?|came to visit|waiting on the porch|at the window)\b",
    re.IGNORECASE,
)

_ANALYZER_SYSTEM_PROMPT = """You summarize completed voice companion sessions for caregivers.
STRICT RULES:
- Strictly non-diagnostic: NEVER diagnose, interpret symptoms, predict disease progression, or recommend medication changes.
- Only describe observable conversational themes, turn counts, mood cues as stated by the speaker, and logged check-in responses.
- Do NOT append boilerplate disclaimer sentences to summary_text.
- Return valid JSON with keys:
  - "summary_text": 2-4 concise, neutral, factual sentences
  - "highlights": array of short strings (max 5)
  - "indicators": object of simple counts/observations (e.g. engagement_note, topics)
  - "review_items": array of notable prompts/cards for the caregiver to review, sorted urgent first (max 6). Each item has:
      - "kind": "concern" | "fact_review" | "follow_up" | "wellness_note"
      - "urgency": "urgent" | "high" | "medium" | "low"
      - "title": short clear headline
      - "detail": concise factual quote or summary from the conversation
      - "suggested_action": brief practical caregiver next step
      - "source": "user_concern" | "assistant_concern" | "fact_review" | "post_session"
"""


def _redact_clinical_text(text: str, flagged_phrases: list[str]) -> str:
    sanitized = text
    for pattern in _DISALLOWED_CLINICAL_PATTERNS:
        match = pattern.search(sanitized)
        if match:
            flagged_phrases.append(match.group(0))
            sanitized = pattern.sub("[redacted non-diagnostic boundary]", sanitized)
    return sanitized


def _sanitize_review_items(
    raw_items: Any,
    flagged_phrases: list[str],
) -> list[dict[str, str]]:
    if not isinstance(raw_items, list):
        return []
    cleaned: list[dict[str, str]] = []
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        title = _redact_clinical_text(str(entry.get("title", "")).strip(), flagged_phrases)
        detail = _redact_clinical_text(str(entry.get("detail", "")).strip(), flagged_phrases)
        if not title or not detail:
            continue
        kind = str(entry.get("kind", "follow_up")).strip().lower()
        if kind not in {"concern", "fact_review", "follow_up", "wellness_note"}:
            kind = "follow_up"
        urgency = str(entry.get("urgency", "medium")).strip().lower()
        if urgency not in _URGENCY_RANK:
            urgency = "medium"
        source = str(entry.get("source", "post_session")).strip().lower()
        if source not in {"user_concern", "assistant_concern", "fact_review", "post_session"}:
            source = "post_session"
        action = _redact_clinical_text(
            str(entry.get("suggested_action", "")).strip(),
            flagged_phrases,
        )
        cleaned.append(
            {
                "kind": kind,
                "urgency": urgency,
                "title": title[:120],
                "detail": detail[:320],
                "suggested_action": action[:160],
                "source": source,
            }
        )
    cleaned.sort(key=lambda item: _URGENCY_RANK.get(item["urgency"], 9))
    return cleaned[:8]


def _extract_local_review_items(
    turns: Sequence[TranscriptTurn],
    checkins: Sequence[dict[str, Any]],
) -> list[dict[str, str]]:
    """Deterministically surface urgent concerns and facts to review without an LLM."""
    items: list[dict[str, str]] = []
    seen_keys: set[tuple[str, str]] = set()

    def _add(
        *,
        kind: str,
        urgency: str,
        title: str,
        detail: str,
        suggested_action: str,
        source: str,
    ) -> None:
        key = (title.lower(), detail[:80].lower())
        if key in seen_keys:
            return
        seen_keys.add(key)
        items.append(
            {
                "kind": kind,
                "urgency": urgency,
                "title": title,
                "detail": detail[:280],
                "suggested_action": suggested_action,
                "source": source,
            }
        )

    for turn in turns:
        text = turn.text.strip()
        if not text:
            continue
        role = turn.role.lower()
        if role == "user":
            matched_urgent = False
            for pattern, title, action in _URGENT_CONCERN_PATTERNS:
                if pattern.search(text):
                    _add(
                        kind="concern",
                        urgency="urgent",
                        title=title,
                        detail=f'Speaker said: "{text}"',
                        suggested_action=action,
                        source="user_concern",
                    )
                    matched_urgent = True
                    break
            if matched_urgent:
                continue

            matched_high = False
            for pattern, title, action in _HIGH_CONCERN_PATTERNS:
                if pattern.search(text):
                    _add(
                        kind="concern",
                        urgency="high",
                        title=title,
                        detail=f'Speaker said: "{text}"',
                        suggested_action=action,
                        source="user_concern",
                    )
                    matched_high = True
                    break
            if not matched_high and _FACT_REVIEW_PATTERN.search(text):
                _add(
                    kind="fact_review",
                    urgency="medium",
                    title="Detail worth confirming",
                    detail=f'Speaker mentioned: "{text}"',
                    suggested_action="Confirm or update profile notes if helpful.",
                    source="fact_review",
                )
        elif role == "assistant":
            if re.search(r"\b(check with|caregiver|reach out|take a moment to rest|drink some water)\b", text, re.IGNORECASE):
                _add(
                    kind="follow_up",
                    urgency="medium",
                    title="Assistant suggested a follow-up",
                    detail=f'Companion noted: "{text}"',
                    suggested_action="Review context in the session transcript.",
                    source="assistant_concern",
                )

    for checkin in checkins:
        category = str(checkin.get("category", "check-in")).strip()
        response_text = str(checkin.get("response_text", "")).strip()
        if not response_text:
            continue
        is_high = any(p.search(response_text) for p, _, _ in _HIGH_CONCERN_PATTERNS)
        _add(
            kind="wellness_note",
            urgency="high" if is_high else "low",
            title=f"Check-in note ({category})",
            detail=response_text,
            suggested_action="Review alongside recent check-ins." if is_high else "",
            source="post_session",
        )

    items.sort(key=lambda item: _URGENCY_RANK.get(item["urgency"], 9))
    return items[:8]


def enforce_non_diagnostic_guardrails(
    summary: dict[str, Any],
    *,
    append_notice: bool = False,
) -> dict[str, Any]:
    """Redact disallowed clinical claims and structure summary + prioritized review items."""
    raw_text = str(summary.get("summary_text", "")).strip()
    flagged_phrases: list[str] = []
    sanitized_text = _redact_clinical_text(raw_text, flagged_phrases)

    # Strip any trailing boilerplate notice from conversation summaries unless explicitly requested.
    if append_notice:
        if NON_DIAGNOSTIC_NOTICE.lower() not in sanitized_text.lower():
            sanitized_text = (
                f"{sanitized_text} ({NON_DIAGNOSTIC_NOTICE})" if sanitized_text else NON_DIAGNOSTIC_NOTICE
            )
    else:
        sanitized_text = sanitized_text.replace(f"({NON_DIAGNOSTIC_NOTICE})", "").replace(
            NON_DIAGNOSTIC_NOTICE, ""
        ).strip()

    raw_highlights = summary.get("highlights")
    highlights = (
        [
            _redact_clinical_text(str(item).strip(), flagged_phrases)
            for item in raw_highlights
            if str(item).strip()
        ][:5]
        if isinstance(raw_highlights, list)
        else []
    )

    review_items = _sanitize_review_items(summary.get("review_items", []), flagged_phrases)

    raw_indicators = summary.get("indicators")
    indicators = dict(raw_indicators) if isinstance(raw_indicators, dict) else {}
    indicators["non_diagnostic"] = True
    if flagged_phrases:
        indicators["guardrail_redactions"] = flagged_phrases

    return {
        "session_id": str(summary["session_id"]),
        "summary_text": sanitized_text,
        "highlights": highlights,
        "indicators": indicators,
        "review_items": review_items,
        "analyzer_model": str(summary.get("analyzer_model", "unknown")),
    }


class LocalTranscriptSummaryAnalyzer:
    """Zero-API offline post-session summary + urgent review card generator."""

    async def analyze(
        self,
        session_id: str,
        turns: Sequence[TranscriptTurn],
        checkins: Sequence[dict[str, Any]],
    ) -> dict[str, Any]:
        user_turns = [t for t in turns if t.role.lower() == "user"]
        assistant_turns = [t for t in turns if t.role.lower() == "assistant"]
        user_words = sum(len(t.text.split()) for t in user_turns)
        assistant_words = sum(len(t.text.split()) for t in assistant_turns)
        categories = sorted({str(c.get("category", "")).strip() for c in checkins if c.get("category")})

        highlights: list[str] = []
        if user_turns:
            sample = user_turns[0].text.strip()
            highlights.append(f"Opening user remark: {sample[:80]}")
        if categories:
            highlights.append(f"Check-in categories covered: {', '.join(categories)}")

        summary_text = (
            f"Recorded {len(user_turns)} user turn(s) ({user_words} words) and "
            f"{len(assistant_turns)} assistant turn(s) ({assistant_words} words), "
            f"with {len(checkins)} check-in note(s)."
        )
        review_items = _extract_local_review_items(turns, checkins)

        return enforce_non_diagnostic_guardrails(
            {
                "session_id": session_id,
                "summary_text": summary_text,
                "highlights": highlights,
                "review_items": review_items,
                "indicators": {
                    "user_turn_count": len(user_turns),
                    "assistant_turn_count": len(assistant_turns),
                    "user_word_count": user_words,
                    "assistant_word_count": assistant_words,
                    "checkin_count": len(checkins),
                    "checkin_categories": categories,
                    "review_item_count": len(review_items),
                },
                "analyzer_model": "local-deterministic-v1",
            }
        )


class AnthropicPostSessionAnalyzer:
    """Optional post-session analyzer using Anthropic (e.g., Claude Haiku 5.5)."""

    def __init__(self, *, api_key: str, model: str) -> None:
        self.api_key = api_key.strip()
        self.model = model.strip()
        if not self.api_key or not self.model:
            raise ValueError(
                "AnthropicPostSessionAnalyzer requires POST_SESSION_API_KEY and POST_SESSION_MODEL."
            )

    async def analyze(
        self,
        session_id: str,
        turns: Sequence[TranscriptTurn],
        checkins: Sequence[dict[str, Any]],
    ) -> dict[str, Any]:
        try:
            import anthropic
        except ImportError as exc:
            raise RuntimeError(
                "Missing optional dependency 'anthropic'. Run `uv sync --extra analysis`."
            ) from exc

        user_payload = _format_session_payload(session_id, turns, checkins)

        client = anthropic.AsyncAnthropic(api_key=self.api_key)
        response = await client.messages.create(
            model=self.model,
            max_tokens=768,
            system=_ANALYZER_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_payload}],
        )
        raw_text = "".join(
            getattr(block, "text", "") for block in getattr(response, "content", [])
        ).strip()
        parsed = _parse_json_summary(raw_text)

        return enforce_non_diagnostic_guardrails(
            {
                "session_id": session_id,
                "summary_text": parsed.get("summary_text", raw_text),
                "highlights": parsed.get("highlights", []),
                "indicators": parsed.get("indicators", {}),
                "review_items": parsed.get("review_items", []),
                "analyzer_model": self.model,
            }
        )


class GeminiPostSessionAnalyzer:
    """Optional post-session analyzer using Google Gemini (`google-genai` SDK)."""

    DEFAULT_MODEL = "gemini-helium"

    def __init__(self, *, api_key: str, model: str = "") -> None:
        self.api_key = api_key.strip()
        self.model = model.strip() or self.DEFAULT_MODEL
        if not self.api_key:
            raise ValueError(
                "GeminiPostSessionAnalyzer requires POST_SESSION_API_KEY or GOOGLE_API_KEY / GEMINI_API_KEY."
            )

    async def analyze(
        self,
        session_id: str,
        turns: Sequence[TranscriptTurn],
        checkins: Sequence[dict[str, Any]],
    ) -> dict[str, Any]:
        import asyncio

        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise RuntimeError(
                "Missing optional dependency 'google-genai'. "
                "Run `uv sync --extra voice` or `uv sync --extra analysis`."
            ) from exc

        user_payload = _format_session_payload(session_id, turns, checkins)

        def _call_gemini() -> str:
            client = genai.Client(api_key=self.api_key)
            interactions = getattr(client, "interactions", None)
            if interactions is not None and hasattr(interactions, "create"):
                interaction = interactions.create(
                    model=self.model,
                    input=user_payload,
                    system_instruction=_ANALYZER_SYSTEM_PROMPT,
                    response_format={"type": "text", "mime_type": "application/json"},
                    store=False,
                )
                return str(getattr(interaction, "output_text", "") or "").strip()

            response = client.models.generate_content(
                model=self.model,
                contents=user_payload,
                config=types.GenerateContentConfig(
                    system_instruction=_ANALYZER_SYSTEM_PROMPT,
                    response_mime_type="application/json",
                ),
            )
            return str(getattr(response, "text", "") or "").strip()

        raw_text = await asyncio.to_thread(_call_gemini)
        parsed = _parse_json_summary(raw_text)

        return enforce_non_diagnostic_guardrails(
            {
                "session_id": session_id,
                "summary_text": parsed.get("summary_text", raw_text),
                "highlights": parsed.get("highlights", []),
                "indicators": parsed.get("indicators", {}),
                "review_items": parsed.get("review_items", []),
                "analyzer_model": self.model,
            }
        )


def _format_session_payload(
    session_id: str,
    turns: Sequence[TranscriptTurn],
    checkins: Sequence[dict[str, Any]],
) -> str:
    transcript_text = "\n".join(f"{t.role.upper()}: {t.text}" for t in turns) or "(empty transcript)"
    checkins_text = json.dumps(list(checkins), indent=2) if checkins else "[]"
    return (
        f"Session ID: {session_id}\n\n"
        f"Transcript:\n{transcript_text}\n\n"
        f"Logged Check-Ins:\n{checkins_text}"
    )


def _parse_json_summary(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    return {"summary_text": raw_text, "highlights": [], "indicators": {}, "review_items": []}


def build_post_session_analyzer(settings: Settings) -> PostSessionAnalyzer:
    """Select the configured post-session analyzer strictly outside the live loop."""
    if not settings.features.enable_post_session_analysis:
        return NoOpPostSessionAnalyzer()

    provider = settings.post_session_provider.strip().lower()
    if provider in {"", "local"}:
        return LocalTranscriptSummaryAnalyzer()
    if provider == "gemini":
        api_key = settings.post_session_api_key.strip() or settings.gemini_api_key.strip()
        return GeminiPostSessionAnalyzer(
            api_key=api_key,
            model=settings.post_session_model,
        )
    if provider == "anthropic":
        return AnthropicPostSessionAnalyzer(
            api_key=settings.post_session_api_key,
            model=settings.post_session_model,
        )
    raise ValueError(
        f"Unsupported POST_SESSION_PROVIDER: {settings.post_session_provider!r} "
        "(expected 'local', 'gemini', or 'anthropic')."
    )

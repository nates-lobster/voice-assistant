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

_DISALLOWED_CLINICAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bdiagnosed with\b", re.IGNORECASE),
    re.compile(r"\bclinical diagnosis\b", re.IGNORECASE),
    re.compile(r"\bprescribe\b", re.IGNORECASE),
    re.compile(r"\bstop taking (your )?medication\b", re.IGNORECASE),
    re.compile(r"\bincrease (your )?dosage\b", re.IGNORECASE),
    re.compile(r"\bdecrease (your )?dosage\b", re.IGNORECASE),
    re.compile(r"\bdefinitely has (alzheimer|dementia)\b", re.IGNORECASE),
)

_ANALYZER_SYSTEM_PROMPT = """You summarize completed voice companion sessions for caregivers.
STRICT RULES:
- Strictly non-diagnostic: NEVER diagnose, interpret symptoms, predict disease progression, or recommend medication changes.
- Only describe observable conversational themes, turn counts, mood cues as stated by the speaker, and logged check-in responses.
- Return valid JSON with keys:
  - "summary_text": 2-4 concise, neutral, factual sentences
  - "highlights": array of short strings (max 5)
  - "indicators": object of simple non-clinical counts/observations (e.g. engagement_note, topics)
"""


def enforce_non_diagnostic_guardrails(summary: dict[str, Any]) -> dict[str, Any]:
    """Ensure every summary stays strictly non-diagnostic and well-structured."""
    raw_text = str(summary.get("summary_text", "")).strip()
    flagged_phrases: list[str] = []
    sanitized_text = raw_text

    for pattern in _DISALLOWED_CLINICAL_PATTERNS:
        match = pattern.search(sanitized_text)
        if match:
            flagged_phrases.append(match.group(0))
            sanitized_text = pattern.sub("[redacted non-diagnostic boundary]", sanitized_text)

    if NON_DIAGNOSTIC_NOTICE.lower() not in sanitized_text.lower():
        sanitized_text = (
            f"{sanitized_text} ({NON_DIAGNOSTIC_NOTICE})" if sanitized_text else NON_DIAGNOSTIC_NOTICE
        )

    raw_highlights = summary.get("highlights")
    highlights = (
        [str(item).strip() for item in raw_highlights if str(item).strip()][:5]
        if isinstance(raw_highlights, list)
        else []
    )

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
        "analyzer_model": str(summary.get("analyzer_model", "unknown")),
    }


class LocalTranscriptSummaryAnalyzer:
    """Zero-API offline post-session summary generator (ideal for local testing)."""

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
            f"with {len(checkins)} cognitive check-in note(s)."
        )

        return enforce_non_diagnostic_guardrails(
            {
                "session_id": session_id,
                "summary_text": summary_text,
                "highlights": highlights,
                "indicators": {
                    "user_turn_count": len(user_turns),
                    "assistant_turn_count": len(assistant_turns),
                    "user_word_count": user_words,
                    "assistant_word_count": assistant_words,
                    "checkin_count": len(checkins),
                    "checkin_categories": categories,
                },
                "analyzer_model": "local-deterministic-v1",
            }
        )


class AnthropicPostSessionAnalyzer:
    """Optional post-session analyzer using Anthropic (e.g., Claude Haiku 5.5).

    Lazy-imports `anthropic` so core and voice dependencies stay minimal.
    """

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
            max_tokens=512,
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
                "analyzer_model": self.model,
            }
        )


class GeminiPostSessionAnalyzer:
    """Optional post-session analyzer using Google Gemini (`google-genai` SDK).

    Reuses `POST_SESSION_API_KEY` or falls back to `settings.gemini_api_key` so no
    separate provider key is required. Strictly runs after `voice.stop()`.
    """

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
            # Prefer modern Interactions API when available on the installed google-genai SDK.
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
    return {"summary_text": raw_text, "highlights": [], "indicators": {}}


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

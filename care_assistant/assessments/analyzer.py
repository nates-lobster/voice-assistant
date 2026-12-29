"""Post-session rubric-based assessment scorer (strictly outside the live voice loop).

Evaluates saved `assessment_runs.exchange_transcript` against the matching JSON
protocol's `rubric` and persists structured rows in `assessment_scores` for
longitudinal comparison over time. Strictly non-diagnostic.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Protocol

from care_assistant.analysis.post_session import (
    NON_DIAGNOSTIC_NOTICE,
    enforce_non_diagnostic_guardrails,
)
from care_assistant.assessments.registry import AssessmentProtocol
from care_assistant.core.config import Settings

_RUBRIC_SYSTEM_PROMPT = """You are a careful, strictly non-diagnostic post-session rubric scorer for structured verbal/cognitive activity transcripts.
STRICT RULES:
- Evaluate ONLY the provided `exchange_transcript` against the protocol's `phases`, `stimuli`, `cues`, and `rubric`.
- Do NOT diagnose, speculate about medical conditions, or give clinical recommendations.
- Be exact when counting recalled items, intrusions (words not in the target list), and perseverations (repeated items).
- Return valid JSON with keys:
  - "metrics": object mapping each rubric `metric_id` to its scored value (number, boolean, string, or null if not observable)
  - "rationale": object mapping each rubric `metric_id` to a short evidence note quoting the relevant user utterance(s)
  - "summary_text": 1-3 neutral, observational sentences describing completion and observable rubric results
"""


class AssessmentRubricAnalyzer(Protocol):
    """Evaluates a finished assessment exchange against its protocol rubric."""

    async def score(
        self,
        run: dict[str, Any],
        protocol: AssessmentProtocol,
    ) -> dict[str, Any]:
        """Return a structured score record ready for `MemoryStore.save_assessment_score()`."""
        ...


def _format_run_payload(run: dict[str, Any], protocol: AssessmentProtocol) -> str:
    transcript = run.get("exchange_transcript") or []
    lines = [
        f"{str(turn.get('role', '')).upper()}: {str(turn.get('text', ''))}"
        for turn in transcript
    ]
    transcript_block = "\n".join(lines) if lines else "(empty exchange)"
    return (
        f"Run ID: {run['run_id']}\n"
        f"Run Status: {run.get('status', 'completed')}\n"
        f"Adherence Notes: {run.get('adherence_notes', '') or '(none)'}\n\n"
        f"Protocol Definition & Rubric:\n{json.dumps(protocol.to_scoring_payload(), indent=2)}\n\n"
        f"Exchange Transcript:\n{transcript_block}"
    )


def _parse_score_json(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    return {"metrics": {}, "rationale": {}, "summary_text": raw_text.strip()}


def _finalize_score(
    run: dict[str, Any],
    protocol: AssessmentProtocol,
    *,
    raw_parsed: dict[str, Any],
    analyzer_model: str,
) -> dict[str, Any]:
    guarded = enforce_non_diagnostic_guardrails(
        {
            "session_id": str(run["session_id"]),
            "summary_text": str(raw_parsed.get("summary_text", "")),
            "highlights": [],
            "indicators": {},
            "analyzer_model": analyzer_model,
        },
        append_notice=True,
    )
    metrics = raw_parsed.get("metrics") if isinstance(raw_parsed.get("metrics"), dict) else {}
    rationale = raw_parsed.get("rationale") if isinstance(raw_parsed.get("rationale"), dict) else {}
    return {
        "run_id": str(run["run_id"]),
        "protocol_id": protocol.protocol_id,
        "protocol_version": protocol.version,
        "analyzer_model": analyzer_model,
        "metrics": metrics,
        "rationale": rationale,
        "summary_text": guarded["summary_text"],
    }


class LocalAssessmentRubricAnalyzer:
    """Zero-API deterministic baseline scorer (counts exact stimulus word matches in user turns)."""

    async def score(
        self,
        run: dict[str, Any],
        protocol: AssessmentProtocol,
    ) -> dict[str, Any]:
        if protocol.phase_gated and protocol.word_lists:
            from care_assistant.assessments.cvlt_scorer import score_cvlt_run

            return score_cvlt_run(run, protocol, analyzer_model="deterministic-cvlt-v1")

        transcript = run.get("exchange_transcript") or []
        user_text = " ".join(
            str(turn.get("text", "")).lower()
            for turn in transcript
            if str(turn.get("role", "")).lower() == "user"
        )
        all_stimuli = [s.strip() for phase in protocol.phases for s in phase.stimuli if s.strip()]
        unique_stimuli = list(dict.fromkeys(all_stimuli))
        matched = [
            stim for stim in unique_stimuli if re.search(rf"\b{re.escape(stim.lower())}\b", user_text)
        ]

        metrics: dict[str, Any] = {}
        rationale: dict[str, Any] = {}
        for metric in protocol.rubric:
            if metric.metric_type == "count":
                metrics[metric.metric_id] = len(matched)
                rationale[metric.metric_id] = (
                    f"Exact keyword overlap across captured user turns: {matched}."
                )
            elif metric.metric_type == "boolean":
                metrics[metric.metric_id] = bool(run.get("status") == "completed")
                rationale[metric.metric_id] = f"Run status={run.get('status')}."
            else:
                metrics[metric.metric_id] = None
                rationale[metric.metric_id] = (
                    "Requires LLM rubric analyzer (gemini/anthropic) for nuanced scoring."
                )

        summary_text = (
            f"Local baseline scored {len(matched)} of {len(unique_stimuli)} unique protocol "
            f"stimulus item(s) across {len(transcript)} exchange turn(s). ({NON_DIAGNOSTIC_NOTICE})"
        )
        return _finalize_score(
            run,
            protocol,
            raw_parsed={"metrics": metrics, "rationale": rationale, "summary_text": summary_text},
            analyzer_model="local-rubric-v1",
        )


class GeminiAssessmentRubricAnalyzer:
    """Post-session rubric scorer using Google Gemini (`google-genai` SDK)."""

    DEFAULT_MODEL = "gemini-helium"

    def __init__(self, *, api_key: str, model: str = "") -> None:
        self.api_key = api_key.strip()
        self.model = model.strip() or self.DEFAULT_MODEL
        if not self.api_key:
            raise ValueError(
                "GeminiAssessmentRubricAnalyzer requires POST_SESSION_API_KEY or GOOGLE_API_KEY / GEMINI_API_KEY."
            )

    async def score(
        self,
        run: dict[str, Any],
        protocol: AssessmentProtocol,
    ) -> dict[str, Any]:
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise RuntimeError(
                "Missing optional dependency 'google-genai'. Run `uv sync --extra voice` or `--extra analysis`."
            ) from exc

        payload = _format_run_payload(run, protocol)

        def _call_gemini() -> str:
            client = genai.Client(api_key=self.api_key)
            interactions = getattr(client, "interactions", None)
            if interactions is not None and hasattr(interactions, "create"):
                interaction = interactions.create(
                    model=self.model,
                    input=payload,
                    system_instruction=_RUBRIC_SYSTEM_PROMPT,
                    response_format={"type": "text", "mime_type": "application/json"},
                    store=False,
                )
                return str(getattr(interaction, "output_text", "") or "").strip()

            response = client.models.generate_content(
                model=self.model,
                contents=payload,
                config=types.GenerateContentConfig(
                    system_instruction=_RUBRIC_SYSTEM_PROMPT,
                    response_mime_type="application/json",
                ),
            )
            return str(getattr(response, "text", "") or "").strip()

        raw_text = await asyncio.to_thread(_call_gemini)
        return _finalize_score(
            run,
            protocol,
            raw_parsed=_parse_score_json(raw_text),
            analyzer_model=self.model,
        )


class AnthropicAssessmentRubricAnalyzer:
    """Optional post-session rubric scorer using Anthropic (lazy-imported)."""

    def __init__(self, *, api_key: str, model: str) -> None:
        self.api_key = api_key.strip()
        self.model = model.strip()
        if not self.api_key or not self.model:
            raise ValueError(
                "AnthropicAssessmentRubricAnalyzer requires POST_SESSION_API_KEY and POST_SESSION_MODEL."
            )

    async def score(
        self,
        run: dict[str, Any],
        protocol: AssessmentProtocol,
    ) -> dict[str, Any]:
        try:
            import anthropic
        except ImportError as exc:
            raise RuntimeError(
                "Missing optional dependency 'anthropic'. Run `uv sync --extra analysis`."
            ) from exc

        payload = _format_run_payload(run, protocol)
        client = anthropic.AsyncAnthropic(api_key=self.api_key)
        response = await client.messages.create(
            model=self.model,
            max_tokens=1024,
            system=_RUBRIC_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": payload}],
        )
        raw_text = "".join(
            getattr(block, "text", "") for block in getattr(response, "content", [])
        ).strip()
        return _finalize_score(
            run,
            protocol,
            raw_parsed=_parse_score_json(raw_text),
            analyzer_model=self.model,
        )


def build_assessment_analyzer(settings: Settings) -> AssessmentRubricAnalyzer:
    """Select the post-session rubric scorer matching POST_SESSION_PROVIDER."""
    provider = settings.post_session_provider.strip().lower()
    if provider in {"", "local"}:
        return LocalAssessmentRubricAnalyzer()
    if provider == "gemini":
        api_key = settings.post_session_api_key.strip() or settings.gemini_api_key.strip()
        return GeminiAssessmentRubricAnalyzer(
            api_key=api_key,
            model=settings.post_session_model,
        )
    if provider == "anthropic":
        return AnthropicAssessmentRubricAnalyzer(
            api_key=settings.post_session_api_key,
            model=settings.post_session_model,
        )
    raise ValueError(
        f"Unsupported POST_SESSION_PROVIDER: {settings.post_session_provider!r} "
        "(expected 'local', 'gemini', or 'anthropic')."
    )

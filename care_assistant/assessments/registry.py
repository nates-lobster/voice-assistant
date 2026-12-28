"""Data-driven assessment protocol registry (loads generic JSON protocols from `assessments/`).

Protocols are NOT hardcoded to any specific test (e.g. word-list free/cued recall,
delayed recall, story retell, fluency). Add new `.json` files under `ASSESSMENTS_DIR`
to support additional structured verbal activities without changing Python code.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class AssessmentLoadError(ValueError):
    """Raised when an assessment protocol file is malformed."""


@dataclass(frozen=True)
class AssessmentPhase:
    """Single ordered administration phase within a protocol."""

    phase_id: str
    label: str
    instruction_to_speaker: str
    stimuli: tuple[str, ...] = ()
    cues: dict[str, str] = field(default_factory=dict)
    delay_seconds: int = 0
    allow_hints: bool = False
    phase_type: str = "generic"
    stimuli_list: str = ""
    display_policy: str = "neutral_only"
    next_delay_seconds: int = 0
    read_list: bool = False
    recognition_items: tuple[dict[str, str], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "phase_id": self.phase_id,
            "label": self.label,
            "instruction_to_speaker": self.instruction_to_speaker,
            "stimuli": list(self.stimuli),
            "cues": dict(self.cues),
            "delay_seconds": self.delay_seconds,
            "allow_hints": self.allow_hints,
        }
        if self.phase_type != "generic":
            data["phase_type"] = self.phase_type
        if self.stimuli_list:
            data["stimuli_list"] = self.stimuli_list
        if self.display_policy != "neutral_only":
            data["display_policy"] = self.display_policy
        if self.next_delay_seconds:
            data["next_delay_seconds"] = self.next_delay_seconds
        if self.read_list:
            data["read_list"] = self.read_list
        if self.recognition_items:
            data["recognition_items"] = [dict(item) for item in self.recognition_items]
        return data


@dataclass(frozen=True)
class RubricMetric:
    """Single post-session rubric scoring dimension."""

    metric_id: str
    label: str
    metric_type: str  # count | percentage | ratio | boolean | enum | note
    description: str
    guidelines: str
    scale: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "metric_id": self.metric_id,
            "label": self.label,
            "type": self.metric_type,
            "description": self.description,
            "guidelines": self.guidelines,
            "scale": dict(self.scale),
        }


@dataclass(frozen=True)
class AssessmentProtocol:
    """Generic, non-diagnostic structured verbal/cognitive activity protocol."""

    protocol_id: str
    version: str
    title: str
    description: str
    non_diagnostic_disclaimer: str
    administration_guidelines: tuple[str, ...]
    phases: tuple[AssessmentPhase, ...]
    rubric: tuple[RubricMetric, ...]
    mode: str = "assessment"  # assessment | exercise
    phase_gated: bool = False
    word_lists: dict[str, list[dict[str, str]]] = field(default_factory=dict)

    def to_live_payload(self) -> dict[str, Any]:
        """Return delivery instructions and stimuli (intentionally omits scoring rubric!).

        For `phase_gated=True` protocols, prefer `to_phase_payload(phase_index)` so the
        live model only sees one phase at a time and cannot leak future lists or hints.
        """
        payload: dict[str, Any] = {
            "protocol_id": self.protocol_id,
            "version": self.version,
            "title": self.title,
            "description": self.description,
            "mode": self.mode,
            "phase_gated": self.phase_gated,
            "non_diagnostic_disclaimer": self.non_diagnostic_disclaimer,
            "administration_guidelines": list(self.administration_guidelines),
            "phases": [phase.to_dict() for phase in self.phases],
        }
        return payload

    def to_phase_payload(self, phase_index: int) -> dict[str, Any]:
        """Return ONLY the requested phase payload (strictly omits future phases & rubric)."""
        if phase_index < 0 or phase_index >= len(self.phases):
            raise IndexError(
                f"Phase index {phase_index} out of range for protocol '{self.protocol_id}' "
                f"({len(self.phases)} phases)."
            )
        phase = self.phases[phase_index]
        phase_dict = phase.to_dict()
        # Hydrate stimuli from named word_lists only when this phase asks to read the list.
        if phase.read_list and phase.stimuli_list and phase.stimuli_list in self.word_lists:
            phase_dict["stimuli"] = [
                str(entry["word"]) for entry in self.word_lists[phase.stimuli_list] if entry.get("word")
            ]
        # Never leak recognition_items truth labels ('role': target/distractor) to live model.
        if "recognition_items" in phase_dict:
            phase_dict["recognition_items"] = [
                {"word": item["word"]} for item in phase.recognition_items if item.get("word")
            ]
        return {
            "protocol_id": self.protocol_id,
            "version": self.version,
            "title": self.title,
            "mode": self.mode,
            "phase_gated": self.phase_gated,
            "non_diagnostic_disclaimer": self.non_diagnostic_disclaimer,
            "administration_guidelines": list(self.administration_guidelines),
            "phase_index": phase_index,
            "total_phases": len(self.phases),
            "is_last_phase": phase_index == len(self.phases) - 1,
            "phase": phase_dict,
        }

    def to_scoring_payload(self) -> dict[str, Any]:
        """Return full protocol reference including rubric & word lists for post-session analysis only."""
        payload = self.to_live_payload()
        if self.word_lists:
            payload["word_lists"] = {
                name: [dict(item) for item in items] for name, items in self.word_lists.items()
            }
        payload["rubric"] = [metric.to_dict() for metric in self.rubric]
        return payload


def load_assessment_protocol(path: Path) -> AssessmentProtocol:
    """Parse and validate a single JSON protocol file."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AssessmentLoadError(f"Failed to read protocol file {path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise AssessmentLoadError(f"Protocol file {path} must contain a JSON object.")

    protocol_id = str(raw.get("protocol_id", "")).strip()
    title = str(raw.get("title", "")).strip()
    if not protocol_id or not title:
        raise AssessmentLoadError(
            f"Protocol file {path} requires non-empty 'protocol_id' and 'title'."
        )

    raw_phases = raw.get("phases")
    if not isinstance(raw_phases, list) or not raw_phases:
        raise AssessmentLoadError(f"Protocol '{protocol_id}' must define a non-empty 'phases' list.")

    phases: list[AssessmentPhase] = []
    for idx, item in enumerate(raw_phases):
        if not isinstance(item, dict):
            raise AssessmentLoadError(f"Protocol '{protocol_id}' phase[{idx}] must be an object.")
        phase_id = str(item.get("phase_id", "")).strip()
        label = str(item.get("label", "")).strip()
        instruction = str(item.get("instruction_to_speaker", "")).strip()
        if not phase_id or not instruction:
            raise AssessmentLoadError(
                f"Protocol '{protocol_id}' phase[{idx}] requires 'phase_id' and 'instruction_to_speaker'."
            )
        stimuli_raw = item.get("stimuli") or []
        cues_raw = item.get("cues") or {}
        rec_raw = item.get("recognition_items") or []
        recognition_items = tuple(
            {
                "word": str(entry.get("word", "")).strip(),
                "role": str(entry.get("role", "distractor")).strip(),
                "category": str(entry.get("category", "")).strip(),
            }
            for entry in rec_raw
            if isinstance(entry, dict) and str(entry.get("word", "")).strip()
        )
        phases.append(
            AssessmentPhase(
                phase_id=phase_id,
                label=label or phase_id,
                instruction_to_speaker=instruction,
                stimuli=tuple(str(s) for s in stimuli_raw if str(s).strip()),
                cues={str(k): str(v) for k, v in cues_raw.items()} if isinstance(cues_raw, dict) else {},
                delay_seconds=max(0, int(item.get("delay_seconds", 0) or 0)),
                allow_hints=bool(item.get("allow_hints", False)),
                phase_type=str(item.get("phase_type", "generic")).strip() or "generic",
                stimuli_list=str(item.get("stimuli_list", "")).strip(),
                display_policy=str(item.get("display_policy", "neutral_only")).strip() or "neutral_only",
                next_delay_seconds=max(0, int(item.get("next_delay_seconds", 0) or 0)),
                read_list=bool(item.get("read_list", False)),
                recognition_items=recognition_items,
            )
        )

    raw_rubric = raw.get("rubric") or []
    if not isinstance(raw_rubric, list):
        raise AssessmentLoadError(f"Protocol '{protocol_id}' field 'rubric' must be a list.")

    rubric: list[RubricMetric] = []
    for idx, item in enumerate(raw_rubric):
        if not isinstance(item, dict):
            raise AssessmentLoadError(f"Protocol '{protocol_id}' rubric[{idx}] must be an object.")
        metric_id = str(item.get("metric_id", "")).strip()
        if not metric_id:
            raise AssessmentLoadError(f"Protocol '{protocol_id}' rubric[{idx}] requires 'metric_id'.")
        metric_type = str(item.get("type", "note")).strip().lower()
        if metric_type not in {"count", "percentage", "ratio", "boolean", "enum", "note"}:
            metric_type = "note"
        rubric.append(
            RubricMetric(
                metric_id=metric_id,
                label=str(item.get("label", metric_id)).strip(),
                metric_type=metric_type,
                description=str(item.get("description", "")).strip(),
                guidelines=str(item.get("guidelines", "")).strip(),
                scale=dict(item["scale"]) if isinstance(item.get("scale"), dict) else {},
            )
        )

    guidelines_raw = raw.get("administration_guidelines") or []
    guidelines = tuple(str(g).strip() for g in guidelines_raw if str(g).strip())

    raw_word_lists = raw.get("word_lists") or {}
    word_lists: dict[str, list[dict[str, str]]] = {}
    if isinstance(raw_word_lists, dict):
        for list_name, entries in raw_word_lists.items():
            if not isinstance(entries, list):
                continue
            cleaned_entries: list[dict[str, str]] = []
            for entry in entries:
                if isinstance(entry, dict) and str(entry.get("word", "")).strip():
                    cleaned_entries.append(
                        {
                            "word": str(entry["word"]).strip(),
                            "category": str(entry.get("category", "")).strip(),
                        }
                    )
                elif isinstance(entry, str) and entry.strip():
                    cleaned_entries.append({"word": entry.strip(), "category": ""})
            if cleaned_entries:
                word_lists[str(list_name).strip()] = cleaned_entries

    mode = str(raw.get("mode", "assessment")).strip().lower()
    if mode not in {"assessment", "exercise"}:
        mode = "assessment"

    return AssessmentProtocol(
        protocol_id=protocol_id,
        version=str(raw.get("version", "1.0")).strip() or "1.0",
        title=title,
        description=str(raw.get("description", "")).strip(),
        non_diagnostic_disclaimer=str(
            raw.get(
                "non_diagnostic_disclaimer",
                "Structured observational activity only; not a medical or clinical diagnosis.",
            )
        ).strip(),
        administration_guidelines=guidelines,
        phases=tuple(phases),
        rubric=tuple(rubric),
        mode=mode,
        phase_gated=bool(raw.get("phase_gated", False)),
        word_lists=word_lists,
    )


def load_assessment_protocols(directory: Path | str) -> dict[str, AssessmentProtocol]:
    """Load all `*.json` protocol definitions from `directory` keyed by `protocol_id`."""
    dir_path = Path(directory)
    if not dir_path.is_dir():
        return {}

    protocols: dict[str, AssessmentProtocol] = {}
    for file_path in sorted(dir_path.glob("*.json")):
        try:
            protocol = load_assessment_protocol(file_path)
        except AssessmentLoadError as exc:
            logger.warning("Skipping invalid assessment protocol %s: %s", file_path, exc)
            continue
        if protocol.protocol_id in protocols:
            logger.warning(
                "Duplicate protocol_id '%s' in %s; keeping earlier definition.",
                protocol.protocol_id,
                file_path,
            )
            continue
        protocols[protocol.protocol_id] = protocol
    return protocols

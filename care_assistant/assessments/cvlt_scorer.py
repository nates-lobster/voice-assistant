"""Deterministic, reproducible CVLT-style scorer operating on phase-sliced transcripts.

Strictly non-diagnostic: computes observational counts/ratios for longitudinal tracking
only. Can be called directly on raw phase transcripts or on LLM-cleaned word extractions
from post-session analysis.
"""

from __future__ import annotations

import re
from typing import Any

from care_assistant.analysis.post_session import NON_DIAGNOSTIC_NOTICE
from care_assistant.assessments.registry import AssessmentPhase, AssessmentProtocol

_CONVERSATIONAL_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "uh", "um", "er", "ah", "oh", "well",
    "hmm", "i", "remember", "think", "was", "were", "it", "there", "that", "this",
    "these", "those", "one", "two", "three", "four", "five", "yes", "no", "yeah",
    "nope", "okay", "ok", "ready", "done", "all", "can", "cant", "cannot", "dont",
    "know", "what", "else", "maybe", "let", "me", "see", "like", "also", "then",
    "next", "another", "word", "words", "list", "first", "second", "last", "please",
    "thank", "you", "thanks", "uhh", "umm", "more", "anything", "nothing", "else",
    "said", "before", "think", "just", "got", "had", "have", "were", "with", "for",
    "from", "about", "some", "any", "my", "your", "they", "them", "she", "he", "we",
    "are", "is", "be", "to", "of", "in", "on", "at", "by", "as", "if", "not", "only",
    "items", "used", "kitchen", "musical", "instruments", "kinds", "trees", "types",
    "weather", "categories", "category", "continue", "finished",
}


def _normalize_token(word: str) -> str:
    return re.sub(r"[^a-z]", "", word.lower())


def _extract_ordered_matches(
    user_text: str,
    vocabulary: dict[str, str],
) -> list[str]:
    """Extract target words in spoken order (including repeats for perseveration counting).

    Matches both singular and simple plural forms (e.g. 'apple' / 'apples').
    """
    tokens = re.findall(r"[a-zA-Z]+", user_text.lower())
    extracted: list[str] = []
    for raw in tokens:
        tok = _normalize_token(raw)
        if not tok:
            continue
        if tok in vocabulary:
            extracted.append(vocabulary[tok])
        elif tok.endswith("s") and tok[:-1] in vocabulary:
            extracted.append(vocabulary[tok[:-1]])
        elif tok.endswith("es") and tok[:-2] in vocabulary:
            extracted.append(vocabulary[tok[:-2]])
    return extracted


def _extract_extra_list_intrusions(
    user_text: str,
    list_a_vocab: dict[str, str],
    list_b_vocab: dict[str, str],
) -> list[str]:
    """Extract apparent off-list noun/content guesses that aren't conversational filler."""
    tokens = re.findall(r"[a-zA-Z]+", user_text.lower())
    intrusions: list[str] = []
    seen: set[str] = set()
    known = set(list_a_vocab.keys()) | set(list_b_vocab.keys())
    for raw in tokens:
        tok = _normalize_token(raw)
        if len(tok) < 3 or tok in _CONVERSATIONAL_STOPWORDS:
            continue
        stem = tok[:-1] if tok.endswith("s") else tok
        if tok in known or stem in known:
            continue
        if tok not in seen:
            seen.add(tok)
            intrusions.append(tok)
    return intrusions


def _build_vocab(entries: list[dict[str, str]]) -> dict[str, str]:
    vocab: dict[str, str] = {}
    for entry in entries:
        word = str(entry.get("word", "")).strip()
        if word:
            vocab[_normalize_token(word)] = word.lower()
    return vocab


def _category_map(entries: list[dict[str, str]]) -> dict[str, str]:
    return {
        str(entry["word"]).strip().lower(): str(entry.get("category", "")).strip().lower()
        for entry in entries
        if entry.get("word")
    }


def _count_unique_and_perseverations(ordered_words: list[str]) -> tuple[list[str], int]:
    seen: set[str] = set()
    unique: list[str] = []
    perseverations = 0
    for word in ordered_words:
        if word in seen:
            perseverations += 1
        else:
            seen.add(word)
            unique.append(word)
    return unique, perseverations


def _semantic_clustering_pairs(ordered_unique: list[str], cat_map: dict[str, str]) -> int:
    """Count adjacent recalled words belonging to the same semantic category."""
    pairs = 0
    for idx in range(len(ordered_unique) - 1):
        c1 = cat_map.get(ordered_unique[idx], "")
        c2 = cat_map.get(ordered_unique[idx + 1], "")
        if c1 and c1 == c2:
            pairs += 1
    return pairs


def _serial_clustering_pairs(ordered_unique: list[str], ordered_list: list[str]) -> int:
    """Count adjacent recalled words that appear consecutively in the presented word list."""
    pos_map = {word: idx for idx, word in enumerate(ordered_list)}
    pairs = 0
    for idx in range(len(ordered_unique) - 1):
        p1 = pos_map.get(ordered_unique[idx])
        p2 = pos_map.get(ordered_unique[idx + 1])
        if p1 is not None and p2 is not None and p2 == p1 + 1:
            pairs += 1
    return pairs


def _serial_position_counts(
    unique_words: list[str],
    ordered_list: list[str],
) -> dict[str, int]:
    n = len(ordered_list)
    if n == 0:
        return {"primacy": 0, "middle": 0, "recency": 0}
    primacy_end = min(4, n)
    recency_start = max(primacy_end, n - 4)
    primacy_set = set(ordered_list[:primacy_end])
    recency_set = set(ordered_list[recency_start:])
    middle_set = set(ordered_list[primacy_end:recency_start])
    recalled = set(unique_words)
    return {
        "primacy": len(recalled & primacy_set),
        "middle": len(recalled & middle_set),
        "recency": len(recalled & recency_set),
    }


def _phase_user_text(phase_entry: dict[str, Any]) -> str:
    turns = phase_entry.get("turns") or []
    return " ".join(
        str(turn.get("text", ""))
        for turn in turns
        if str(turn.get("role", "")).lower() == "user"
    )


def _score_recognition_phase(
    phase: AssessmentPhase,
    user_text: str,
) -> dict[str, Any]:
    """Score simple yes/no recognition responses within local clauses."""
    hits = 0
    false_positives = 0
    misses = 0
    correct_rejections = 0
    clauses = [c.strip().lower() for c in re.split(r"[,;.!?]+", user_text) if c.strip()]
    yes_re = re.compile(r"\b(?:yes|yeah|yep|heard|remember)\b")
    no_re = re.compile(r"\b(?:no|nope|not)\b")
    for item in phase.recognition_items:
        word = item["word"].lower()
        word_re = re.compile(rf"\b{re.escape(word)}\b")
        role = item.get("role", "distractor").lower()
        is_target = role == "target"
        verdict: bool | None = None
        for clause in clauses:
            w_match = word_re.search(clause)
            if not w_match:
                continue
            w_pos = w_match.start()
            candidates: list[tuple[int, bool]] = []
            for m in yes_re.finditer(clause):
                candidates.append((abs(m.start() - w_pos), True))
            for m in no_re.finditer(clause):
                candidates.append((abs(m.start() - w_pos), False))
            if candidates:
                candidates.sort(key=lambda pair: pair[0])
                verdict = candidates[0][1]
                break
        if verdict is None:
            continue
        if verdict:
            if is_target:
                hits += 1
            else:
                false_positives += 1
        else:
            if is_target:
                misses += 1
            else:
                correct_rejections += 1
    return {
        "hits": hits,
        "false_positives": false_positives,
        "misses": misses,
        "correct_rejections": correct_rejections,
        "discriminability": hits - false_positives,
    }


def score_cvlt_run(
    run: dict[str, Any],
    protocol: AssessmentProtocol,
    *,
    analyzer_model: str = "deterministic-cvlt-v1",
) -> dict[str, Any]:
    """Compute structured CVLT-style metrics from a phase-logged `assessment_run`."""
    list_a_entries = protocol.word_lists.get("list_a", [])
    list_b_entries = protocol.word_lists.get("list_b", [])
    list_a_words = [str(e["word"]).strip().lower() for e in list_a_entries if e.get("word")]
    list_b_words = [str(e["word"]).strip().lower() for e in list_b_entries if e.get("word")]
    list_a_vocab = _build_vocab(list_a_entries)
    list_b_vocab = _build_vocab(list_b_entries)
    list_a_cats = _category_map(list_a_entries)
    list_b_cats = _category_map(list_b_entries)

    phase_defs: dict[str, AssessmentPhase] = {p.phase_id: p for p in protocol.phases}
    phase_log: list[dict[str, Any]] = list(run.get("phase_log") or [])
    phase_by_id: dict[str, dict[str, Any]] = {
        str(entry.get("phase_id", "")): entry for entry in phase_log if entry.get("phase_id")
    }

    fallback_text = " ".join(
        str(t.get("text", ""))
        for t in (run.get("exchange_transcript") or [])
        if str(t.get("role", "")).lower() == "user"
    )

    metrics: dict[str, Any] = {}
    rationale: dict[str, Any] = {}
    phase_breakdown: list[dict[str, Any]] = []

    learning_counts: list[int] = []
    trial_unique_sets: list[set[str]] = []
    total_perseverations = 0
    total_semantic_pairs = 0
    total_serial_pairs = 0
    total_primacy = 0
    total_middle = 0
    total_recency = 0
    list_b_cross_intrusions = 0
    extra_list_intrusions = 0

    # Immediate Learning Trials 1..5
    trial_phase_ids = [
        p.phase_id
        for p in protocol.phases
        if p.phase_type == "list_presentation_and_recall" and p.stimuli_list == "list_a"
    ]
    for idx, pid in enumerate(trial_phase_ids, start=1):
        entry = phase_by_id.get(pid)
        text = _phase_user_text(entry) if entry is not None else (fallback_text if idx == 1 else "")
        ordered = _extract_ordered_matches(text, list_a_vocab)
        unique, persev = _count_unique_and_perseverations(ordered)
        cluster_pairs = _semantic_clustering_pairs(unique, list_a_cats)
        serial_pairs = _serial_clustering_pairs(unique, list_a_words)
        serial = _serial_position_counts(unique, list_a_words)
        ext_intr = _extract_extra_list_intrusions(text, list_a_vocab, list_b_vocab)
        extra_list_intrusions += len(ext_intr)

        metrics[f"{pid}_count"] = len(unique)
        rationale[f"{pid}_count"] = (
            f"Matched {len(unique)}/{len(list_a_words)} List A words: {unique}."
            + (f" Perseverations={persev}." if persev else "")
        )
        phase_breakdown.append(
            {
                "phase_id": pid,
                "label": phase_defs[pid].label,
                "recalled_words": unique,
                "missed_words": [w for w in list_a_words if w not in unique],
                "perseverations": persev,
                "intrusions": ext_intr,
                "target_total": len(list_a_words),
            }
        )
        learning_counts.append(len(unique))
        trial_unique_sets.append(set(unique))
        total_perseverations += persev
        total_semantic_pairs += cluster_pairs
        total_serial_pairs += serial_pairs
        total_primacy += serial["primacy"]
        total_middle += serial["middle"]
        total_recency += serial["recency"]

    if learning_counts:
        metrics["trials_1_5_total"] = sum(learning_counts)
        metrics["learning_slope"] = learning_counts[-1] - learning_counts[0]
        rationale["trials_1_5_total"] = f"Sum across {len(learning_counts)} trial(s): {learning_counts}."
        rationale["learning_slope"] = f"Last trial ({learning_counts[-1]}) - first trial ({learning_counts[0]})."
        metrics["semantic_clustering_pairs"] = total_semantic_pairs
        metrics["serial_clustering_pairs"] = total_serial_pairs
        rationale["semantic_clustering_pairs"] = (
            "Total adjacent same-category recalls across immediate List A trials."
        )
        rationale["serial_clustering_pairs"] = (
            "Total adjacent words recalled in original presentation sequence across Trials 1-5."
        )
        metrics["primacy_total"] = total_primacy
        metrics["middle_total"] = total_middle
        metrics["recency_total"] = total_recency

        # Across-trial recall consistency (Trials 1->2..4->5)
        repeated_across = 0
        eligible_prev = 0
        for t_idx in range(len(trial_unique_sets) - 1):
            prev_set = trial_unique_sets[t_idx]
            next_set = trial_unique_sets[t_idx + 1]
            if prev_set:
                eligible_prev += len(prev_set)
                repeated_across += len(prev_set & next_set)
        consistency_pct = round((repeated_across / eligible_prev) * 100.0, 1) if eligible_prev > 0 else 0.0
        metrics["recall_consistency_pct"] = consistency_pct
        rationale["recall_consistency_pct"] = (
            f"{repeated_across}/{eligible_prev} prior-trial words consistently re-recalled across Trials 1-5."
        )

    # List B Interference Trial
    for phase in protocol.phases:
        if phase.phase_type == "interference_recall":
            entry = phase_by_id.get(phase.phase_id)
            text = _phase_user_text(entry) if entry is not None else ""
            ordered_b = _extract_ordered_matches(text, list_b_vocab)
            unique_b, persev_b = _count_unique_and_perseverations(ordered_b)
            a_in_b = _extract_ordered_matches(text, list_a_vocab)
            unique_a_in_b, _ = _count_unique_and_perseverations(a_in_b)
            ext_intr = _extract_extra_list_intrusions(text, list_a_vocab, list_b_vocab)
            extra_list_intrusions += len(ext_intr)
            list_b_cross_intrusions += len(unique_a_in_b)
            total_perseverations += persev_b

            metrics[f"{phase.phase_id}_count"] = len(unique_b)
            rationale[f"{phase.phase_id}_count"] = (
                f"Matched {len(unique_b)}/{len(list_b_vocab)} List B words: {unique_b}."
                + (f" List A intrusions={unique_a_in_b}." if unique_a_in_b else "")
            )
            phase_breakdown.append(
                {
                    "phase_id": phase.phase_id,
                    "label": phase.label,
                    "recalled_words": unique_b,
                    "missed_words": [w for w in list_b_words if w not in unique_b],
                    "perseverations": persev_b,
                    "intrusions": unique_a_in_b + ext_intr,
                    "target_total": len(list_b_words),
                }
            )
            if learning_counts:
                metrics["proactive_interference"] = len(unique_b) - learning_counts[0]
                rationale["proactive_interference"] = (
                    f"List B ({len(unique_b)}) - List A Trial 1 ({learning_counts[0]})."
                )
            _ = list_b_cats

    # Short-delay & long-delay free / cued recall
    short_delay_free_count: int | None = None
    long_delay_free_count: int | None = None
    for phase in protocol.phases:
        if phase.phase_type not in {"short_delay_free", "short_delay_cued", "long_delay_free", "long_delay_cued"}:
            continue
        entry = phase_by_id.get(phase.phase_id)
        text = _phase_user_text(entry) if entry is not None else ""
        ordered = _extract_ordered_matches(text, list_a_vocab)
        unique, persev = _count_unique_and_perseverations(ordered)
        total_perseverations += persev
        metrics[f"{phase.phase_id}_count"] = len(unique)
        rationale[f"{phase.phase_id}_count"] = (
            f"Matched {len(unique)}/{len(list_a_words)} List A words: {unique}."
            + (f" Perseverations={persev}." if persev else "")
        )
        b_in_a: list[str] = []
        if list_b_vocab:
            b_in_a, _ = _count_unique_and_perseverations(_extract_ordered_matches(text, list_b_vocab))
            list_b_cross_intrusions += len(b_in_a)
        ext_intr = _extract_extra_list_intrusions(text, list_a_vocab, list_b_vocab)
        extra_list_intrusions += len(ext_intr)
        phase_breakdown.append(
            {
                "phase_id": phase.phase_id,
                "label": phase.label,
                "recalled_words": unique,
                "missed_words": [w for w in list_a_words if w not in unique],
                "perseverations": persev,
                "intrusions": b_in_a + ext_intr,
                "target_total": len(list_a_words),
            }
        )
        if phase.phase_type == "short_delay_free":
            short_delay_free_count = len(unique)
        elif phase.phase_type == "long_delay_free":
            long_delay_free_count = len(unique)

    if short_delay_free_count is not None and learning_counts:
        metrics["retroactive_interference"] = short_delay_free_count - learning_counts[-1]
        rationale["retroactive_interference"] = (
            f"Short-delay free ({short_delay_free_count}) - last learning trial ({learning_counts[-1]})."
        )

    if long_delay_free_count is not None and learning_counts and learning_counts[-1] > 0:
        retention_pct = round((long_delay_free_count / learning_counts[-1]) * 100.0, 1)
        metrics["long_delay_retention_pct"] = retention_pct
        rationale["long_delay_retention_pct"] = (
            f"Long-delay free ({long_delay_free_count}) / last learning trial ({learning_counts[-1]})."
        )

    # Recognition
    for phase in protocol.phases:
        if phase.phase_type == "recognition" and phase.recognition_items:
            entry = phase_by_id.get(phase.phase_id)
            text = _phase_user_text(entry) if entry is not None else ""
            rec = _score_recognition_phase(phase, text)
            metrics["recognition_hits"] = rec["hits"]
            metrics["recognition_false_positives"] = rec["false_positives"]
            metrics["recognition_discriminability"] = rec["discriminability"]
            rationale["recognition_hits"] = f"Recognition summary: {rec}."

    metrics["perseverations_count"] = total_perseverations
    rationale["perseverations_count"] = "Total repeated target words within the same phase."
    metrics["cross_list_intrusions_count"] = list_b_cross_intrusions
    metrics["extra_list_intrusions_count"] = extra_list_intrusions
    metrics["intrusions_total"] = list_b_cross_intrusions + extra_list_intrusions
    rationale["cross_list_intrusions_count"] = (
        "Count of List A words recalled in List B or List B words recalled in delayed List A phases."
    )
    rationale["phase_breakdown"] = phase_breakdown

    completed_phases = len(phase_by_id)
    summary_parts = [
        f"Deterministic CVLT-style scoring completed across {completed_phases}/{len(phase_defs)} phase(s)."
    ]
    if learning_counts:
        summary_parts.append(
            f"Learning trials: {learning_counts} (total={sum(learning_counts)})."
        )
    if short_delay_free_count is not None:
        summary_parts.append(f"Short-delay free: {short_delay_free_count}/{len(list_a_words)}.")
    if long_delay_free_count is not None:
        summary_parts.append(f"Long-delay free: {long_delay_free_count}/{len(list_a_words)}.")
    summary_parts.append(f"({NON_DIAGNOSTIC_NOTICE})")

    return {
        "run_id": str(run["run_id"]),
        "protocol_id": protocol.protocol_id,
        "protocol_version": protocol.version,
        "analyzer_model": analyzer_model,
        "metrics": metrics,
        "rationale": rationale,
        "summary_text": " ".join(summary_parts),
    }

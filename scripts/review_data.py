"""Caregiver/developer CLI helper to inspect summaries, memory candidates, and assessment scores.

Usage:
    uv run python scripts/review_data.py
    uv run python scripts/review_data.py --approve 3 --note "Confirmed by family" --promote
    uv run python scripts/review_data.py --contextualize 4 --note "Validate gently; dog passed away in 2019."
    uv run python scripts/review_data.py --reject 5 --note "Misheard speech"
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from care_assistant.core.config import load_settings
from care_assistant.memory.sqlite_store import SQLiteMemoryStore


def main() -> int:
    parser = argparse.ArgumentParser(description="Review local caregiver records in SQLite.")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--db", type=Path, default=None, help="Override SQLITE_DB_PATH.")
    parser.add_argument("--approve", type=int, default=None, help="Candidate ID to approve.")
    parser.add_argument("--contextualize", type=int, default=None, help="Candidate ID to add context to without promoting.")
    parser.add_argument("--reject", type=int, default=None, help="Candidate ID to reject.")
    parser.add_argument("--note", type=str, default="", help="Caregiver note for review decision.")
    parser.add_argument("--promote", action="store_true", help="Promote an approved candidate into verified patient_facts.")
    args = parser.parse_args()

    settings = load_settings(env_file=args.env_file)
    db_path = args.db or settings.sqlite_db_path
    store = SQLiteMemoryStore(db_path)
    store.initialize()

    if args.approve is not None:
        store.review_memory_candidate(
            args.approve, "approved", caregiver_note=args.note, promote_to_fact=args.promote
        )
        print(f"Candidate {args.approve} marked approved (promoted={args.promote}).")
        return 0
    if args.contextualize is not None:
        store.review_memory_candidate(
            args.contextualize, "contextualized", caregiver_note=args.note, promote_to_fact=False
        )
        print(f"Candidate {args.contextualize} marked contextualized.")
        return 0
    if args.reject is not None:
        store.review_memory_candidate(
            args.reject, "rejected", caregiver_note=args.note, promote_to_fact=False
        )
        print(f"Candidate {args.reject} marked rejected.")
        return 0

    summaries = store.list_session_summaries(limit=10)
    print(f"=== Session Summaries ({len(summaries)}) ===")
    for s in summaries:
        print(f"- [{s['created_at']}] {s['session_id']} ({s['analyzer_model']}): {s['summary_text']}")

    candidates = store.list_memory_candidates(limit=25)
    print(f"\n=== Memory Candidates ({len(candidates)}) ===")
    for c in candidates:
        note = f" | caregiver_note={c['caregiver_note']}" if c["caregiver_note"] else ""
        print(
            f"- #{c['id']} [{c['status']}/{c['confidence']}] "
            f"{c['category']}:{c['proposed_key']} = {c['proposed_value']}{note}"
        )

    scores = store.list_assessment_scores(limit=20)
    print(f"\n=== Assessment Scores ({len(scores)}) ===")
    for sc in scores:
        print(
            f"- [{sc['scored_at']}] {sc['protocol_id']} ({sc['run_id']}, {sc['analyzer_model']}): "
            f"{json.dumps(sc['metrics'])}"
        )
        if sc["summary_text"]:
            print(f"  {sc['summary_text']}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

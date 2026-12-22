"""Seed local SQLite database with strictly SYNTHETIC patient facts.

Usage:
    uv run python scripts/seed_synthetic_data.py
    uv run python scripts/seed_synthetic_data.py --db data/assistant.db

All entries below are fictional placeholder data created solely for
engineering development and science fair demonstrations.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from care_assistant.core.config import load_settings
from care_assistant.memory.sqlite_store import SQLiteMemoryStore

SYNTHETIC_PATIENT_FACTS: tuple[tuple[str, str, str], ...] = (
    ("preferred_name", "identity", "Elena (synthetic demo profile)"),
    ("pronouns", "identity", "she/her"),
    ("favorite_music", "preferences", "Classical piano and 1960s folk songs"),
    ("favorite_hobby", "preferences", "Gardening and looking at bird photos"),
    ("favorite_drink", "preferences", "Warm chamomile tea in the afternoon"),
    ("family_contact_note", "family", "Synthetic daughter 'Maya' visits on Sundays"),
    ("morning_routine", "routine", "Breakfast around 8:30 AM, then quiet music"),
    ("evening_routine", "routine", "Light tea around 6:30 PM and calm conversation"),
)


def seed_database(db_path: Path) -> int:
    """Initialize schema and idempotently seed synthetic patient facts."""
    store = SQLiteMemoryStore(db_path)
    store.initialize()
    for fact_key, category, fact_value in SYNTHETIC_PATIENT_FACTS:
        store.upsert_patient_fact(
            fact_key=fact_key,
            category=category,
            fact_value=fact_value,
            source="synthetic_seed",
        )
    return len(SYNTHETIC_PATIENT_FACTS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Seed local SQLite database with synthetic/simulated patient facts."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Optional override path for the SQLite database (defaults to SQLITE_DB_PATH).",
    )
    args = parser.parse_args(argv)

    settings = load_settings()
    db_path = args.db if args.db is not None else settings.sqlite_db_path
    count = seed_database(db_path)
    print(f"Seeded {count} synthetic patient fact(s) into {db_path}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""SQLite store for the optional Phase 5B remote sync hub (RBAC + device sync).

Uses only Python stdlib (`sqlite3`, `hashlib`, `hmac`, `secrets`).
- Caregiver passwords are salted and hashed with `scrypt`.
- Device bearer tokens are stored as SHA-256 digests and verified in constant time.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_password(password: str, *, salt_hex: str | None = None) -> tuple[str, str]:
    """Return `(hash_hex, salt_hex)` using scrypt with a random 16-byte salt."""
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
    return digest.hex(), salt.hex()


def verify_password(password: str, expected_hash_hex: str, salt_hex: str) -> bool:
    computed, _ = hash_password(password, salt_hex=salt_hex)
    return hmac.compare_digest(computed, expected_hash_hex)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


_HUB_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS caregiver_users (
    user_id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'caregiver',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS devices (
    device_id TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    token_hash TEXT NOT NULL,
    last_seen_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS caregiver_device_access (
    user_id TEXT NOT NULL REFERENCES caregiver_users(user_id) ON DELETE CASCADE,
    device_id TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
    access_role TEXT NOT NULL DEFAULT 'viewer',
    PRIMARY KEY (user_id, device_id)
);

CREATE TABLE IF NOT EXISTS synced_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
    client_event_id INTEGER,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    received_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_synced_events_device
    ON synced_events(device_id, id);

CREATE TABLE IF NOT EXISTS pending_device_updates (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pending_updates_device_seq
    ON pending_device_updates(device_id, seq);
"""


class HubStore:
    """Single-file SQLite repository for the optional sync hub server."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def initialize(self) -> None:
        with self._connect() as conn:
            conn.executescript(_HUB_SCHEMA_SQL)

    def create_caregiver(
        self,
        *,
        user_id: str,
        email: str,
        password: str,
        role: str = "caregiver",
    ) -> None:
        pw_hash, pw_salt = hash_password(password)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO caregiver_users (user_id, email, password_hash, password_salt, role, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id.strip(), email.strip().lower(), pw_hash, pw_salt, role.strip(), _utc_now_iso()),
            )

    def authenticate_caregiver(self, email: str, password: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT user_id, email, password_hash, password_salt, role
                FROM caregiver_users
                WHERE email = ?
                """,
                (email.strip().lower(),),
            ).fetchone()
        if row is None:
            return None
        if not verify_password(password, str(row["password_hash"]), str(row["password_salt"])):
            return None
        return {
            "user_id": str(row["user_id"]),
            "email": str(row["email"]),
            "role": str(row["role"]),
        }

    def register_device(
        self,
        *,
        device_id: str,
        raw_token: str,
        label: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO devices (device_id, label, token_hash, last_seen_at, created_at)
                VALUES (?, ?, ?, NULL, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    label = excluded.label,
                    token_hash = excluded.token_hash
                """,
                (device_id.strip(), label.strip(), hash_token(raw_token), _utc_now_iso()),
            )

    def authenticate_device(self, device_id: str, raw_token: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT token_hash FROM devices WHERE device_id = ?",
                (device_id.strip(),),
            ).fetchone()
        if row is None:
            return False
        return hmac.compare_digest(str(row["token_hash"]), hash_token(raw_token))

    def grant_device_access(
        self,
        *,
        user_id: str,
        device_id: str,
        access_role: str = "editor",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO caregiver_device_access (user_id, device_id, access_role)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id, device_id) DO UPDATE SET
                    access_role = excluded.access_role
                """,
                (user_id.strip(), device_id.strip(), access_role.strip()),
            )

    def get_device_access_role(self, user_id: str, device_id: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT access_role FROM caregiver_device_access
                WHERE user_id = ? AND device_id = ?
                """,
                (user_id.strip(), device_id.strip()),
            ).fetchone()
        return str(row["access_role"]) if row is not None else None

    def list_devices_for_user(self, user_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT d.device_id, d.label, d.last_seen_at, a.access_role
                FROM devices d
                JOIN caregiver_device_access a ON a.device_id = d.device_id
                WHERE a.user_id = ?
                ORDER BY d.device_id ASC
                """,
                (user_id.strip(),),
            ).fetchall()
        return [dict(row) for row in rows]

    def store_pushed_events(
        self,
        device_id: str,
        events: list[dict[str, Any]],
    ) -> list[int]:
        now = _utc_now_iso()
        acked_ids: list[int] = []
        with self._connect() as conn:
            conn.execute(
                "UPDATE devices SET last_seen_at = ? WHERE device_id = ?",
                (now, device_id.strip()),
            )
            for ev in events:
                client_id = ev.get("id")
                entity_type = str(ev.get("entity_type", "")).strip()
                entity_id = str(ev.get("entity_id", "")).strip()
                payload = ev.get("payload") or {}
                if not entity_type or not entity_id:
                    continue
                conn.execute(
                    """
                    INSERT INTO synced_events (
                        device_id, client_event_id, entity_type, entity_id,
                        payload_json, received_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        device_id.strip(),
                        int(client_id) if client_id is not None else None,
                        entity_type,
                        entity_id,
                        json.dumps(payload),
                        now,
                    ),
                )
                if client_id is not None:
                    acked_ids.append(int(client_id))
        return acked_ids

    def list_synced_events(self, device_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, device_id, client_event_id, entity_type, entity_id,
                       payload_json, received_at
                FROM synced_events
                WHERE device_id = ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (device_id.strip(), max(1, int(limit))),
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "device_id": str(row["device_id"]),
                "client_event_id": row["client_event_id"],
                "entity_type": str(row["entity_type"]),
                "entity_id": str(row["entity_id"]),
                "payload": json.loads(row["payload_json"] or "{}"),
                "received_at": str(row["received_at"]),
            }
            for row in rows
        ]

    def enqueue_device_update(
        self,
        *,
        device_id: str,
        kind: str,
        payload: dict[str, Any],
    ) -> int:
        clean_kind = kind.strip().lower()
        if clean_kind not in {"patient_facts", "candidate_notes", "schedule_rules"}:
            raise ValueError(f"Unsupported update kind: {kind!r}")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO pending_device_updates (device_id, kind, payload_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (device_id.strip(), clean_kind, json.dumps(payload), _utc_now_iso()),
            )
            return int(cur.lastrowid or 0)

    def pull_device_updates(
        self,
        device_id: str,
        *,
        cursor: str = "",
        limit: int = 100,
    ) -> dict[str, Any]:
        after_seq = int(cursor) if cursor.strip().isdigit() else 0
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE devices SET last_seen_at = ? WHERE device_id = ?",
                (now, device_id.strip()),
            )
            rows = conn.execute(
                """
                SELECT seq, kind, payload_json
                FROM pending_device_updates
                WHERE device_id = ? AND seq > ?
                ORDER BY seq ASC
                LIMIT ?
                """,
                (device_id.strip(), after_seq, max(1, int(limit))),
            ).fetchall()

        grouped: dict[str, list[dict[str, Any]]] = {
            "patient_facts": [],
            "candidate_notes": [],
            "schedule_rules": [],
        }
        next_seq = after_seq
        for row in rows:
            seq = int(row["seq"])
            if seq > next_seq:
                next_seq = seq
            kind = str(row["kind"])
            if kind in grouped:
                grouped[kind].append(json.loads(row["payload_json"] or "{}"))

        return {
            "cursor": str(next_seq) if next_seq > 0 else "",
            **grouped,
        }

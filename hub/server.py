"""Minimal stdlib HTTP sync hub API (put behind Caddy/Nginx TLS in production).

Endpoints:
- `GET  /api/health`
- `POST /api/auth/login`            (returns HMAC-signed expiring caregiver token)
- `POST /api/sync/push`             (device bearer auth -> stores outbox batch)
- `GET  /api/sync/pull`             (device bearer auth -> cursor-based caregiver updates)
- `GET  /api/devices`               (caregiver bearer auth -> RBAC-scoped list)
- `POST /api/devices/<id>/updates`  (caregiver bearer auth + editor RBAC -> queue update)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from hub.store import HubStore

logger = logging.getLogger(__name__)

_DEVICE_UPDATE_RE = re.compile(r"^/api/devices/([A-Za-z0-9_.-]+)/updates$")


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode((text + padding).encode("ascii"))


def sign_session_token(
    *,
    user_id: str,
    role: str,
    secret: bytes,
    ttl_s: int = 86400,
) -> str:
    payload = json.dumps(
        {
            "sub": user_id,
            "role": role,
            "exp": int(time.time()) + max(60, int(ttl_s)),
        },
        separators=(",", ":"),
    ).encode("utf-8")
    body = _b64encode(payload)
    sig = _b64encode(hmac.new(secret, body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}"


def verify_session_token(token: str, *, secret: bytes) -> dict[str, Any] | None:
    if "." not in token:
        return None
    body, _, sig = token.partition(".")
    expected = _b64encode(hmac.new(secret, body.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        data = json.loads(_b64decode(body).decode("utf-8"))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or int(data.get("exp", 0)) < int(time.time()):
        return None
    return data


def _extract_bearer(headers: Any) -> str:
    raw = str(headers.get("Authorization", "")).strip()
    if raw.lower().startswith("bearer "):
        return raw[7:].strip()
    return ""


def _make_hub_handler(*, store: HubStore, secret: bytes) -> type[BaseHTTPRequestHandler]:
    class _HubHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            logger.debug("hub: " + format, *args)

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any] | None:
            raw_len = self.headers.get("Content-Length", "0")
            try:
                length = int(raw_len)
            except ValueError:
                return None
            if length < 0 or length > 2_097_152:
                return None
            raw = self.rfile.read(length) if length else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None
            return data if isinstance(data, dict) else None

        def _require_caregiver(self) -> dict[str, Any] | None:
            token = _extract_bearer(self.headers)
            if not token:
                return None
            return verify_session_token(token, secret=secret)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            if path == "/api/health":
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            if path == "/api/sync/pull":
                device_id = (query.get("device_id", [""])[0] or "").strip()
                cursor = (query.get("cursor", [""])[0] or "").strip()
                token = _extract_bearer(self.headers)
                if not device_id or not token or not store.authenticate_device(device_id, token):
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Invalid device credentials."})
                    return
                updates = store.pull_device_updates(device_id, cursor=cursor)
                self._send_json(HTTPStatus.OK, updates)
                return

            if path == "/api/devices":
                claims = self._require_caregiver()
                if claims is None:
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Caregiver login required."})
                    return
                devices = store.list_devices_for_user(str(claims["sub"]))
                self._send_json(HTTPStatus.OK, {"devices": devices})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/auth/login":
                body = self._read_json()
                if body is None:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON."})
                    return
                email = str(body.get("email", "")).strip()
                password = str(body.get("password", ""))
                user = store.authenticate_caregiver(email, password)
                if user is None:
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Invalid email or password."})
                    return
                token = sign_session_token(
                    user_id=user["user_id"],
                    role=user["role"],
                    secret=secret,
                )
                self._send_json(HTTPStatus.OK, {"token": token, "user": user})
                return

            if path == "/api/sync/push":
                body = self._read_json()
                if body is None:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON."})
                    return
                device_id = str(body.get("device_id", "")).strip()
                token = _extract_bearer(self.headers)
                if not device_id or not token or not store.authenticate_device(device_id, token):
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Invalid device credentials."})
                    return
                events = body.get("events")
                if not isinstance(events, list):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'events' must be a list."})
                    return
                acked_ids = store.store_pushed_events(device_id, events)
                self._send_json(HTTPStatus.OK, {"ok": True, "acked_ids": acked_ids})
                return

            update_match = _DEVICE_UPDATE_RE.match(path)
            if update_match:
                claims = self._require_caregiver()
                if claims is None:
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Caregiver login required."})
                    return
                device_id = update_match.group(1)
                access_role = store.get_device_access_role(str(claims["sub"]), device_id)
                if access_role not in {"editor", "owner", "admin"}:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Insufficient device permissions."})
                    return
                body = self._read_json()
                if body is None:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON."})
                    return
                kind = str(body.get("kind", "")).strip()
                payload = body.get("payload")
                if not isinstance(payload, dict):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'payload' must be an object."})
                    return
                try:
                    seq = store.enqueue_device_update(
                        device_id=device_id,
                        kind=kind,
                        payload=payload,
                    )
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "seq": seq})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

    return _HubHandler


class SyncHubServer:
    """Daemon-thread wrapper around `ThreadingHTTPServer` for Phase 5B sync hub."""

    def __init__(
        self,
        *,
        store: HubStore,
        host: str = "127.0.0.1",
        port: int = 8787,
        token_secret: str | None = None,
    ) -> None:
        self.store = store
        self.host = host
        self.port = port
        raw_secret = (token_secret or os.environ.get("HUB_TOKEN_SECRET", "")).strip()
        self._secret = raw_secret.encode("utf-8") if raw_secret else secrets.token_bytes(32)
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        active_port = self._server.server_address[1] if self._server else self.port
        return f"http://{self.host}:{active_port}"

    def start(self) -> None:
        if self._server is not None:
            return
        self.store.initialize()
        handler_cls = _make_hub_handler(store=self.store, secret=self._secret)
        server = ThreadingHTTPServer((self.host, self.port), handler_cls)
        server.daemon_threads = True
        self._server = server
        self._thread = threading.Thread(target=server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        server = self._server
        thread = self._thread
        self._server = None
        self._thread = None
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None:
            thread.join(timeout=2.0)

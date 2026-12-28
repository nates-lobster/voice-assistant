"""Zero-dependency stdlib HTTP + SSE server for Phase 5 dashboard and patient tablet screen.

Serves:
- Real-time SSE events at `/api/events` and live snapshot at `/api/state`
- Read/review REST API backed directly by `SQLiteMemoryStore` (WAL mode)
- Built static React bundle from `dist/` (or clean status fallback if not built)

Runs on a daemon thread so the live voice loop never blocks and keeps working
even when zero browsers are connected.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import queue
import re
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

from care_assistant.display.web import WebBridgeState
from care_assistant.memory.sqlite_store import SQLiteMemoryStore

logger = logging.getLogger(__name__)

_REVIEW_RE = re.compile(r"^/api/memory/candidates/(\d+)/review$")
_SESSION_RE = re.compile(r"^/api/sessions/([A-Za-z0-9_-]+)$")

_FALLBACK_HTML = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Care Assistant Bridge</title>
  </head>
  <body style="font-family: system-ui, sans-serif; max-width: 42rem; margin: 3rem auto; padding: 0 1rem; color: #0f172a;">
    <h1 style="font-size: 1.25rem;">Local Web Bridge Running</h1>
    <p>Build the frontend with <code>npm run build</code> to serve the caregiver dashboard and patient tablet screen from this address.</p>
    <p>Live API endpoints: <code>/api/state</code>, <code>/api/events</code>, <code>/api/overview</code>, <code>/api/memory/candidates</code>, <code>/api/assessments/scores</code>.</p>
  </body>
</html>
"""


def _safe_resolve_static(static_dir: Path, raw_path: str) -> Path | None:
    """Resolve a request path inside `static_dir`, blocking directory traversal."""
    root = static_dir.resolve()
    rel = unquote(raw_path).lstrip("/")
    if not rel:
        rel = "index.html"
    candidate = (root / rel).resolve()
    if not candidate.is_relative_to(root):
        return None
    if candidate.is_file():
        return candidate
    if "." not in Path(rel).name:
        spa_index = root / "index.html"
        if spa_index.is_file():
            return spa_index
    return None


def _build_overview_payload(
    store: SQLiteMemoryStore | None,
    bridge_state: WebBridgeState,
) -> dict[str, Any]:
    live = bridge_state.snapshot()
    if store is None or not store.db_path.is_file():
        return {
            "app_name": bridge_state.app_name,
            "db_connected": False,
            "live": live,
            "counts": {
                "sessions": 0,
                "pending_candidates": 0,
                "verified_facts": 0,
                "assessment_scores": 0,
            },
            "latest_summary": None,
            "pending_candidates": [],
            "recent_sessions": [],
        }

    sessions = store.list_sessions(limit=10)
    summaries = store.list_session_summaries(limit=10)
    pending = store.list_memory_candidates(status="pending", limit=20)
    facts = store.list_patient_facts()
    scores = store.list_assessment_scores(limit=50)
    summary_by_id = {s["session_id"]: s for s in summaries}

    recent_sessions = []
    for sess in sessions:
        sid = sess["session_id"]
        recent_sessions.append(
            {
                **sess,
                "summary": summary_by_id.get(sid),
            }
        )

    return {
        "app_name": bridge_state.app_name,
        "db_connected": True,
        "live": live,
        "counts": {
            "sessions": len(sessions),
            "pending_candidates": len(pending),
            "verified_facts": len(facts),
            "assessment_scores": len(scores),
        },
        "latest_summary": summaries[0] if summaries else None,
        "pending_candidates": pending[:6],
        "recent_sessions": recent_sessions,
    }


def _make_handler(
    *,
    bridge_state: WebBridgeState,
    store: SQLiteMemoryStore | None,
    static_dir: Path | None,
    on_client_action: Callable[[dict[str, Any]], Any] | None = None,
) -> type[BaseHTTPRequestHandler]:
    class _BridgeHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            logger.debug("web_bridge: " + format, *args)

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> dict[str, Any] | None:
            raw_len = self.headers.get("Content-Length", "0")
            try:
                length = int(raw_len)
            except ValueError:
                return None
            if length < 0 or length > 1_048_576:
                return None
            raw = self.rfile.read(length) if length else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None
            return data if isinstance(data, dict) else None

        def do_OPTIONS(self) -> None:  # noqa: N802
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Allow", "GET, POST, OPTIONS")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            try:
                if path == "/api/health":
                    self._send_json(
                        HTTPStatus.OK,
                        {"ok": True, "app_name": bridge_state.app_name},
                    )
                    return

                if path == "/api/state":
                    self._send_json(HTTPStatus.OK, bridge_state.snapshot())
                    return

                if path == "/api/events":
                    self._handle_sse()
                    return

                if path == "/api/overview":
                    self._send_json(HTTPStatus.OK, _build_overview_payload(store, bridge_state))
                    return

                if path == "/api/sessions":
                    if store is None or not store.db_path.is_file():
                        self._send_json(HTTPStatus.OK, {"sessions": []})
                        return
                    limit = int(query.get("limit", ["30"])[0] or "30")
                    sessions = store.list_sessions(limit=limit)
                    summaries = {s["session_id"]: s for s in store.list_session_summaries(limit=limit)}
                    enriched = [{**s, "summary": summaries.get(s["session_id"])} for s in sessions]
                    self._send_json(HTTPStatus.OK, {"sessions": enriched})
                    return

                session_match = _SESSION_RE.match(path)
                if session_match:
                    session_id = session_match.group(1)
                    if store is None or not store.db_path.is_file():
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Database not initialized."})
                        return
                    session = store.get_session(session_id)
                    if session is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Session not found."})
                        return
                    turns = [
                        {
                            "session_id": t.session_id,
                            "role": t.role,
                            "text": t.text,
                            "timestamp": t.timestamp,
                        }
                        for t in store.list_transcript_turns(session_id)
                    ]
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "session": session,
                            "summary": store.get_session_summary(session_id),
                            "checkins": store.list_cognitive_checkins(session_id),
                            "turns": turns,
                            "assessment_runs": store.list_assessment_runs(session_id=session_id),
                        },
                    )
                    return

                if path == "/api/memory/candidates":
                    if store is None or not store.db_path.is_file():
                        self._send_json(HTTPStatus.OK, {"candidates": []})
                        return
                    status_filter = query.get("status", [None])[0] or None
                    limit = int(query.get("limit", ["100"])[0] or "100")
                    candidates = store.list_memory_candidates(status=status_filter, limit=limit)
                    self._send_json(HTTPStatus.OK, {"candidates": candidates})
                    return

                if path == "/api/memory/facts":
                    if store is None or not store.db_path.is_file():
                        self._send_json(HTTPStatus.OK, {"facts": []})
                        return
                    category = query.get("category", [None])[0] or None
                    self._send_json(HTTPStatus.OK, {"facts": store.list_patient_facts(category=category)})
                    return

                if path == "/api/assessments/scores":
                    if store is None or not store.db_path.is_file():
                        self._send_json(HTTPStatus.OK, {"scores": [], "runs": []})
                        return
                    protocol_id = query.get("protocol_id", [None])[0] or None
                    limit = int(query.get("limit", ["100"])[0] or "100")
                    scores = store.list_assessment_scores(protocol_id=protocol_id, limit=limit)
                    runs = store.list_assessment_runs(protocol_id=protocol_id)
                    self._send_json(HTTPStatus.OK, {"scores": scores, "runs": runs})
                    return

                if path.startswith("/api/"):
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found."})
                    return

                self._serve_static(path)
            except Exception as exc:
                logger.exception("Web bridge GET %s failed", path)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            try:
                review_match = _REVIEW_RE.match(path)
                if review_match:
                    if store is None:
                        self._send_json(
                            HTTPStatus.SERVICE_UNAVAILABLE,
                            {"error": "Memory store is disabled."},
                        )
                        return
                    body = self._read_json_body()
                    if body is None:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body."})
                        return
                    candidate_id = int(review_match.group(1))
                    decision = str(body.get("decision", "")).strip().lower()
                    caregiver_note = str(body.get("caregiver_note", "")).strip()
                    promote = bool(body.get("promote_to_fact", False))
                    try:
                        store.review_memory_candidate(
                            candidate_id,
                            decision,
                            caregiver_note=caregiver_note,
                            promote_to_fact=promote,
                        )
                    except ValueError as exc:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                        return
                    bridge_state.notify_data_updated("memory")
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "candidate_id": candidate_id,
                            "decision": decision,
                            "promoted": promote and decision == "approved",
                        },
                    )
                    return

                if path == "/api/memory/facts":
                    if store is None:
                        self._send_json(
                            HTTPStatus.SERVICE_UNAVAILABLE,
                            {"error": "Memory store is disabled."},
                        )
                        return
                    body = self._read_json_body()
                    if body is None:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body."})
                        return
                    fact_key = str(body.get("fact_key", "")).strip()
                    category = str(body.get("category", "")).strip()
                    fact_value = str(body.get("fact_value", "")).strip()
                    if not fact_key or not category or not fact_value:
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "Fields 'fact_key', 'category', and 'fact_value' are required."},
                        )
                        return
                    store.upsert_patient_fact(
                        fact_key,
                        category,
                        fact_value,
                        source="caregiver_dashboard",
                    )
                    bridge_state.notify_data_updated("facts")
                    self._send_json(HTTPStatus.OK, {"ok": True, "fact_key": fact_key})
                    return

                if path == "/api/tablet/prompt":
                    body = self._read_json_body()
                    if body is None:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body."})
                        return
                    prompt = body.get("visual_prompt")
                    if prompt is not None and not isinstance(prompt, dict):
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "'visual_prompt' must be an object or null."},
                        )
                        return
                    bridge_state.set_visual_prompt(prompt)
                    self._send_json(HTTPStatus.OK, {"ok": True, "visual_prompt": prompt})
                    return

                if path == "/api/action":
                    body = self._read_json_body()
                    if body is None:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body."})
                        return
                    if on_client_action is not None:
                        on_client_action(body)
                    self._send_json(HTTPStatus.OK, {"ok": True})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found."})
            except Exception as exc:
                logger.exception("Web bridge POST %s failed", path)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

        def _handle_sse(self) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            sub = bridge_state.subscribe()
            try:
                initial = json.dumps(bridge_state.snapshot())
                self.wfile.write(f"event: snapshot\ndata: {initial}\n\n".encode("utf-8"))
                self.wfile.flush()
                while True:
                    try:
                        chunk = sub.get(timeout=15.0)
                        self.wfile.write(chunk.encode("utf-8"))
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                return
            finally:
                bridge_state.unsubscribe(sub)

        def _serve_static(self, raw_path: str) -> None:
            if static_dir is not None and static_dir.is_dir():
                target = _safe_resolve_static(static_dir, raw_path)
                if target is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "File not found."})
                    return
                content_type, _ = mimetypes.guess_type(str(target))
                body = target.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_type or "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            body = _FALLBACK_HTML.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return _BridgeHandler


class LocalWebBridgeServer:
    """Background daemon-thread wrapper around `ThreadingHTTPServer`."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 8765,
        bridge_state: WebBridgeState,
        store: SQLiteMemoryStore | None = None,
        static_dir: Path | None = Path("dist"),
        on_client_action: Callable[[dict[str, Any]], Any] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.bridge_state = bridge_state
        self.store = store
        self.static_dir = static_dir
        self.on_client_action = on_client_action
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        active_port = self._server.server_address[1] if self._server else self.port
        display_host = "127.0.0.1" if self.host == "0.0.0.0" else self.host
        return f"http://{display_host}:{active_port}"

    def start(self) -> None:
        if self._server is not None:
            return
        handler_cls = _make_handler(
            bridge_state=self.bridge_state,
            store=self.store,
            static_dir=self.static_dir,
            on_client_action=self.on_client_action,
        )
        server = ThreadingHTTPServer((self.host, self.port), handler_cls)
        server.daemon_threads = True
        self._server = server
        self._thread = threading.Thread(target=server.serve_forever, daemon=True)
        self._thread.start()
        logger.info("Local web bridge listening on %s (bind=%s:%d)", self.url, self.host, server.server_address[1])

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

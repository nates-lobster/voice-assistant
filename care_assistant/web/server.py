"""Zero-dependency stdlib HTTP + SSE server for Phase 5 dashboard and patient tablet screen.

Serves:
- Real-time SSE events at `/api/events` and live snapshot at `/api/state`
- Read/review REST API backed directly by `SQLiteMemoryStore` (WAL mode)
- Local caregiver media gallery (`/api/gallery`) with HTTP byte-range streaming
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
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

from care_assistant.display.web import WebBridgeState
from care_assistant.memory.sqlite_store import SQLiteMemoryStore

logger = logging.getLogger(__name__)

_REVIEW_RE = re.compile(r"^/api/memory/candidates/(\d+)/review$")
_REVIEW_ITEM_RE = re.compile(r"^/api/review-items/(\d+)/action$")
_SESSION_RE = re.compile(r"^/api/sessions/([A-Za-z0-9_-]+)$")
_GALLERY_ITEM_RE = re.compile(r"^/api/gallery/([A-Za-z0-9_-]+)$")
_GALLERY_MEDIA_RE = re.compile(r"^/api/gallery/([A-Za-z0-9_-]+)/media$")

_MAX_GALLERY_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB safety cap

_ALLOWED_EXTENSIONS = {
    "image": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"},
    "video": {".mp4", ".webm", ".mov", ".m4v", ".ogv", ".ogg"},
    "music": {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".opus"},
}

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
    <p>Live API endpoints: <code>/api/state</code>, <code>/api/events</code>, <code>/api/overview</code>, <code>/api/memory/candidates</code>, <code>/api/review-items</code>, <code>/api/gallery</code>, <code>/api/assessments/scores</code>.</p>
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


def _safe_resolve_gallery_file(gallery_dir: Path, stored_name: str) -> Path | None:
    """Resolve a stored gallery filename strictly inside `gallery_dir`."""
    if not stored_name or "/" in stored_name or "\\" in stored_name or ".." in stored_name:
        return None
    root = gallery_dir.resolve()
    candidate = (root / stored_name).resolve()
    if not candidate.is_relative_to(root):
        return None
    return candidate if candidate.is_file() else None


def _infer_extension(kind: str, file_name: str, content_type: str) -> str:
    ext = Path(file_name).suffix.lower()
    allowed = _ALLOWED_EXTENSIONS.get(kind, set())
    if ext in allowed:
        return ext
    guessed = mimetypes.guess_extension(content_type.split(";")[0].strip())
    if guessed and guessed.lower() in allowed:
        return guessed.lower()
    if kind == "image":
        return ".jpg"
    if kind == "video":
        return ".mp4"
    return ".mp3"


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
                "pending_review_items": 0,
                "urgent_review_items": 0,
                "gallery_items": 0,
            },
            "latest_summary": None,
            "pending_candidates": [],
            "review_items": [],
            "recent_sessions": [],
        }

    sessions = store.list_sessions(limit=10)
    summaries = store.list_session_summaries(limit=10)
    pending = store.list_memory_candidates(status="pending", limit=20)
    facts = store.list_patient_facts()
    scores = store.list_assessment_scores(limit=50)
    review_items = store.list_review_items(status="pending", limit=30)
    gallery_items = store.list_gallery_items(limit=200)
    urgent_count = sum(1 for item in review_items if item.get("urgency") in {"urgent", "high"})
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
            "pending_review_items": len(review_items),
            "urgent_review_items": urgent_count,
            "gallery_items": len(gallery_items),
        },
        "latest_summary": summaries[0] if summaries else None,
        "pending_candidates": pending[:6],
        "review_items": review_items[:12],
        "recent_sessions": recent_sessions,
    }


def _make_handler(
    *,
    bridge_state: WebBridgeState,
    store: SQLiteMemoryStore | None,
    static_dir: Path | None,
    gallery_dir: Path | None,
    on_client_action: Callable[[dict[str, Any]], Any] | None = None,
) -> type[BaseHTTPRequestHandler]:
    def _effective_gallery_dir() -> Path | None:
        if gallery_dir is not None:
            return gallery_dir
        if store is not None:
            return store.db_path.parent / "gallery"
        return None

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

        def _serve_media_file(self, file_path: Path, content_type: str) -> None:
            total_size = file_path.stat().st_size
            range_header = self.headers.get("Range", "").strip()
            start = 0
            end = max(0, total_size - 1)
            status = HTTPStatus.OK

            if range_header.startswith("bytes=") and total_size > 0:
                spec = range_header[6:].split(",", 1)[0].strip()
                if "-" in spec:
                    start_s, end_s = spec.split("-", 1)
                    try:
                        if start_s:
                            start = int(start_s)
                        if end_s:
                            end = int(end_s)
                        if not start_s and end_s:
                            suffix = int(end_s)
                            start = max(0, total_size - suffix)
                            end = total_size - 1
                        if 0 <= start <= end < total_size:
                            status = HTTPStatus.PARTIAL_CONTENT
                        else:
                            self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                            self.send_header("Content-Range", f"bytes */{total_size}")
                            self.send_header("Content-Length", "0")
                            self.end_headers()
                            return
                    except ValueError:
                        start, end, status = 0, total_size - 1, HTTPStatus.OK

            length = (end - start + 1) if total_size > 0 else 0
            self.send_response(status)
            self.send_header("Content-Type", content_type or "application/octet-stream")
            self.send_header("Accept-Ranges", "bytes")
            if status == HTTPStatus.PARTIAL_CONTENT:
                self.send_header("Content-Range", f"bytes {start}-{end}/{total_size}")
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()

            if length == 0:
                return
            with file_path.open("rb") as fh:
                fh.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = fh.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

        def do_OPTIONS(self) -> None:  # noqa: N802
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Allow", "GET, POST, DELETE, OPTIONS")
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

                if path == "/api/review-items":
                    if store is None or not store.db_path.is_file():
                        self._send_json(HTTPStatus.OK, {"items": []})
                        return
                    status_filter = query.get("status", [None])[0] or None
                    limit = int(query.get("limit", ["100"])[0] or "100")
                    items = store.list_review_items(status=status_filter, limit=limit)
                    self._send_json(HTTPStatus.OK, {"items": items})
                    return

                if path == "/api/gallery":
                    if store is None or not store.db_path.is_file():
                        self._send_json(HTTPStatus.OK, {"items": []})
                        return
                    kind_filter = query.get("kind", [None])[0] or None
                    q_filter = query.get("q", [None])[0] or None
                    limit = int(query.get("limit", ["200"])[0] or "200")
                    items = store.list_gallery_items(kind=kind_filter, query=q_filter, limit=limit)
                    self._send_json(HTTPStatus.OK, {"items": items})
                    return

                media_match = _GALLERY_MEDIA_RE.match(path)
                if media_match:
                    if store is None or not store.db_path.is_file():
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Gallery unavailable."})
                        return
                    item = store.get_gallery_item(media_match.group(1))
                    gdir = _effective_gallery_dir()
                    if item is None or gdir is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Gallery item not found."})
                        return
                    target = _safe_resolve_gallery_file(gdir, str(item["stored_name"]))
                    if target is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Gallery file missing."})
                        return
                    self._serve_media_file(target, str(item["mime_type"]))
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
            query = parse_qs(parsed.query)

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

                review_item_match = _REVIEW_ITEM_RE.match(path)
                if review_item_match:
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
                    item_id = int(review_item_match.group(1))
                    status_val = str(body.get("status", "")).strip().lower()
                    note = str(body.get("caregiver_note", "")).strip()
                    fact_key = str(body.get("fact_key", "")).strip()
                    fact_value = str(body.get("fact_value", "")).strip()
                    category = str(body.get("category", "personal")).strip() or "personal"
                    try:
                        outcome = store.review_item_action(
                            item_id,
                            status_val,
                            caregiver_note=note,
                            fact_key=fact_key,
                            fact_value=fact_value,
                            category=category,
                        )
                    except ValueError as exc:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                        return
                    if status_val in {"verified", "contextualized"}:
                        bridge_state.notify_data_updated("memory")
                    bridge_state.notify_data_updated("review_items")
                    self._send_json(HTTPStatus.OK, {"ok": True, **outcome})
                    return

                if path == "/api/gallery/upload":
                    if store is None:
                        self._send_json(
                            HTTPStatus.SERVICE_UNAVAILABLE,
                            {"error": "Memory store is disabled."},
                        )
                        return
                    gdir = _effective_gallery_dir()
                    if gdir is None:
                        self._send_json(
                            HTTPStatus.SERVICE_UNAVAILABLE,
                            {"error": "Gallery directory unavailable."},
                        )
                        return
                    kind = (query.get("kind", [""])[0] or "").strip().lower()
                    if kind not in {"image", "video", "music"}:
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "Query parameter 'kind' must be image, video, or music."},
                        )
                        return
                    raw_len = self.headers.get("Content-Length", "0")
                    try:
                        length = int(raw_len)
                    except ValueError:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length."})
                        return
                    if length <= 0 or length > _MAX_GALLERY_UPLOAD_BYTES:
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "Upload must be between 1 byte and 100 MB."},
                        )
                        return
                    content_type = self.headers.get("Content-Type", "application/octet-stream").split(";")[0].strip()
                    file_name = (query.get("filename", ["upload"])[0] or "upload").strip()
                    title = (query.get("title", [""])[0] or Path(file_name).stem or "Untitled").strip()
                    description = (query.get("description", [""])[0] or "").strip()
                    tags = (query.get("tags", [""])[0] or "").strip()

                    item_id = f"gal-{uuid.uuid4().hex[:10]}"
                    ext = _infer_extension(kind, file_name, content_type)
                    stored_name = f"{item_id}{ext}"
                    gdir.mkdir(parents=True, exist_ok=True)
                    dest = gdir / stored_name

                    remaining = length
                    bytes_written = 0
                    with dest.open("wb") as fh:
                        while remaining > 0:
                            chunk = self.rfile.read(min(65536, remaining))
                            if not chunk:
                                break
                            fh.write(chunk)
                            remaining -= len(chunk)
                            bytes_written += len(chunk)

                    if bytes_written <= 0:
                        dest.unlink(missing_ok=True)
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Empty upload body."})
                        return

                    guessed_mime, _ = mimetypes.guess_type(stored_name)
                    final_mime = (
                        content_type
                        if content_type and content_type != "application/octet-stream"
                        else (guessed_mime or "application/octet-stream")
                    )
                    item = store.add_gallery_item(
                        item_id=item_id,
                        kind=kind,
                        title=title,
                        description=description,
                        tags=tags,
                        mime_type=final_mime,
                        file_name=Path(file_name).name,
                        stored_name=stored_name,
                        size_bytes=bytes_written,
                    )
                    bridge_state.notify_data_updated("gallery")
                    self._send_json(HTTPStatus.CREATED, {"ok": True, "item": item})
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

                if path == "/api/tablet/scene":
                    body = self._read_json_body()
                    if body is None:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body."})
                        return
                    scene = str(body.get("scene", "active")).strip() or "active"
                    payload = body.get("scene_payload")
                    if payload is None:
                        payload = {}
                    if not isinstance(payload, dict):
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "'scene_payload' must be an object."},
                        )
                        return
                    bridge_state.set_scene(scene, payload)
                    self._send_json(HTTPStatus.OK, {"ok": True, "scene": scene})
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

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                gallery_match = _GALLERY_ITEM_RE.match(path)
                if gallery_match:
                    if store is None:
                        self._send_json(
                            HTTPStatus.SERVICE_UNAVAILABLE,
                            {"error": "Memory store is disabled."},
                        )
                        return
                    deleted = store.delete_gallery_item(gallery_match.group(1))
                    if deleted is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Gallery item not found."})
                        return
                    gdir = _effective_gallery_dir()
                    if gdir is not None:
                        target = _safe_resolve_gallery_file(gdir, str(deleted["stored_name"]))
                        if target is not None:
                            target.unlink(missing_ok=True)
                    bridge_state.notify_data_updated("gallery")
                    self._send_json(HTTPStatus.OK, {"ok": True, "deleted_id": deleted["id"]})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found."})
            except Exception as exc:
                logger.exception("Web bridge DELETE %s failed", path)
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
        gallery_dir: Path | None = None,
        on_client_action: Callable[[dict[str, Any]], Any] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.bridge_state = bridge_state
        self.store = store
        self.static_dir = static_dir
        self.gallery_dir = gallery_dir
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
            gallery_dir=self.gallery_dir,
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

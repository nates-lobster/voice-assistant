"""Lightweight stdlib-only localhost/LAN web kiosk DisplayAdapter (HTTP + SSE).

Serves a calm, high-contrast patient screen compatible with both:
- A hardwired HDMI Chromium kiosk on Raspberry Pi 4B (`http://localhost:<port>`)
- An Android tablet browser over LAN (`http://<lan-ip>:<port>`)

Uses zero extra dependencies (pure Python `asyncio` + Server-Sent Events + POST actions).
The voice loop continues normally whether zero, one, or multiple browsers are connected.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from care_assistant.core.events import SessionState, TranscriptTurn, utc_now_iso

logger = logging.getLogger(__name__)

ClientActionCallback = Callable[[dict[str, Any]], Awaitable[None]]

_RESERVED_SCENES = frozenset(
    {
        "idle",
        "active",
        "choices",
        "assessment_neutral",
        "incoming_call",
        "in_call",
    }
)


def _default_kiosk_html(app_name: str) -> str:
    safe_name = app_name.replace("<", "&lt;").replace(">", "&gt;")
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{safe_name}</title>
  <style>
    :root {{
      --bg: #0f172a;
      --card: #1e293b;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --listen: #34d399;
      --think: #fbbf24;
      --speak: #60a5fa;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      background: var(--bg);
      color: var(--text);
      font-family: system-ui, -apple-system, sans-serif;
      padding: 2rem;
      text-align: center;
    }}
    .clock {{ font-size: clamp(3.5rem, 11vw, 7.5rem); font-weight: 600; letter-spacing: 0.02em; }}
    .date {{ font-size: clamp(1.3rem, 3vw, 2rem); color: var(--muted); margin-top: 0.25rem; }}
    .orb {{
      width: 180px;
      height: 180px;
      border-radius: 50%;
      margin: 2rem auto 1.25rem;
      background: radial-gradient(circle at 35% 35%, #e0f2fe, var(--accent));
      box-shadow: 0 0 60px rgba(56, 189, 248, 0.35);
      transition: transform 0.5s ease, background 0.5s ease, box-shadow 0.5s ease;
    }}
    .orb.listening {{ background: radial-gradient(circle at 35% 35%, #d1fae5, var(--listen)); animation: breathe 3s ease-in-out infinite; }}
    .orb.hearing {{ background: radial-gradient(circle at 35% 35%, #d1fae5, var(--listen)); transform: scale(1.08); }}
    .orb.processing {{ background: radial-gradient(circle at 35% 35%, #fef3c7, var(--think)); animation: breathe 1.6s ease-in-out infinite; }}
    .orb.responding {{ background: radial-gradient(circle at 35% 35%, #dbeafe, var(--speak)); animation: pulse 1.1s ease-in-out infinite; }}
    .orb.paused {{ opacity: 0.45; }}
    @keyframes breathe {{ 0%, 100% {{ transform: scale(0.96); }} 50% {{ transform: scale(1.05); }} }}
    @keyframes pulse {{ 0%, 100% {{ transform: scale(0.98); }} 50% {{ transform: scale(1.12); }} }}
    .status {{ font-size: clamp(1.4rem, 3.2vw, 2.2rem); font-weight: 500; }}
    .caption {{
      margin-top: 1.5rem;
      max-width: 720px;
      padding: 1rem 1.5rem;
      border-radius: 1rem;
      background: var(--card);
      font-size: clamp(1.2rem, 2.6vw, 1.7rem);
      line-height: 1.45;
      color: var(--text);
    }}
    .choices {{
      display: flex;
      flex-wrap: wrap;
      gap: 1rem;
      justify-content: center;
      margin-top: 2rem;
      max-width: 760px;
    }}
    .choice-btn {{
      min-width: 180px;
      padding: 1.25rem 2rem;
      font-size: 1.4rem;
      font-weight: 600;
      border: 2px solid var(--accent);
      border-radius: 1rem;
      background: var(--card);
      color: var(--text);
      cursor: pointer;
    }}
    .choice-btn:active {{ transform: scale(0.97); }}
    .tap-btn {{
      margin-top: 2.5rem;
      min-width: 280px;
      min-height: 110px;
      padding: 1.5rem 2.5rem;
      font-size: clamp(1.8rem, 4vw, 2.6rem);
      font-weight: 600;
      border: 2px solid var(--accent);
      border-radius: 1.5rem;
      background: var(--card);
      color: var(--text);
      cursor: pointer;
      box-shadow: 0 0 40px rgba(56, 189, 248, 0.18);
    }}
    .tap-btn:active {{ transform: scale(0.98); }}
    .controls {{
      display: flex;
      flex-wrap: wrap;
      gap: 1rem;
      justify-content: center;
      margin-top: 1.75rem;
    }}
    .control-btn {{
      min-width: 110px;
      padding: 0.85rem 1.5rem;
      font-size: 1.1rem;
      font-weight: 500;
      border: 1px solid var(--muted);
      border-radius: 0.9rem;
      background: var(--card);
      color: var(--text);
      cursor: pointer;
      opacity: 0.85;
    }}
    .control-btn:active {{ transform: scale(0.97); }}
    .muted-note {{ margin-top: 1rem; color: var(--muted); font-size: 1rem; }}
    .hidden {{ display: none !important; }}
  </style>
</head>
<body>
  <div id="idle-view">
    <div id="clock" class="clock">--:--</div>
    <div id="date" class="date"></div>
    <div id="weather" class="muted-note"></div>
    <button id="tap-to-talk" class="tap-btn" type="button">Tap to Talk</button>
  </div>
  <div id="active-view" class="hidden">
    <div id="orb" class="orb"></div>
    <div id="status" class="status">Listening...</div>
    <div id="caption" class="caption hidden"></div>
    <div id="choices" class="choices hidden"></div>
    <div id="controls" class="controls hidden">
      <button id="pause-btn" class="control-btn" type="button">Pause</button>
      <button id="end-btn" class="control-btn" type="button">End</button>
    </div>
  </div>
  <div id="notice" class="muted-note hidden"></div>
  <script>
    const el = (id) => document.getElementById(id);
    function tickClock() {{
      const now = new Date();
      el('clock').textContent = now.toLocaleTimeString([], {{ hour: 'numeric', minute: '2-digit' }});
      el('date').textContent = now.toLocaleDateString([], {{ weekday: 'long', month: 'long', day: 'numeric' }});
    }}
    tickClock(); setInterval(tickClock, 15000);

    let lastState = 'idle';
    el('tap-to-talk').onclick = () => sendAction({{ type: 'start_session' }});
    el('pause-btn').onclick = () => sendAction({{ type: 'pause_audio', paused: lastState !== 'paused' }});
    el('end-btn').onclick = () => sendAction({{ type: 'end_session' }});

    async function sendAction(payload) {{
      try {{
        await fetch('/api/action', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify(payload),
        }});
      }} catch (err) {{
        console.warn('Action failed', err);
      }}
    }}

    function render(s) {{
      lastState = s.state || 'idle';
      const isIdle = (s.scene === 'idle') && (s.state === 'idle' || s.state === 'ended');
      el('idle-view').classList.toggle('hidden', !isIdle);
      el('active-view').classList.toggle('hidden', isIdle);

      const orb = el('orb');
      orb.className = 'orb ' + (s.state || '');
      const statusLabels = {{
        connecting: 'Starting up...',
        listening: 'Listening...',
        hearing: 'Hearing you...',
        processing: 'Thinking...',
        responding: 'Speaking...',
        paused: 'Paused',
        ended: 'See you soon',
      }};
      if (s.scene === 'assessment_neutral') {{
        el('status').textContent = (s.scene_payload && s.scene_payload.label) || 'Listening — take your time';
      }} else if (s.scene === 'incoming_call') {{
        el('status').textContent = 'Incoming call from ' + ((s.scene_payload && s.scene_payload.caller) || 'Caregiver');
      }} else if (s.scene === 'in_call') {{
        el('status').textContent = 'In call with ' + ((s.scene_payload && s.scene_payload.caller) || 'Caregiver');
      }} else {{
        el('status').textContent = s.status_message || statusLabels[s.state] || 'Ready';
      }}

      const cap = el('caption');
      const last = (s.recent_turns && s.recent_turns.length) ? s.recent_turns[s.recent_turns.length - 1] : null;
      if (last && s.scene !== 'assessment_neutral') {{
        cap.textContent = last.text;
        cap.classList.remove('hidden');
      }} else {{
        cap.classList.add('hidden');
      }}

      const choicesEl = el('choices');
      choicesEl.innerHTML = '';
      const opts = (s.scene === 'choices' && s.scene_payload && Array.isArray(s.scene_payload.options))
        ? s.scene_payload.options : [];
      if (opts.length) {{
        choicesEl.classList.remove('hidden');
        opts.forEach((opt) => {{
          const b = document.createElement('button');
          b.className = 'choice-btn';
          b.textContent = opt.label || opt.id;
          b.onclick = () => sendAction({{ type: 'choice_selected', id: opt.id, label: opt.label }});
          choicesEl.appendChild(b);
        }});
      }} else {{
        choicesEl.classList.add('hidden');
      }}

      const controls = el('controls');
      const hideControls = isIdle
        || s.scene === 'assessment_neutral'
        || s.scene === 'incoming_call'
        || s.scene === 'in_call';
      controls.classList.toggle('hidden', hideControls);
      el('pause-btn').textContent = (s.state === 'paused') ? 'Resume' : 'Pause';

      const notice = el('notice');
      if (s.notice) {{
        notice.textContent = s.notice;
        notice.classList.remove('hidden');
      }} else {{
        notice.classList.add('hidden');
      }}

      const weather = el('weather');
      if (s.scene_payload && s.scene_payload.weather) {{
        weather.textContent = s.scene_payload.weather;
      }}
    }}

    fetch('/api/state').then((r) => r.json()).then(render).catch(() => {{}});
    const es = new EventSource('/events');
    es.onmessage = (e) => {{
      try {{ render(JSON.parse(e.data)); }} catch {{}}
    }};
  </script>
</body>
</html>
"""


class WebDisplayAdapter:
    """Async HTTP + SSE kiosk display server conforming to `DisplayAdapter`."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 8765,
        app_name: str = "care-assistant",
        static_dir: Path | None = None,
        on_client_action: ClientActionCallback | None = None,
        max_recent_turns: int = 6,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.app_name = app_name
        self.static_dir = static_dir
        self.on_client_action = on_client_action

        self._state: SessionState = SessionState.IDLE
        self._status_message: str = ""
        self._scene: str = "idle"
        self._scene_payload: dict[str, Any] = {}
        self._notice: str = ""
        self._recent_turns: deque[dict[str, Any]] = deque(maxlen=max(1, max_recent_turns))

        self._server: asyncio.Server | None = None
        self._subscribers: set[asyncio.Queue[str]] = set()
        self._bound_port: int = self.port

    @property
    def bound_port(self) -> int:
        return self._bound_port

    def snapshot(self) -> dict[str, Any]:
        return {
            "app_name": self.app_name,
            "state": self._state.value,
            "status_message": self._status_message,
            "scene": self._scene,
            "scene_payload": dict(self._scene_payload),
            "notice": self._notice,
            "recent_turns": list(self._recent_turns),
            "updated_at": utc_now_iso(),
        }

    async def start(self) -> None:
        if self._server is not None:
            return
        self._server = await asyncio.start_server(
            self._handle_client,
            host=self.host,
            port=self.port,
        )
        sockets = self._server.sockets or []
        if sockets:
            self._bound_port = int(sockets[0].getsockname()[1])
        logger.info("Web kiosk display listening on http://%s:%d", self.host, self._bound_port)

    async def stop(self) -> None:
        server = self._server
        self._server = None
        for queue in list(self._subscribers):
            queue.put_nowait("__CLOSE__")
        self._subscribers.clear()
        if server is not None:
            server.close()
            await server.wait_closed()

    async def show_status(self, state: SessionState, message: str = "") -> None:
        self._state = state
        self._status_message = message
        if state in {SessionState.IDLE, SessionState.ENDED} and self._scene == "active":
            self._scene = "idle"
            self._scene_payload = {}
        elif state not in {SessionState.IDLE, SessionState.ENDED} and self._scene == "idle":
            self._scene = "active"
        await self._broadcast()

    async def show_transcript(self, turn: TranscriptTurn) -> None:
        self._recent_turns.append(
            {
                "role": turn.role,
                "text": turn.text,
                "timestamp": turn.timestamp,
            }
        )
        await self._broadcast()

    async def show_notice(self, message: str) -> None:
        self._notice = message
        await self._broadcast()

    async def show_scene(self, scene: str, payload: dict[str, Any] | None = None) -> None:
        clean = scene.strip().lower() or "idle"
        if clean not in _RESERVED_SCENES:
            logger.debug("Unknown display scene %r; defaulting to 'active'.", scene)
            clean = "active"
        self._scene = clean
        self._scene_payload = dict(payload or {})
        await self._broadcast()

    async def _broadcast(self) -> None:
        if not self._subscribers:
            return
        data = json.dumps(self.snapshot())
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(data)
            except asyncio.QueueFull:
                pass

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            request_line = await asyncio.wait_for(reader.readline(), timeout=5.0)
            if not request_line:
                return
            parts = request_line.decode("latin-1").strip().split()
            if len(parts) < 2:
                return
            method, raw_path = parts[0].upper(), parts[1]
            path = raw_path.split("?", 1)[0]

            headers: dict[str, str] = {}
            while True:
                line = await asyncio.wait_for(reader.readline(), timeout=5.0)
                if not line or line in {b"\r\n", b"\n"}:
                    break
                decoded = line.decode("latin-1").strip()
                if ":" in decoded:
                    k, v = decoded.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            content_length = int(headers.get("content-length", "0") or 0)
            body = b""
            if content_length > 0:
                body = await asyncio.wait_for(reader.readexactly(content_length), timeout=5.0)

            if method == "GET" and path == "/":
                html = self._load_index_html().encode("utf-8")
                await self._send_response(writer, "200 OK", "text/html; charset=utf-8", html)
            elif method == "GET" and path == "/api/state":
                payload = json.dumps(self.snapshot()).encode("utf-8")
                await self._send_response(writer, "200 OK", "application/json", payload)
            elif method == "POST" and path == "/api/action":
                try:
                    action = json.loads(body.decode("utf-8") or "{}")
                    if not isinstance(action, dict):
                        raise ValueError("Action body must be a JSON object.")
                except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                    err = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                    await self._send_response(writer, "400 Bad Request", "application/json", err)
                    return
                if self.on_client_action is not None:
                    await self.on_client_action(action)
                ok = json.dumps({"ok": True}).encode("utf-8")
                await self._send_response(writer, "200 OK", "application/json", ok)
            elif method == "GET" and path == "/events":
                await self._stream_sse(writer)
            else:
                await self._send_response(
                    writer,
                    "404 Not Found",
                    "application/json",
                    b'{"error":"not_found"}',
                )
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError):
            pass
        except Exception:
            logger.exception("WebDisplayAdapter request error")
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    def _load_index_html(self) -> str:
        if self.static_dir is not None:
            index_file = self.static_dir / "index.html"
            if index_file.is_file():
                return index_file.read_text(encoding="utf-8")
        return _default_kiosk_html(self.app_name)

    @staticmethod
    async def _send_response(
        writer: asyncio.StreamWriter,
        status: str,
        content_type: str,
        body: bytes,
    ) -> None:
        head = (
            f"HTTP/1.1 {status}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Cache-Control: no-store\r\n"
            "Connection: close\r\n\r\n"
        ).encode("latin-1")
        writer.write(head + body)
        await writer.drain()

    async def _stream_sse(self, writer: asyncio.StreamWriter) -> None:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
        self._subscribers.add(queue)
        try:
            writer.write(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: text/event-stream\r\n"
                b"Cache-Control: no-cache\r\n"
                b"Connection: keep-alive\r\n\r\n"
            )
            writer.write(f"data: {json.dumps(self.snapshot())}\n\n".encode())
            await writer.drain()

            while True:
                msg = await queue.get()
                if msg == "__CLOSE__":
                    break
                writer.write(f"data: {msg}\n\n".encode())
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self._subscribers.discard(queue)

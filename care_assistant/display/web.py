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
import queue
import threading
from collections import deque
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from care_assistant.core.events import SessionState, TranscriptTurn, utc_now_iso

logger = logging.getLogger(__name__)

ClientActionCallback = Callable[[dict[str, Any]], Awaitable[None]]


def _merges_into_previous_turn(previous: dict[str, Any] | None, turn: dict[str, Any]) -> bool:
    """True when ``turn`` is another chunk of the same dialog turn.

    Streaming turns carry a ``turn_id`` minted by the transcript tracker, so a
    growing utterance always collapses into one row even after the turn was
    finalized once. Turns without ids (older clients) still merge while either
    side is flagged as streaming, so word-sized chunks never split into rows.
    """
    if not previous:
        return False
    if previous.get("role") != turn.get("role"):
        return False
    if previous.get("session_id") != turn.get("session_id"):
        return False
    prev_id = previous.get("turn_id")
    turn_id = turn.get("turn_id")
    if prev_id is not None and turn_id is not None:
        return prev_id == turn_id
    if prev_id is None and turn_id is None:
        return bool(previous.get("streaming")) or bool(turn.get("streaming"))
    # One side is missing an id (legacy producer): fall back to the streaming flag.
    return bool(previous.get("streaming")) or bool(turn.get("streaming"))


class WebBridgeState:
    """Thread-safe live snapshot and SSE fan-out hub for `LocalWebBridgeServer`."""

    def __init__(
        self,
        *,
        app_name: str = "care-assistant",
        max_turns: int = 40,
        care_tier: str = "caretaker",
    ) -> None:
        self.app_name = app_name
        self._lock = threading.Lock()
        self._state: SessionState = SessionState.IDLE
        self._message: str = ""
        self._audio_level: float = 0.0
        self._session_id: str | None = None
        self._notice: str = ""
        self._scene: str = "idle"
        self._scene_payload: dict[str, Any] = {}
        self._visual_prompt: dict[str, Any] | None = None
        clean_tier = care_tier.strip().lower()
        self._care_tier: str = clean_tier if clean_tier in {"coach", "helper", "caretaker"} else "caretaker"
        self._recent_turns: deque[dict[str, Any]] = deque(maxlen=max(1, max_turns))
        self._updated_at: str = utc_now_iso()
        self._subscribers: set[queue.Queue[str]] = set()

    def subscribe(self) -> queue.Queue[str]:
        sub: queue.Queue[str] = queue.Queue(maxsize=64)
        with self._lock:
            self._subscribers.add(sub)
        return sub

    def unsubscribe(self, sub: queue.Queue[str]) -> None:
        with self._lock:
            self._subscribers.discard(sub)

    def _emit_locked(self, event_name: str, payload: dict[str, Any]) -> None:
        chunk = f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"
        for sub in list(self._subscribers):
            try:
                sub.put_nowait(chunk)
            except queue.Full:
                pass

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "app_name": self.app_name,
                "care_tier": self._care_tier,
                "state": self._state.value,
                "message": self._message,
                "audio_level": self._audio_level,
                "session_id": self._session_id,
                "notice": self._notice,
                "scene": self._scene,
                "scene_payload": dict(self._scene_payload),
                "visual_prompt": dict(self._visual_prompt) if self._visual_prompt is not None else None,
                "recent_turns": list(self._recent_turns),
                "updated_at": self._updated_at,
            }

    def set_audio_level(self, level: float) -> None:
        clamped = 0.0 if level <= 0.01 else round(min(1.0, max(0.0, float(level))), 3)
        with self._lock:
            if self._state is not SessionState.RESPONDING:
                clamped = 0.0
            if clamped == self._audio_level:
                return
            self._audio_level = clamped
            self._updated_at = utc_now_iso()
            self._emit_locked(
                "audio_level",
                {
                    "audio_level": self._audio_level,
                    "updated_at": self._updated_at,
                },
            )

    def update_status(
        self,
        state: SessionState,
        message: str = "",
        *,
        session_id: str | None = None,
    ) -> None:
        with self._lock:
            previous_state = self._state
            self._state = state
            self._message = message
            if state is not SessionState.RESPONDING and self._audio_level != 0.0:
                self._audio_level = 0.0
                self._emit_locked(
                    "audio_level",
                    {
                        "audio_level": 0.0,
                        "updated_at": utc_now_iso(),
                    },
                )
            if session_id is not None:
                if self._session_id and session_id != self._session_id:
                    self._recent_turns.clear()
                self._session_id = session_id
            # A new conversation always starts with a clean dialog, and ending a
            # conversation clears the screen instead of leaving the old dialog up.
            if state in {SessionState.IDLE, SessionState.ENDED} or (
                state in {SessionState.CONNECTING, SessionState.LISTENING}
                and previous_state in {SessionState.IDLE, SessionState.ENDED}
            ):
                self._recent_turns.clear()
            if state in {SessionState.IDLE, SessionState.ENDED} and self._scene != "idle":
                weather = self._scene_payload.get("weather")
                self._scene = "idle"
                self._scene_payload = {"weather": weather} if weather else {}
                self._emit_locked(
                    "scene",
                    {
                        "scene": self._scene,
                        "scene_payload": dict(self._scene_payload),
                        "updated_at": utc_now_iso(),
                    },
                )
            elif state not in {SessionState.IDLE, SessionState.ENDED} and self._scene in {"idle", "assessment_neutral"}:
                if self._scene == "idle":
                    weather = self._scene_payload.get("weather")
                    self._scene = "active"
                    self._scene_payload = {"weather": weather} if weather else {}
                elif state is SessionState.CONNECTING:
                    weather = self._scene_payload.get("weather")
                    self._scene = "active"
                    self._scene_payload = {"weather": weather} if weather else {}
                    self._emit_locked(
                        "scene",
                        {
                            "scene": self._scene,
                            "scene_payload": dict(self._scene_payload),
                            "updated_at": utc_now_iso(),
                        },
                    )
            self._updated_at = utc_now_iso()
            self._emit_locked(
                "status",
                {
                    "state": self._state.value,
                    "message": self._message,
                    "session_id": self._session_id,
                    # Clients treat the server as the source of truth for the dialog.
                    "recent_turns": list(self._recent_turns),
                    "updated_at": self._updated_at,
                },
            )

    def append_turn(self, turn: TranscriptTurn) -> None:
        is_streaming = bool(turn.metadata.get("streaming"))
        turn_id = turn.metadata.get("turn_id")
        entry = {
            "session_id": turn.session_id,
            "role": turn.role,
            "text": turn.text,
            "timestamp": turn.timestamp,
            "streaming": is_streaming,
            "turn_id": turn_id if isinstance(turn_id, str) else None,
        }
        with self._lock:
            # A new conversation starts a new dialog: never mix turns across sessions.
            if self._session_id and turn.session_id != self._session_id:
                self._recent_turns.clear()
            self._session_id = turn.session_id
            if _merges_into_previous_turn(
                self._recent_turns[-1] if self._recent_turns else None, entry
            ):
                last = self._recent_turns[-1]
                last["text"] = turn.text
                last["timestamp"] = turn.timestamp
                last["streaming"] = is_streaming
                merged = dict(last)
            else:
                self._recent_turns.append(entry)
                merged = entry
            self._updated_at = utc_now_iso()
            self._emit_locked("transcript", merged)

    def set_notice(self, message: str) -> None:
        with self._lock:
            self._notice = message
            self._updated_at = utc_now_iso()
            self._emit_locked(
                "notice",
                {
                    "message": self._notice,
                    "updated_at": self._updated_at,
                },
            )

    def clear_turns(self) -> None:
        """Drop the *displayed* dialog (the model's context is untouched).

        Called when a new activity starts: a new scene, a new assessment phase, a new
        session. The conversation stays in the LLM context but is no longer displayed.
        """
        with self._lock:
            if not self._recent_turns:
                return
            self._recent_turns.clear()
            self._updated_at = utc_now_iso()
            self._emit_locked(
                "status",
                {
                    "state": self._state.value,
                    "message": self._message,
                    "session_id": self._session_id,
                    "recent_turns": [],
                    "updated_at": self._updated_at,
                },
            )

    def set_scene(self, scene: str, payload: dict[str, Any] | None = None) -> None:
        new_payload = dict(payload or {})
        with self._lock:
            previous_scene = self._scene
            previous_phase = self._scene_payload.get("phase_id")
            self._scene = scene
            self._scene_payload = new_payload
            self._updated_at = utc_now_iso()
            # A new activity (new scene, or a new assessment phase) starts with a clean
            # transcript on screen.
            new_activity = scene != previous_scene or (
                scene == "assessment_neutral"
                and new_payload.get("phase_id") != previous_phase
            )
            if new_activity and self._recent_turns:
                self._recent_turns.clear()
                self._updated_at = utc_now_iso()
                self._emit_locked(
                    "status",
                    {
                        "state": self._state.value,
                        "message": self._message,
                        "session_id": self._session_id,
                        "recent_turns": [],
                        "updated_at": self._updated_at,
                    },
                )
            self._emit_locked(
                "scene",
                {
                    "scene": self._scene,
                    "scene_payload": dict(self._scene_payload),
                    "updated_at": self._updated_at,
                },
            )

    def set_visual_prompt(self, visual_prompt: dict[str, Any] | None) -> None:
        with self._lock:
            self._visual_prompt = dict(visual_prompt) if visual_prompt is not None else None
            self._updated_at = utc_now_iso()
            self._emit_locked(
                "visual_prompt",
                {
                    "visual_prompt": dict(self._visual_prompt) if self._visual_prompt is not None else None,
                    "updated_at": self._updated_at,
                },
            )

    def set_care_tier(self, care_tier: str) -> None:
        clean_tier = care_tier.strip().lower()
        if clean_tier not in {"coach", "helper", "caretaker"}:
            return
        with self._lock:
            self._care_tier = clean_tier
            self._updated_at = utc_now_iso()
            self._emit_locked(
                "data_updated",
                {
                    "scope": "settings",
                    "care_tier": self._care_tier,
                    "updated_at": self._updated_at,
                },
            )

    def notify_data_updated(self, scope: str = "all") -> None:
        with self._lock:
            self._updated_at = utc_now_iso()
            self._emit_locked(
                "data_updated",
                {
                    "scope": scope,
                    "updated_at": self._updated_at,
                },
            )


_RESERVED_SCENES = frozenset(
    {
        "idle",
        "active",
        "choices",
        "timer",
        "media",
        "weather",
        "video",
        "images",
        "web_card",
        "search_results",
        "assessment_neutral",
        "checklist",
        "brain_game",
        "incoming_call",
        "in_call",
    }
)


def _default_kiosk_html(app_name: str) -> str:
    safe_name = app_name.replace("<", "&lt;").replace(">", "&gt;")
    template = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>__APP_NAME__</title>
  <style>
    :root {
      --bg: #0b1120;
      --glass: rgba(30, 41, 59, 0.65);
      --glass-border: rgba(255, 255, 255, 0.12);
      --glass-hover: rgba(51, 65, 85, 0.78);
      --text: #f8fafc;
      --muted: #94a3b8;
      --glow: rgba(100, 116, 139, 0.14);
    }
    * { box-sizing: border-box; }
    /* Never show scrollbars anywhere in the kiosk: the caption and every other
       scroll container scroll silently. */
    html, body { scrollbar-width: none; -ms-overflow-style: none; }
    *::-webkit-scrollbar { width: 0; height: 0; display: none; }
    body {
      margin: 0;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: space-between;
      background-color: var(--bg);
      background-image: radial-gradient(circle at 50% 48%, var(--glow), transparent 58%);
      color: var(--text);
      font-family: system-ui, -apple-system, sans-serif;
      padding: 1.25rem 1rem;
      text-align: center;
      overflow-x: hidden;
      overflow-y: hidden;
      transition: background-image 0.5s ease;
    }
    .view {
      width: 100%;
      max-width: 780px;
      margin: auto 0;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
    }
    .clock {
      font-size: clamp(2.75rem, 11vw, 6.25rem);
      font-weight: 600;
      letter-spacing: 0.015em;
      line-height: 1.02;
      font-variant-numeric: tabular-nums;
      color: rgba(248, 250, 252, 0.95);
    }
    .date {
      font-size: clamp(1rem, 3vw, 1.5rem);
      color: var(--muted);
      margin-top: 0.35rem;
    }
    .weather {
      margin-top: 0.35rem;
      color: rgba(148, 163, 184, 0.9);
      font-size: 0.95rem;
    }
    .mascot {
      display: block;
      margin: 0.75rem auto 0.25rem;
      border-radius: 9999px;
      cursor: pointer;
      touch-action: none;
      user-select: none;
      -webkit-tap-highlight-color: transparent;
      outline: none;
    }
    .mascot:focus-visible { outline: 2px solid rgba(125, 211, 252, 0.75); outline-offset: 4px; }
    .tap-hint {
      margin-top: 0.25rem;
      padding: 0.35rem 0.75rem;
      border: 0;
      background: transparent;
      color: rgba(148, 163, 184, 0.85);
      font-size: 0.82rem;
      font-weight: 500;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      cursor: pointer;
    }
    .tap-hint:hover { color: #e2e8f0; }
    .status {
      margin-top: 0.25rem;
      font-size: clamp(1.25rem, 3.4vw, 2rem);
      font-weight: 500;
      color: rgba(248, 250, 252, 0.95);
    }
    .caption {
      margin-top: 1rem;
      max-width: 640px;
      width: 100%;
      max-height: 28vh;
      overflow-y: auto;
      scrollbar-width: none;
      -ms-overflow-style: none;
      padding: 0.9rem 1.35rem;
      border-radius: 1rem;
      background: rgba(15, 23, 42, 0.6);
      border: 1px solid rgba(255, 255, 255, 0.1);
      backdrop-filter: blur(12px);
      font-size: clamp(1.02rem, 2.4vw, 1.35rem);
      line-height: 1.5;
      color: #e2e8f0;
    }
    .caption::-webkit-scrollbar { display: none; }
    .caption .turn { display: flex; flex-direction: column; gap: 0.15rem; margin-top: 0.55rem; text-align: left; }
    .caption .turn:first-child { margin-top: 0; }
    .caption .who { font-size: 0.72rem; font-weight: 600; letter-spacing: 0.04em; color: rgba(148, 163, 184, 0.75); }
    .caption .turn.user .txt { color: #dbeafe; }
    .caption .turn.assistant .txt { color: #b8f3e3; }
    .caption .turn.assistant { align-items: flex-end; text-align: right; }
    .caption .cursor { display: inline-block; width: 0.4rem; height: 0.9rem; margin-left: 0.3rem; border-radius: 9999px; background: currentColor; opacity: 0.75; vertical-align: middle; animation: blink 1s steps(2, start) infinite; }
    @keyframes blink { to { visibility: hidden; } }
    .choices {
      display: flex;
      flex-wrap: wrap;
      gap: 0.75rem;
      justify-content: center;
      margin-top: 1.35rem;
      width: 100%;
      max-width: 660px;
    }
    .glass-btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 0.5rem;
      border-radius: 1rem;
      border: 1px solid var(--glass-border);
      background: var(--glass);
      color: #f1f5f9;
      backdrop-filter: blur(12px);
      box-shadow: 0 8px 28px rgba(2, 6, 23, 0.32);
      cursor: pointer;
      transition: transform 0.14s ease, background 0.15s ease, border-color 0.15s ease;
    }
    .glass-btn:hover { background: var(--glass-hover); border-color: rgba(255, 255, 255, 0.25); }
    .glass-btn:active { transform: scale(0.96); }
    .choice-btn {
      flex: 1 1 150px;
      max-width: 260px;
      min-height: 58px;
      padding: 0.9rem 1.5rem;
      font-size: 1.15rem;
      font-weight: 500;
    }
    .choice-btn:hover { border-color: rgba(110, 231, 183, 0.45); }
    .glass-btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .glass-btn.primary { background: rgba(125, 211, 252, 0.92); color: #0f172a; font-weight: 600; border-color: transparent; }
    .phase-progress { margin-top: 0.85rem; width: 100%; max-width: 760px; }
    .phase-progress .row { display: flex; justify-content: space-between; font-size: 0.72rem; letter-spacing: 0.06em; text-transform: uppercase; color: rgba(186, 230, 253, 0.75); margin-bottom: 0.35rem; }
    .phase-progress .track { height: 0.6rem; border-radius: 999px; background: rgba(51, 65, 85, 0.7); overflow: hidden; }
    .phase-progress .fill { height: 100%; border-radius: 999px; background: linear-gradient(90deg, #38bdf8, #6ee7b7); transition: width 0.5s ease; }
    .controls {
      display: flex;
      flex-wrap: wrap;
      gap: 0.75rem;
      justify-content: center;
      margin-top: 1.5rem;
    }
    .control-btn {
      min-width: 120px;
      min-height: 48px;
      padding: 0.65rem 1.25rem;
      font-size: 0.98rem;
      font-weight: 500;
    }
    .muted-note { margin-top: 0.75rem; color: var(--muted); font-size: 0.9rem; }
    .hidden { display: none !important; }
    @media (min-width: 640px) { body { padding: 1.75rem 2rem; } }
  </style>
</head>
<body>
  <div class="view">
    <div id="idle-header">
      <div id="clock" class="clock">--:--</div>
      <div id="date" class="date"></div>
      <div id="weather" class="weather hidden"></div>
    </div>
    <canvas id="mascot" class="mascot" tabindex="0" role="button" aria-label="Tap to Talk"></canvas>
    <button id="tap-to-talk" class="tap-hint" type="button">Tap to Talk</button>
    <div id="active-body" class="hidden" style="width:100%;display:flex;flex-direction:column;align-items:center;">
      <div id="status" class="status">Listening…</div>
      <div id="caption" class="caption hidden" aria-live="polite"></div>
      <div id="phase-progress" class="phase-progress hidden">
        <div class="row"><span>Progress</span><span id="phase-progress-label"></span></div>
        <div class="track"><div id="phase-progress-fill" class="fill" style="width:8%"></div></div>
      </div>
      <div id="choices" class="choices hidden"></div>
      <div id="assessment-actions" class="choices hidden">
        <button id="assessment-next-btn" class="glass-btn choice-btn primary" type="button">Next</button>
      </div>
      <div id="controls" class="controls hidden">
        <button id="pause-btn" class="glass-btn control-btn" type="button">Pause</button>
        <button id="end-btn" class="glass-btn control-btn" type="button">End</button>
      </div>
    </div>
  </div>
  <div id="notice" class="muted-note hidden"></div>
  <script>
    const el = (id) => document.getElementById(id);

    function tickClock() {
      const now = new Date();
      el('clock').textContent = now.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
      el('date').textContent = now.toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' });
    }
    tickClock();
    setInterval(tickClock, 15000);

    // Decoupled color layer: any animation/state can render in any theme without modifying motion math.
    const COLOR_THEMES = {
      ocean: { bodyLight: [147, 197, 253], bodyMid: [59, 130, 246], bodyDeep: [30, 58, 138], glow: [96, 165, 250], feature: 'rgba(255, 255, 255, 0.98)', ambientGlow: 'rgba(96, 165, 250, 0.22)' },
      sage: { bodyLight: [110, 231, 183], bodyMid: [16, 185, 129], bodyDeep: [6, 78, 59], glow: [52, 211, 153], feature: 'rgba(248, 250, 252, 0.96)', ambientGlow: 'rgba(52, 211, 153, 0.19)' },
      amber: { bodyLight: [253, 230, 138], bodyMid: [245, 158, 11], bodyDeep: [120, 53, 15], glow: [251, 191, 36], feature: 'rgba(255, 251, 235, 0.98)', ambientGlow: 'rgba(251, 191, 36, 0.20)' },
      lavender: { bodyLight: [216, 180, 254], bodyMid: [139, 92, 246], bodyDeep: [76, 29, 149], glow: [167, 139, 250], feature: 'rgba(250, 245, 255, 0.98)', ambientGlow: 'rgba(167, 139, 250, 0.22)' },
      coral: { bodyLight: [253, 186, 166], bodyMid: [244, 114, 102], bodyDeep: [136, 40, 52], glow: [251, 146, 134], feature: 'rgba(255, 247, 245, 0.98)', ambientGlow: 'rgba(251, 146, 134, 0.22)' },
      slate: { bodyLight: [148, 163, 184], bodyMid: [71, 85, 105], bodyDeep: [30, 41, 59], glow: [100, 116, 139], feature: 'rgba(226, 232, 240, 0.88)', ambientGlow: 'rgba(100, 116, 139, 0.14)' },
    };

    const STATE_PALETTES = {
      idle: { bodyLight: [120, 138, 164], bodyMid: [58, 74, 96], bodyDeep: [30, 41, 59], glow: [100, 116, 139], feature: 'rgba(226, 232, 240, 0.8)', ambientGlow: 'rgba(100, 116, 139, 0.14)' },
      connecting: { bodyLight: [125, 211, 252], bodyMid: [14, 165, 233], bodyDeep: [12, 74, 110], glow: [56, 189, 248], feature: 'rgba(248, 250, 252, 0.98)', ambientGlow: 'rgba(56, 189, 248, 0.20)' },
      listening: COLOR_THEMES.sage,
      hearing: { bodyLight: [94, 234, 212], bodyMid: [20, 184, 166], bodyDeep: [17, 94, 89], glow: [45, 212, 191], feature: 'rgba(255, 255, 255, 0.98)', ambientGlow: 'rgba(45, 212, 191, 0.22)' },
      processing: COLOR_THEMES.amber,
      responding: COLOR_THEMES.ocean,
      paused: COLOR_THEMES.slate,
      ended: { bodyLight: [148, 197, 204], bodyMid: [51, 92, 103], bodyDeep: [23, 37, 54], glow: [100, 149, 163], feature: 'rgba(241, 245, 249, 0.94)', ambientGlow: 'rgba(100, 149, 163, 0.16)' },
    };

    function resolvePalette(state, colorTheme) {
      if (colorTheme && typeof colorTheme === 'object') return colorTheme;
      if (colorTheme && colorTheme !== 'auto' && COLOR_THEMES[colorTheme]) return COLOR_THEMES[colorTheme];
      return STATE_PALETTES[state] || STATE_PALETTES.idle;
    }

    const ANIMATION_VARIANTS = {
      idle: [
        { id: 'deep_breath', durationS: 9 },
        { id: 'dream_twitch', durationS: 7 },
        { id: 'cozy_sigh', durationS: 8 },
      ],
      connecting: [
        { id: 'wake_leap', durationS: 4.5 },
        { id: 'stretch_pop', durationS: 4.5 },
      ],
      listening: [
        { id: 'attentive_bob', durationS: 7 },
        { id: 'curious_look', durationS: 6.5 },
        { id: 'eager_lean', durationS: 6 },
      ],
      hearing: [
        { id: 'perk_up', durationS: 4.5 },
        { id: 'round_wonder', durationS: 4.5 },
        { id: 'happy_nod', durationS: 4.5 },
      ],
      processing: [
        { id: 'sky_ponder', durationS: 6 },
        { id: 'side_scan', durationS: 5.5 },
        { id: 'idea_bounce', durationS: 5 },
      ],
      responding: [
        { id: 'lively_chat', durationS: 6.5 },
        { id: 'warm_story', durationS: 7 },
        { id: 'excited_hop', durationS: 5.5 },
      ],
      paused: [
        { id: 'resting_settle', durationS: 8 },
        { id: 'sleepy_droop', durationS: 7 },
      ],
      ended: [
        { id: 'warm_crescent', durationS: 6 },
        { id: 'cozy_bow', durationS: 6 },
      ],
    };

    function createBasePose() {
      return {
        scaleX: 1.0, scaleY: 1.0, flatBottom: 0.36, leanX: 0,
        eyeWL: 0.175, eyeHL: 0.34, eyeWR: 0.175, eyeHR: 0.34,
        eyeCurveL: 0, eyeCurveR: 0, eyeOpenL: 1, eyeOpenR: 1,
        eyeTiltL: 0, eyeTiltR: 0, eyeSpread: 0.36, faceY: -0.07,
        mouthW: 0.17, mouthH: 0.06, mouthCurve: 0.45, mouthFill: 0,
        mouthX: 0, mouthY: 0.29, mouthTilt: 0,
        wobbleAmp: 0.008, wobbleFreq: 2.2,
        sleepZAlpha: 0, thinkDotsAlpha: 0, sparkAlpha: 0,
      };
    }

    const lerp = (a, b, t) => a + (b - a) * t;
    const lerpRgb = (a, b, t) => [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];
    const rgbStr = (c, a = 1) => `rgba(${Math.round(c[0])}, ${Math.round(c[1])}, ${Math.round(c[2])}, ${a})`;

    function sampleStatePose(state, variantIndex, t, reducedMotion, audioLevel) {
      const variants = ANIMATION_VARIANTS[state] || ANIMATION_VARIANTS.idle;
      const v = variants[Math.abs(variantIndex) % variants.length];
      const p = createBasePose();
      p.wobbleAmp = 0; p.wobbleFreq = 0;
      const s = (freq, phase = 0) => (reducedMotion ? 0 : Math.sin(t * freq + phase));
      const c = (freq, phase = 0) => (reducedMotion ? 1 : Math.cos(t * freq + phase));

      if (state === 'idle') {
        const br = s(1.18);
        p.scaleX = 1.25 - br * 0.055; p.scaleY = 0.67 + br * 0.075; p.flatBottom = 0.96;
        p.eyeWL = 0.27; p.eyeWR = 0.27; p.eyeHL = 0.04; p.eyeHR = 0.04;
        p.eyeCurveL = 0.95; p.eyeCurveR = 0.95; p.eyeOpenL = 0; p.eyeOpenR = 0;
        p.faceY = -0.02; p.mouthW = 0.065 + (br + 1) * 0.018; p.mouthH = 0.042 + (br + 1) * 0.02;
        p.mouthFill = 1; p.mouthCurve = 0; p.mouthY = 0.22;
        p.sleepZAlpha = reducedMotion ? 0 : 1;
        if (v.id === 'dream_twitch') {
          const twitch = Math.max(0, s(3.8, 0.7)) * Math.max(0, s(0.65));
          p.leanX = twitch * 0.07; p.eyeCurveL = 0.95 - twitch * 0.45; p.mouthCurve = twitch * 0.45;
        } else if (v.id === 'cozy_sigh') {
          const sigh = s(0.85);
          p.scaleX = 1.28 - sigh * 0.08; p.scaleY = 0.64 + sigh * 0.1; p.mouthH = 0.055 + Math.max(0, sigh) * 0.045;
        }
        return p;
      }
      if (state === 'connecting') {
        const bounce = s(4.2);
        p.scaleX = 0.96 + bounce * 0.045; p.scaleY = 1.05 - bounce * 0.045; p.flatBottom = 0.2;
        p.eyeWL = 0.24; p.eyeWR = 0.24; p.eyeHL = 0.36; p.eyeHR = 0.36;
        p.mouthW = 0.15; p.mouthH = 0.1; p.mouthFill = 0.55; p.mouthCurve = 0.65;
        p.sparkAlpha = reducedMotion ? 0 : 0.75;
        if (v.id === 'stretch_pop') { p.scaleX = 0.92; p.scaleY = 1.12; p.eyeWL = 0.28; p.eyeWR = 0.28; p.eyeHL = 0.3; p.eyeHR = 0.3; }
        return p;
      }
      if (state === 'listening') {
        const br = s(2.1);
        p.scaleX = 1.02 - br * 0.03; p.scaleY = 0.98 + br * 0.038; p.flatBottom = 0.32;
        p.eyeWL = 0.19; p.eyeWR = 0.19; p.eyeHL = 0.35; p.eyeHR = 0.35;
        p.mouthW = 0.18; p.mouthCurve = 0.55; p.mouthFill = 0;
        if (v.id === 'curious_look') {
          const tilt = s(1.4) * 0.09;
          p.leanX = tilt; p.eyeTiltL = tilt * 0.8; p.eyeTiltR = tilt * 0.8;
          p.eyeWL = 0.23; p.eyeWR = 0.2; p.eyeHL = 0.32; p.eyeHR = 0.37;
        } else if (v.id === 'eager_lean') {
          p.scaleX = 1.05; p.scaleY = 0.97 + br * 0.04;
          p.eyeWL = 0.24; p.eyeWR = 0.24; p.eyeHL = 0.32; p.eyeHR = 0.32; p.mouthCurve = 0.78;
        }
        return p;
      }
      if (state === 'hearing') {
        const perk = s(5.0);
        p.scaleX = 1.03 - perk * 0.035; p.scaleY = 0.98 + perk * 0.045; p.flatBottom = 0.22;
        p.eyeWL = 0.28; p.eyeWR = 0.28; p.eyeHL = 0.34; p.eyeHR = 0.34;
        p.eyeTiltL = -0.06; p.eyeTiltR = 0.06;
        p.mouthW = 0.22; p.mouthCurve = 0.92; p.mouthFill = 0;
        p.sparkAlpha = reducedMotion ? 0 : 0.6;
        if (v.id === 'round_wonder') {
          p.eyeWL = 0.32; p.eyeWR = 0.32; p.eyeHL = 0.32; p.eyeHR = 0.32;
          p.mouthW = 0.11; p.mouthH = 0.11; p.mouthFill = 0.9; p.mouthCurve = 0.2;
        } else if (v.id === 'happy_nod') {
          p.leanX = s(2.8) * 0.065; p.eyeCurveL = -0.22; p.eyeCurveR = -0.22;
        }
        return p;
      }
      if (state === 'processing') {
        const breathe = s(2.1);
        p.scaleX = 1.02 + breathe * 0.025; p.scaleY = 0.98 - breathe * 0.022; p.flatBottom = 0.24;
        p.leanX = Math.sin(t * 1.65) * 0.08;
        p.eyeWL = 0.22; p.eyeWR = 0.25; p.eyeHL = 0.25; p.eyeHR = 0.35;
        p.eyeTiltL = 0.16; p.eyeTiltR = -0.08;
        p.mouthW = 0.125; p.mouthH = 0.032; p.mouthFill = 0; p.mouthCurve = -0.14;
        p.mouthX = s(1.1) * 0.045; p.mouthTilt = -0.08;
        p.thinkDotsAlpha = reducedMotion ? 0 : 1;
        if (v.id === 'side_scan') {
          p.leanX = s(2.0) * 0.095; p.eyeWL = 0.24; p.eyeWR = 0.24; p.eyeHL = 0.26; p.eyeHR = 0.26;
        } else if (v.id === 'idea_bounce') {
          const pop = Math.max(0, c(3.2));
          p.eyeWL = 0.26 + pop * 0.045; p.eyeWR = 0.26 + pop * 0.045;
          p.eyeHL = 0.28 + pop * 0.04; p.eyeHR = 0.28 + pop * 0.04; p.sparkAlpha = pop * 0.85;
        }
        return p;
      }
      if (state === 'responding') {
        let talk = 0;
        if (typeof audioLevel === 'number') {
          const clamped = Math.max(0, Math.min(1, audioLevel));
          talk = reducedMotion ? (clamped > 0.02 ? 0.5 : 0) : (clamped <= 0.025 ? 0 : Math.min(1, clamped * 1.15));
        } else {
          const syllA = Math.max(0, Math.sin(t * 10.8)), syllB = Math.max(0, Math.sin(t * 6.4 + 1.1));
          const env = Math.max(0, Math.min(1, 0.52 + 0.58 * Math.sin(t * 2.3)));
          talk = reducedMotion ? 0.55 : Math.min(1, (syllA * 0.72 + syllB * 0.52) * env);
        }
        const vowelRound = reducedMotion ? 0 : Math.sin(t * 6.2);
        p.scaleX = 0.97 - talk * 0.045; p.scaleY = 1.03 + talk * 0.065; p.flatBottom = 0.16; p.leanX = s(2.2) * 0.065;
        p.faceY = -0.08 - talk * 0.025;
        p.eyeWL = 0.21 + (1 - talk) * 0.03; p.eyeWR = 0.21 + (1 - talk) * 0.03;
        p.eyeHL = 0.34 - talk * 0.035; p.eyeHR = 0.34 - talk * 0.035;
        if (talk <= 0.025) {
          p.mouthW = 0.17; p.mouthH = 0.032; p.mouthFill = 0; p.mouthCurve = 0.48; p.mouthY = 0.28;
        } else {
          p.mouthW = 0.16 + talk * 0.19 - Math.max(0, vowelRound) * 0.05 * talk;
          p.mouthH = 0.04 + talk * 0.26; p.mouthFill = Math.max(0.26, Math.min(1, talk * 1.45));
          p.mouthCurve = 0.4; p.mouthY = 0.285 + talk * 0.025;
        }
        p.thinkDotsAlpha = 0;
        if (v.id === 'warm_story') { p.eyeCurveL = -0.22; p.eyeCurveR = -0.22; p.leanX = s(1.7) * 0.075; }
        else if (v.id === 'excited_hop') {
          p.eyeWL = 0.27; p.eyeWR = 0.27; p.eyeHL = 0.31; p.eyeHR = 0.31;
          p.sparkAlpha = reducedMotion ? 0 : 0.4 + talk * 0.45;
        }
        return p;
      }
      if (state === 'paused') {
        const br = s(1.3);
        p.scaleX = 1.12 - br * 0.025; p.scaleY = 0.82 + br * 0.03; p.flatBottom = 0.72;
        p.eyeWL = 0.2; p.eyeWR = 0.2; p.eyeHL = 0.13; p.eyeHR = 0.13;
        p.eyeCurveL = 0.22; p.eyeCurveR = 0.22;
        p.mouthW = 0.14; p.mouthH = 0.042; p.mouthFill = 0.8; p.mouthCurve = 0;
        p.wobbleAmp = 0.004; p.wobbleFreq = 1.2;
        if (v.id === 'sleepy_droop') {
          p.eyeCurveL = 0.55; p.eyeCurveR = 0.55; p.eyeOpenL = 0.45; p.eyeOpenR = 0.45; p.flatBottom = 0.82;
        }
        return p;
      }
      const sway = s(1.8);
      p.scaleX = 1.06 - sway * 0.025; p.scaleY = 0.93 + sway * 0.03; p.flatBottom = 0.46; p.leanX = sway * 0.06;
      p.eyeWL = 0.26; p.eyeWR = 0.26; p.eyeHL = 0.05; p.eyeHR = 0.05;
      p.eyeCurveL = -0.95; p.eyeCurveR = -0.95; p.eyeOpenL = 0; p.eyeOpenR = 0;
      p.mouthW = 0.2; p.mouthCurve = 0.85; p.mouthFill = 0; p.sparkAlpha = reducedMotion ? 0 : 0.45;
      if (v.id === 'cozy_bow') { p.scaleX = 1.12; p.scaleY = 0.87; p.faceY = 0.02; }
      return p;
    }

    function easePoseToward(cur, tgt, dt, reducedMotion) {
      const slow = reducedMotion ? 1 : Math.min(1, dt * 5.4);
      const med = reducedMotion ? 1 : Math.min(1, dt * 8.0);
      const fast = reducedMotion ? 1 : Math.min(1, dt * 14.0);
      const mouthFast = reducedMotion ? 1 : Math.min(1, dt * 26.0);
      cur.scaleX = lerp(cur.scaleX, tgt.scaleX, slow); cur.scaleY = lerp(cur.scaleY, tgt.scaleY, slow);
      cur.flatBottom = lerp(cur.flatBottom, tgt.flatBottom, slow); cur.leanX = lerp(cur.leanX, tgt.leanX, med);
      cur.eyeWL = lerp(cur.eyeWL, tgt.eyeWL, med); cur.eyeHL = lerp(cur.eyeHL, tgt.eyeHL, med);
      cur.eyeWR = lerp(cur.eyeWR, tgt.eyeWR, med); cur.eyeHR = lerp(cur.eyeHR, tgt.eyeHR, med);
      cur.eyeCurveL = lerp(cur.eyeCurveL, tgt.eyeCurveL, med); cur.eyeCurveR = lerp(cur.eyeCurveR, tgt.eyeCurveR, med);
      cur.eyeOpenL = lerp(cur.eyeOpenL, tgt.eyeOpenL, fast); cur.eyeOpenR = lerp(cur.eyeOpenR, tgt.eyeOpenR, fast);
      cur.eyeTiltL = lerp(cur.eyeTiltL, tgt.eyeTiltL, med); cur.eyeTiltR = lerp(cur.eyeTiltR, tgt.eyeTiltR, med);
      cur.eyeSpread = lerp(cur.eyeSpread, tgt.eyeSpread, med); cur.faceY = lerp(cur.faceY, tgt.faceY, med);
      cur.mouthW = lerp(cur.mouthW, tgt.mouthW, mouthFast); cur.mouthH = lerp(cur.mouthH, tgt.mouthH, mouthFast);
      cur.mouthCurve = lerp(cur.mouthCurve, tgt.mouthCurve, med); cur.mouthFill = lerp(cur.mouthFill, tgt.mouthFill, mouthFast);
      cur.mouthX = lerp(cur.mouthX, tgt.mouthX, med); cur.mouthY = lerp(cur.mouthY, tgt.mouthY, mouthFast); cur.mouthTilt = lerp(cur.mouthTilt, tgt.mouthTilt, med);
      cur.wobbleAmp = 0; cur.wobbleFreq = 0;
      cur.sleepZAlpha = lerp(cur.sleepZAlpha, tgt.sleepZAlpha, slow);
      cur.thinkDotsAlpha = tgt.thinkDotsAlpha === 0 ? 0 : lerp(cur.thinkDotsAlpha, tgt.thinkDotsAlpha, fast);
      cur.sparkAlpha = lerp(cur.sparkAlpha, tgt.sparkAlpha, slow);
    }

    function drawMorphEye(ctx, x, y, w, h, curve, open, tilt) {
      ctx.save(); ctx.translate(x, y); if (tilt) ctx.rotate(tilt);
      const co = Math.max(0, Math.min(1, open)), halfW = Math.max(2, w / 2), halfH = Math.max(2, h / 2);
      const arcW = Math.max(0, Math.min(1, 1 - co)), fillW = Math.max(0, Math.min(1, co * 1.15));
      if (fillW > 0.04) {
        const effH = Math.max(w * 0.16, h * co), rx = halfW, ry = Math.max(1.5, effH / 2), r = Math.min(rx, ry);
        ctx.globalAlpha *= Math.min(1, fillW);
        ctx.beginPath();
        ctx.moveTo(-rx + r, -ry); ctx.lineTo(rx - r, -ry);
        ctx.quadraticCurveTo(rx, -ry, rx, -ry + r); ctx.lineTo(rx, ry - r);
        ctx.quadraticCurveTo(rx, ry, rx - r, ry); ctx.lineTo(-rx + r, ry);
        ctx.quadraticCurveTo(-rx, ry, -rx, ry - r); ctx.lineTo(-rx, -ry + r);
        ctx.quadraticCurveTo(-rx, -ry, -rx + r, -ry);
        ctx.closePath(); ctx.fill();
      }
      if (arcW > 0.04) {
        const strokeW = Math.max(3, Math.min(halfW * 0.62, halfH * 0.65 + 4)), bow = curve * halfW * 0.72;
        ctx.globalAlpha = 1; ctx.lineWidth = strokeW; ctx.lineCap = 'round';
        ctx.beginPath(); ctx.moveTo(-halfW, -bow * 0.25); ctx.quadraticCurveTo(0, bow * 0.95, halfW, -bow * 0.25); ctx.stroke();
      }
      ctx.restore();
    }

    function drawMorphMouth(ctx, x, y, w, h, curve, fillAmt, tilt) {
      ctx.save(); ctx.translate(x, y); if (tilt) ctx.rotate(tilt);
      const halfW = Math.max(2, w / 2), f = Math.max(0, Math.min(1, fillAmt));
      if (f > 0.08) {
        const effH = Math.max(2, h * f), rx = halfW, ry = effH / 2, r = Math.min(rx, ry);
        ctx.save(); ctx.globalAlpha *= f;
        ctx.beginPath();
        ctx.moveTo(-rx + r, -ry); ctx.lineTo(rx - r, -ry);
        ctx.quadraticCurveTo(rx, -ry, rx, -ry + r); ctx.lineTo(rx, ry - r);
        ctx.quadraticCurveTo(rx, ry, rx - r, ry); ctx.lineTo(-rx + r, ry);
        ctx.quadraticCurveTo(-rx, ry, -rx, ry - r); ctx.lineTo(-rx, -ry + r);
        ctx.quadraticCurveTo(-rx, -ry, -rx + r, -ry);
        ctx.closePath(); ctx.fill(); ctx.restore();
      }
      if (1 - f > 0.08) {
        ctx.save(); ctx.globalAlpha *= (1 - f); ctx.lineWidth = Math.max(2.6, w * 0.19); ctx.lineCap = 'round';
        const bow = curve * halfW * 0.65;
        ctx.beginPath(); ctx.moveTo(-halfW, -bow * 0.2); ctx.quadraticCurveTo(0, bow, halfW, -bow * 0.2); ctx.stroke(); ctx.restore();
      }
      ctx.restore();
    }

    function computeSize(isIdle) {
      const vw = window.innerWidth, vh = window.innerHeight;
      if (vw < 640) return Math.round(Math.max(228, Math.min(vw * 0.78, vh * (isIdle ? 0.44 : 0.48), isIdle ? 320 : 344)));
      return Math.round(Math.max(264, Math.min(vw * 0.38, vh * 0.44, isIdle ? 320 : 344)));
    }

    function createJellyMascot(canvas, initialState, onTap) {
      const ctx = canvas.getContext('2d');
      const reducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      let state = initialState || 'idle';
      let scene = state === 'idle' ? 'idle' : 'active';
      let colorTheme = 'auto';
      let prevState = state;
      let size = computeSize(state === 'idle' && scene === 'idle');

      const applySize = () => {
        size = computeSize(scene === 'idle' && (state === 'idle' || state === 'ended'));
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.round(size * dpr);
        canvas.height = Math.round(size * dpr);
        canvas.style.width = size + 'px';
        canvas.style.height = size + 'px';
      };
      applySize();
      window.addEventListener('resize', applySize);

      const N = 36;
      const impulses = [];
      const ptr = { x: 0, y: 0, active: false };
      let rawAudioLevel = 0;
      let smoothedAudioLevel = 0;

      const initPal = resolvePalette(state, colorTheme);
      let curLight = initPal.bodyLight.slice(), curMid = initPal.bodyMid.slice(), curDeep = initPal.bodyDeep.slice(), curGlow = initPal.glow.slice();
      const pose = createBasePose();
      Object.assign(pose, sampleStatePose(state, 0, 0, reducedMotion, 0));

      let gazeX = 0, gazeY = 0, targetGazeX = 0, targetGazeY = 0, nextGazeAt = 0.8;
      let blinkAmount = 0, blinkTimer = 0, nextBlinkAt = 2.0, doubleBlinkPending = false;
      let autoVariant = 0, nextVariantAt = 6.0, lastObservedState = state;
      let liftY = 0, liftVy = 0, impactSquash = 0, impactVel = 0, swayX = 0, swayVx = 0, nextHopAt = 0.85;
      let lastTime = performance.now(), elapsed = 0;

      const zParticles = [{ phase: 0.0, drift: 0 }, { phase: 0.34, drift: 1.4 }, { phase: 0.67, drift: 2.8 }];
      const sparkParticles = [{ angle: -2.2, phase: 0.0 }, { angle: -1.57, phase: 0.33 }, { angle: -0.95, phase: 0.66 }];

      canvas.addEventListener('pointermove', (e) => {
        const rect = canvas.getBoundingClientRect();
        ptr.x = ((e.clientX - rect.left) / rect.width - 0.5) * 2;
        ptr.y = ((e.clientY - rect.top) / rect.height - 0.5) * 2;
        ptr.active = true;
      });
      canvas.addEventListener('pointerleave', () => { ptr.active = false; });
      const triggerTap = (dx) => {
        impulses.push({
          hop: state === 'idle' ? 0.62 : 0.42,
          squash: 0.18,
          sideKick: Math.max(-0.25, Math.min(0.25, -dx / Math.max(40, size))) * 0.35,
        });
        if (onTap) onTap();
      };
      canvas.addEventListener('pointerdown', (e) => {
        const rect = canvas.getBoundingClientRect();
        triggerTap(e.clientX - (rect.left + rect.width / 2));
      });
      canvas.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); triggerTap(0); }
      });

      function frame(now) {
        const dt = Math.min(0.045, Math.max(0.001, (now - lastTime) / 1000));
        lastTime = now;
        if (!reducedMotion) elapsed += dt;

        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        const baseR = size * 0.31, cx0 = size / 2, floorY = size * 0.84, gravity = size * 5.6;
        const isNeutral = scene === 'assessment_neutral';

        if (state !== lastObservedState) {
          autoVariant = 0;
          const list = ANIMATION_VARIANTS[state] || ANIMATION_VARIANTS.idle;
          nextVariantAt = elapsed + list[0].durationS;
          nextHopAt = elapsed + 1.25;
          lastObservedState = state;
        } else if (elapsed >= nextVariantAt) {
          const list = ANIMATION_VARIANTS[state] || ANIMATION_VARIANTS.idle;
          autoVariant = (autoVariant + 1) % list.length;
          nextVariantAt = elapsed + list[autoVariant].durationS;
        }

        const targetPal = resolvePalette(state, colorTheme);
        const cSpeed = reducedMotion ? 1 : Math.min(1, dt * 5.0);
        curLight = lerpRgb(curLight, targetPal.bodyLight, cSpeed);
        curMid = lerpRgb(curMid, targetPal.bodyMid, cSpeed);
        curDeep = lerpRgb(curDeep, targetPal.bodyDeep, cSpeed);
        curGlow = lerpRgb(curGlow, targetPal.glow, cSpeed);

        if (state !== 'responding') {
          smoothedAudioLevel = 0;
        } else {
          const rate = rawAudioLevel > smoothedAudioLevel ? 28.0 : 15.0;
          smoothedAudioLevel = reducedMotion ? rawAudioLevel : lerp(smoothedAudioLevel, rawAudioLevel, Math.min(1, dt * rate));
          if (smoothedAudioLevel < 0.012) smoothedAudioLevel = 0;
        }

        const targetPose = sampleStatePose(state, autoVariant, elapsed, reducedMotion, state === 'responding' ? smoothedAudioLevel : 0);
        easePoseToward(pose, targetPose, dt, reducedMotion);
        if (state !== 'processing') pose.thinkDotsAlpha = 0;

        while (impulses.length) {
          const imp = impulses.shift();
          if (!reducedMotion && imp.hop > 0) { liftVy = Math.max(liftVy, size * 0.84 * imp.hop); impactSquash -= 0.07 * imp.hop; }
          if (!reducedMotion && imp.squash) impactVel += imp.squash * 6.0;
          if (!reducedMotion && imp.sideKick) swayVx += size * imp.sideKick * 0.9;
        }

        if (!reducedMotion && !isNeutral && elapsed >= nextHopAt) {
          if (state === 'responding' && liftY <= 1 && Math.abs(liftVy) < size * 0.05) { liftVy = size * (0.28 + Math.random() * 0.1); nextHopAt = elapsed + 0.95 + Math.random() * 0.4; }
          else if (state === 'processing' && liftY <= 1 && Math.abs(liftVy) < size * 0.05) { liftVy = size * (0.18 + Math.random() * 0.06); nextHopAt = elapsed + 2.0 + Math.random() * 0.8; }
          else if (state === 'connecting' && liftY <= 1 && Math.abs(liftVy) < size * 0.05) { liftVy = size * 0.36; nextHopAt = elapsed + 1.35; }
          else if (state === 'hearing' && liftY <= 1 && Math.abs(liftVy) < size * 0.05) { liftVy = size * 0.28; nextHopAt = elapsed + 1.8; }
          else if (state === 'listening' && liftY <= 1 && Math.abs(liftVy) < size * 0.05) { liftVy = size * 0.12; nextHopAt = elapsed + 3.4 + Math.random() * 1.4; }
          else nextHopAt = elapsed + 0.6;
        }

        if (!reducedMotion) {
          liftVy -= gravity * dt; liftY += liftVy * dt;
          if (liftY < 0) {
            const impactSpeed = Math.abs(liftVy); liftY = 0;
            if (impactSpeed > size * 0.34) {
              const s = Math.min(0.65, impactSpeed / (size * 1.9));
              impactVel += s * 3.8;
              liftVy = impactSpeed * 0.16;
            } else liftVy = 0;
          }
          impactVel += (-115 * impactSquash - 16.0 * impactVel) * dt;
          impactSquash = Math.max(-0.14, Math.min(0.16, impactSquash + impactVel * dt));

          const swayTarget = gazeX * size * 0.022;
          swayVx += (-65 * (swayX - swayTarget) - 12.5 * swayVx) * dt;
          swayX += swayVx * dt;
        } else { liftY = 0; liftVy = 0; impactSquash = 0; swayX = 0; }

        if (state === 'idle') { targetGazeX = 0; targetGazeY = 0.24; }
        else if (state === 'paused') { targetGazeX = Math.sin(elapsed * 0.45) * 0.16; targetGazeY = 0.22; }
        else if (isNeutral) { targetGazeX = Math.sin(elapsed * 0.5) * 0.16; targetGazeY = 0; }
        else if (ptr.active) { targetGazeX = Math.max(-1, Math.min(1, ptr.x)); targetGazeY = Math.max(-0.9, Math.min(0.9, ptr.y)); }
        else if (state === 'processing') {
          if (elapsed >= nextGazeAt) {
            targetGazeX = (Math.random() > 0.5 ? 1 : -1) * (0.55 + Math.random() * 0.42);
            targetGazeY = -0.58 + Math.random() * 0.35; nextGazeAt = elapsed + 0.62 + Math.random() * 0.72;
          }
        } else if (elapsed >= nextGazeAt) {
          targetGazeX = (Math.random() * 2 - 1) * 0.92; targetGazeY = (Math.random() * 2 - 1) * 0.52;
          nextGazeAt = elapsed + 0.95 + Math.random() * 1.45;
        }

        const gEase = reducedMotion ? 1 : Math.min(1, dt * 8.2);
        gazeX = lerp(gazeX, targetGazeX, gEase); gazeY = lerp(gazeY, targetGazeY, gEase);

        if (!reducedMotion && state !== 'idle' && state !== 'ended') {
          if (blinkTimer > 0) {
            blinkTimer = Math.max(0, blinkTimer - dt); blinkAmount = Math.sin((blinkTimer / 0.15) * Math.PI);
            if (blinkTimer === 0 && doubleBlinkPending) { doubleBlinkPending = false; blinkTimer = 0.14; }
          } else {
            blinkAmount = 0;
            if (elapsed >= nextBlinkAt) { blinkTimer = 0.15; doubleBlinkPending = Math.random() < 0.24; nextBlinkAt = elapsed + 1.85 + Math.random() * 2.4; }
          }
        } else blinkAmount = 0;

        const airStretch = reducedMotion ? 0 : Math.max(-0.16, Math.min(0.16, Math.abs(liftVy) / (size * 4.8)));
        const effSx = pose.scaleX + impactSquash * 0.88 - airStretch * 0.45;
        const effSy = Math.max(0.54, pose.scaleY - impactSquash * 0.74 + airStretch * 0.65);
        const groundedFlat = pose.flatBottom * Math.max(0, 1 - liftY / (baseR * 0.85));
        const cx = cx0 + swayX;
        const cy = floorY - liftY - baseR * effSy * (1 - groundedFlat * 0.14);

        ctx.save(); ctx.scale(dpr, dpr); ctx.clearRect(0, 0, size, size);

        const halo = ctx.createRadialGradient(cx, cy, baseR * 0.35, cx, cy, baseR * 1.56);
        halo.addColorStop(0, rgbStr(curGlow, state === 'idle' ? 0.14 : 0.3));
        halo.addColorStop(0.58, rgbStr(curGlow, state === 'idle' ? 0.04 : 0.11));
        halo.addColorStop(1, rgbStr(curGlow, 0));
        ctx.fillStyle = halo; ctx.beginPath(); ctx.arc(cx, cy, baseR * 1.56, 0, Math.PI * 2); ctx.fill();

        const sc = Math.max(0.38, 1 - liftY / (size * 0.85)), sa = Math.max(0.14, 0.5 - liftY / (size * 0.75));
        const sGrad = ctx.createRadialGradient(cx, floorY + 2, 2, cx, floorY + 2, baseR * effSx * 0.94 * sc);
        sGrad.addColorStop(0, `rgba(2, 6, 23, ${sa.toFixed(3)})`); sGrad.addColorStop(1, 'rgba(2, 6, 23, 0)');
        ctx.fillStyle = sGrad; ctx.beginPath(); ctx.ellipse(cx, floorY + 2, baseR * effSx * 0.94 * sc, baseR * 0.13 * sc, 0, 0, Math.PI * 2); ctx.fill();

        const pts = [];
        for (let i = 0; i < N; i++) {
          const theta = (i / N) * Math.PI * 2, sinT = Math.sin(theta), cosT = Math.cos(theta);
          const lowerSag = sinT > 0 ? sinT * groundedFlat : 0;
          const upperLean = sinT < 0 ? -sinT * (pose.leanX + gazeX * 0.035) * baseR * 0.65 : 0;
          const x = cx + cosT * baseR * effSx * (1 + lowerSag * 0.14) + upperLean;
          let y = cy + sinT * baseR * effSy;
          if (sinT > 0 && groundedFlat > 0.01) {
            const cf = floorY - liftY;
            y = lerp(y, Math.min(y, cf), Math.pow(sinT, 1.55) * groundedFlat * 0.86);
            if (y > cf) y = cf;
          }
          pts.push({ x, y });
        }
        const blobPath = () => {
          ctx.beginPath(); const last = pts[N - 1], first = pts[0];
          ctx.moveTo((last.x + first.x) / 2, (last.y + first.y) / 2);
          for (let i = 0; i < N; i++) { const c = pts[i], n = pts[(i + 1) % N]; ctx.quadraticCurveTo(c.x, c.y, (c.x + n.x) / 2, (c.y + n.y) / 2); }
          ctx.closePath();
        };

        blobPath();
        const bGrad = ctx.createRadialGradient(cx - baseR * 0.28 * effSx, cy - baseR * 0.34 * effSy, baseR * 0.06, cx + baseR * 0.08, cy + baseR * 0.18, baseR * Math.max(effSx, effSy) * 1.2);
        bGrad.addColorStop(0, rgbStr(curLight, 0.96)); bGrad.addColorStop(0.54, rgbStr(curMid, 0.93)); bGrad.addColorStop(1, rgbStr(curDeep, 0.97));
        ctx.fillStyle = bGrad; ctx.fill();

        ctx.save(); blobPath(); ctx.clip();
        ctx.beginPath(); ctx.ellipse(cx - baseR * 0.34 * effSx, cy - baseR * 0.42 * effSy, baseR * 0.28 * effSx, baseR * 0.12 * effSy, -0.52, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(255, 255, 255, 0.26)'; ctx.fill();
        ctx.beginPath(); ctx.arc(cx - baseR * 0.09 * effSx, cy - baseR * 0.54 * effSy, baseR * 0.045, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(255, 255, 255, 0.24)'; ctx.fill();

        const caustic = ctx.createRadialGradient(cx, floorY - liftY - baseR * 0.06, baseR * 0.08, cx, floorY - liftY - baseR * 0.18, baseR * 0.85 * effSx);
        caustic.addColorStop(0, rgbStr(curLight, 0.32)); caustic.addColorStop(1, rgbStr(curLight, 0));
        ctx.fillStyle = caustic; ctx.fillRect(cx - baseR * 1.4, cy - baseR * 0.2, baseR * 2.8, baseR * 1.6);

        // Pseudo-3D wide look-around with far-eye foreshortening.
        const faceCx = cx + gazeX * baseR * 0.38 + pose.leanX * baseR * 0.3;
        const faceCy = cy + pose.faceY * baseR * effSy + gazeY * baseR * 0.23;
        const spacing = baseR * pose.eyeSpread * Math.min(1.14, effSx) * (1 - Math.abs(gazeX) * 0.12);
        const perspL = 1 - Math.max(0, -gazeX) * 0.22;
        const perspR = 1 - Math.max(0, gazeX) * 0.22;
        const blinkFactor = 1 - blinkAmount * 0.92;
        ctx.fillStyle = targetPal.feature; ctx.strokeStyle = targetPal.feature; ctx.lineCap = 'round'; ctx.lineJoin = 'round';

        drawMorphEye(ctx, faceCx - spacing, faceCy, baseR * pose.eyeWL * perspL, baseR * pose.eyeHL, pose.eyeCurveL, pose.eyeOpenL * blinkFactor, pose.eyeTiltL + gazeX * 0.08);
        drawMorphEye(ctx, faceCx + spacing, faceCy, baseR * pose.eyeWR * perspR, baseR * pose.eyeHR, pose.eyeCurveR, pose.eyeOpenR * blinkFactor, pose.eyeTiltR + gazeX * 0.08);
        drawMorphMouth(ctx, faceCx + pose.mouthX * baseR, faceCy + pose.mouthY * baseR * effSy, baseR * pose.mouthW, baseR * pose.mouthH, pose.mouthCurve, pose.mouthFill, pose.mouthTilt);
        ctx.restore();

        blobPath(); ctx.strokeStyle = 'rgba(255, 255, 255, 0.18)'; ctx.lineWidth = 1.5; ctx.stroke();

        if (pose.sleepZAlpha > 0.03 && !reducedMotion) {
          ctx.save(); ctx.font = `600 ${Math.round(baseR * 0.23)}px system-ui, -apple-system, sans-serif`;
          ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
          zParticles.forEach((p) => {
            const prog = ((elapsed * 0.27 + p.phase) % 1 + 1) % 1, alpha = Math.sin(prog * Math.PI) * 0.58 * pose.sleepZAlpha;
            const zx = cx + baseR * 0.72 + Math.sin(prog * Math.PI * 2 + p.drift) * 6 + prog * 18;
            const zy = cy - baseR * 0.42 - prog * baseR * 0.78, zs = 0.72 + prog * 0.46;
            ctx.save(); ctx.translate(zx, zy); ctx.scale(zs, zs);
            ctx.fillStyle = `rgba(226, 232, 240, ${alpha.toFixed(3)})`; ctx.fillText('z', 0, 0); ctx.restore();
          });
          ctx.restore();
        }
        if (state === 'processing' && pose.thinkDotsAlpha > 0.03 && !reducedMotion) {
          const dx0 = cx + baseR * 0.62, dy0 = cy - baseR * 0.78;
          for (let i = 0; i < 3; i++) {
            const w = Math.sin(elapsed * 4.6 - i * 0.85), r = baseR * (0.042 + i * 0.015), a = (0.35 + (w * 0.5 + 0.5) * 0.5) * pose.thinkDotsAlpha;
            ctx.fillStyle = rgbStr(curLight, a);
            ctx.beginPath(); ctx.arc(dx0 + i * baseR * 0.14, dy0 - i * baseR * 0.11 + w * 3.5, r, 0, Math.PI * 2); ctx.fill();
          }
        }
        if (pose.sparkAlpha > 0.04 && !reducedMotion) {
          sparkParticles.forEach((sp) => {
            const prog = ((elapsed * 0.85 + sp.phase) % 1 + 1) % 1, dist = baseR * (1.05 + prog * 0.36);
            const alpha = Math.sin(prog * Math.PI) * 0.62 * pose.sparkAlpha;
            ctx.fillStyle = rgbStr(curLight, alpha);
            ctx.beginPath(); ctx.arc(cx + Math.cos(sp.angle) * dist, cy + Math.sin(sp.angle) * dist, baseR * (0.038 * (1 - prog * 0.5)), 0, Math.PI * 2); ctx.fill();
          });
        }
        ctx.restore();
        requestAnimationFrame(frame);
      }
      requestAnimationFrame(frame);

      return {
        setState(nextState, nextScene, nextColorTheme) {
          if (nextState !== prevState) {
            const wasSleep = prevState === 'idle';
            if (wasSleep && nextState !== 'idle') impulses.push({ hop: 0.58, squash: -0.06 });
            else if (nextState === 'hearing') impulses.push({ hop: 0.34 });
            else if (nextState === 'connecting') impulses.push({ hop: 0.45 });
            else if (nextState === 'processing') impulses.push({ hop: 0.2 });
            else if (nextState === 'responding') impulses.push({ hop: 0.24 });
            else if (nextState === 'paused' || nextState === 'idle') impulses.push({ hop: 0, squash: 0.1 });
            else impulses.push({ hop: 0.14 });
            prevState = nextState;
            canvas.setAttribute('aria-label', nextState === 'idle' ? 'Tap to Talk' : nextState === 'paused' ? 'Tap mascot to resume' : 'Companion mascot, ' + nextState);
          }
          const sceneChanged = scene !== (nextScene || 'active');
          state = nextState;
          scene = nextScene || 'active';
          if (nextState !== 'responding') rawAudioLevel = 0;
          if (nextColorTheme) colorTheme = nextColorTheme;
          if (sceneChanged) applySize();
        },
        setAudioLevel(level) {
          rawAudioLevel = state === 'responding' && typeof level === 'number' ? Math.max(0, Math.min(1, level)) : 0;
        },
      };
    }

    let lastState = 'idle', lastScene = 'idle', lastMsg = '';
    let lastTurns = [], lastSessionId = null;
    let assessmentStage = 'instructions';
    let lastPhaseKey = '';
    const startTap = () => { sendAction({ type: 'start_session' }); };
    const mascot = createJellyMascot(el('mascot'), 'idle', () => {
      const isIdleNow = lastScene === 'idle' && (lastState === 'idle' || lastState === 'ended');
      if (isIdleNow) { startTap(); return; }
      if (lastState === 'paused') { sendAction({ type: 'pause_audio', paused: false }); }
    });

    el('tap-to-talk').onclick = startTap;
    el('pause-btn').onclick = () => { sendAction({ type: 'pause_audio', paused: lastState !== 'paused' }); };
    el('end-btn').onclick = () => { sendAction({ type: 'end_session' }); };

    async function sendAction(payload) {
      try {
        await fetch('/api/action', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      } catch (err) { console.warn('Action failed', err); }
    }

    function render(s) {
      lastState = s.state || 'idle';
      lastScene = s.scene || 'idle';
      lastMsg = s.status_message || '';
      const isIdle = (lastScene === 'idle') && (lastState === 'idle' || lastState === 'ended');
      const visualState = isIdle ? 'idle' : lastState;
      const pal = resolvePalette(visualState, 'auto');
      document.documentElement.style.setProperty('--glow', pal.ambientGlow);

      el('idle-header').classList.toggle('hidden', !isIdle);
      el('tap-to-talk').classList.toggle('hidden', !isIdle);
      el('active-body').classList.toggle('hidden', isIdle);

      mascot.setState(visualState, isIdle ? 'idle' : lastScene);
      mascot.setAudioLevel(typeof s.audio_level === 'number' ? s.audio_level : 0);

      const statusLabels = {
        connecting: 'Waking up…', listening: 'Listening…', hearing: 'Hearing you…',
        processing: 'Hmm, thinking…', responding: 'Speaking…', paused: 'Paused', ended: 'See you soon',
      };
      if (lastScene === 'assessment_neutral') el('status').textContent = (s.scene_payload && s.scene_payload.label) || 'Listening — take your time';
      else if (lastScene === 'incoming_call') el('status').textContent = 'Incoming call from ' + ((s.scene_payload && s.scene_payload.caller) || 'Caregiver');
      else if (lastScene === 'in_call') el('status').textContent = 'In call with ' + ((s.scene_payload && s.scene_payload.caller) || 'Caregiver');
      else if (lastScene === 'choices' && s.scene_payload && s.scene_payload.prompt) el('status').textContent = s.scene_payload.prompt;
      else el('status').textContent = lastMsg || statusLabels[lastState] || 'Ready';

      // Keep the last known dialog when an event carries no transcript, and drop it
      // as soon as the session changes or the conversation ends.
      const phaseKey = `${(s.scene_payload && s.scene_payload.phase_id) || ''}|${(s.scene_payload && s.scene_payload.phase_started_at) || ''}`;
      if (phaseKey !== lastPhaseKey) { lastPhaseKey = phaseKey; assessmentStage = 'instructions'; }
      if (Array.isArray(s.recent_turns)) lastTurns = s.recent_turns;
      if (s.session_id && lastSessionId && s.session_id !== lastSessionId) lastTurns = [];
      if (s.session_id) lastSessionId = s.session_id;
      if (lastState === 'idle' || lastState === 'ended') lastTurns = [];
      const cap = el('caption');
      const turns = (lastTurns || []).filter((t) => t.role !== 'system' && (t.text || '').trim()).slice(-6);
      if (turns.length && lastScene !== 'assessment_neutral' && lastState !== 'processing') {
        cap.textContent = '';
        turns.forEach((t) => {
          const row = document.createElement('div');
          row.className = 'turn ' + (t.role === 'user' ? 'user' : 'assistant');
          const who = document.createElement('span');
          who.className = 'who';
          who.textContent = t.role === 'user' ? 'You' : 'Companion';
          const txt = document.createElement('span');
          txt.className = 'txt';
          txt.textContent = t.text;
          if (t.streaming) {
            const cursor = document.createElement('span');
            cursor.className = 'cursor';
            txt.appendChild(cursor);
          }
          row.appendChild(who);
          row.appendChild(txt);
          cap.appendChild(row);
        });
        cap.classList.remove('hidden');
        cap.scrollTop = cap.scrollHeight;
      } else cap.classList.add('hidden');

      const choicesEl = el('choices');
      choicesEl.innerHTML = '';
      const opts = (lastScene === 'choices' && s.scene_payload && Array.isArray(s.scene_payload.options)) ? s.scene_payload.options : [];
      if (opts.length) {
        choicesEl.classList.remove('hidden');
        opts.forEach((opt) => {
          const b = document.createElement('button');
          b.className = 'glass-btn choice-btn';
          b.textContent = opt.label || opt.id;
          b.onclick = () => { sendAction({ type: 'choice_selected', id: opt.id, label: opt.label }); };
          choicesEl.appendChild(b);
        });
      } else choicesEl.classList.add('hidden');

      const hideControls = isIdle || lastScene === 'assessment_neutral' || lastScene === 'incoming_call' || lastScene === 'in_call';
      el('controls').classList.toggle('hidden', hideControls);
      el('pause-btn').textContent = (lastState === 'paused') ? 'Resume' : 'Pause';

      // Progress bar for assessments (no row of step chips).
      const progressEl = el('phase-progress');
      const progressLabel = el('phase-progress-label');
      const progressFill = el('phase-progress-fill');
      const phaseIdx = (s.scene_payload && typeof s.scene_payload.phase_index === 'number') ? s.scene_payload.phase_index : -1;
      const phaseTotal = (s.scene_payload && typeof s.scene_payload.phase_total === 'number') ? s.scene_payload.phase_total : 0;
      if (lastScene === 'assessment_neutral' && progressEl) {
        if (progressLabel) {
          progressLabel.textContent = phaseTotal > 0 && phaseIdx >= 0 ? `Step ${phaseIdx + 1} of ${phaseTotal}` : '';
        }
        if (progressFill) {
          const pct = phaseTotal > 0 && phaseIdx >= 0 ? Math.max(6, Math.min(100, Math.round(((phaseIdx + 1) / phaseTotal) * 100))) : 8;
          progressFill.style.width = `${pct}%`;
        }
        progressEl.classList.remove('hidden');
      } else if (progressEl) {
        progressEl.classList.add('hidden');
      }

      // Hard-coded assessment gate: "Next" unlocks once the instructions finish being
      // read, "Done" advances the phase. Locked while the model is still talking.
      const assessmentActions = el('assessment-actions');
      const nextBtn = el('assessment-next-btn');
      if (lastScene === 'assessment_neutral' && !isIdle) {
        const speaking = lastState === 'responding' || lastState === 'processing' || lastState === 'connecting';
        const phaseStarted = Date.parse((s.scene_payload && s.scene_payload.phase_started_at) || '') || 0;
        const answered = (lastTurns || []).some((t) => t.role === 'user' && (t.text || '').trim() && Date.parse(t.timestamp) >= phaseStarted);
        const done = answered || assessmentStage === 'answer';
        nextBtn.textContent = speaking ? 'Listening to instructions…' : (done ? 'Done' : 'Next');
        nextBtn.disabled = speaking;
        nextBtn.onclick = () => {
          if (speaking) return;
          if (done) { sendAction({ type: 'assessment_continue' }); return; }
          assessmentStage = 'answer';
          sendAction({ type: 'assessment_next' });
        };
        assessmentActions.classList.remove('hidden');
      } else {
        assessmentActions.classList.add('hidden');
      }

      const notice = el('notice');
      if (s.notice) { notice.textContent = s.notice; notice.classList.remove('hidden'); }
      else notice.classList.add('hidden');

      const weather = el('weather');
      if (s.scene_payload && s.scene_payload.weather) { weather.textContent = s.scene_payload.weather; weather.classList.remove('hidden'); }
      else weather.classList.add('hidden');
    }

    fetch('/api/state').then((r) => r.json()).then(render).catch(() => {});
    const es = new EventSource('/events');
    es.onmessage = (e) => { try { render(JSON.parse(e.data)); } catch {} };
  </script>
</body>
</html>
"""
    return template.replace("__APP_NAME__", safe_name)



class WebDisplayAdapter:
    """Async HTTP + SSE kiosk display server conforming to `DisplayAdapter`.

    May run standalone (serving its own HTTP + SSE kiosk server on `host:port`) or
    bound to a `WebBridgeState` (forwarding updates to `LocalWebBridgeServer`).
    """

    def __init__(
        self,
        bridge_state: WebBridgeState | None = None,
        *,
        host: str = "127.0.0.1",
        port: int = 8765,
        app_name: str = "care-assistant",
        static_dir: Path | None = None,
        on_client_action: ClientActionCallback | None = None,
        max_recent_turns: int = 6,
    ) -> None:
        self.bridge_state = bridge_state
        self.host = host
        self.port = int(port)
        self.app_name = bridge_state.app_name if bridge_state is not None else app_name
        self.static_dir = static_dir
        self.on_client_action = on_client_action

        self._state: SessionState = SessionState.IDLE
        self._status_message: str = ""
        self._audio_level: float = 0.0
        self._scene: str = "idle"
        self._scene_payload: dict[str, Any] = {}
        self._weather: str = ""
        self._notice: str = ""
        self._session_id: str | None = None
        self._recent_turns: deque[dict[str, Any]] = deque(maxlen=max(1, max_recent_turns))

        self._server: asyncio.Server | None = None
        self._subscribers: set[asyncio.Queue[str]] = set()
        self._bound_port: int = self.port
        self._scene_listeners: list[Callable[[str, dict[str, Any]], None]] = []

    def add_scene_listener(self, callback: Callable[[str, dict[str, Any]], None]) -> None:
        """Register a synchronous scene-change hook (used to mute the mic on media)."""
        self._scene_listeners.append(callback)

    @property
    def bound_port(self) -> int:
        return self._bound_port

    def snapshot(self) -> dict[str, Any]:
        payload = dict(self._scene_payload)
        if self._weather and "weather" not in payload:
            payload["weather"] = self._weather
        return {
            "app_name": self.app_name,
            "state": self._state.value,
            "status_message": self._status_message,
            "audio_level": self._audio_level,
            "scene": self._scene,
            "scene_payload": payload,
            "notice": self._notice,
            "session_id": self._session_id,
            "recent_turns": list(self._recent_turns),
            "updated_at": utc_now_iso(),
        }

    async def start(self) -> None:
        if self.bridge_state is not None:
            return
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
        previous_state = self._state
        self._state = state
        self._status_message = message
        if state is not SessionState.RESPONDING:
            self._audio_level = 0.0
        # A new conversation starts a new dialog: clear the rolling transcript on wake,
        # and clear it again when the conversation ends so nothing stale stays on screen.
        if state in {SessionState.IDLE, SessionState.ENDED} or (
            state in {SessionState.CONNECTING, SessionState.LISTENING}
            and previous_state in {SessionState.IDLE, SessionState.ENDED}
        ):
            self._recent_turns.clear()
        if state in {SessionState.IDLE, SessionState.ENDED} and self._scene != "idle":
            self._scene = "idle"
            self._scene_payload = {"weather": self._weather} if self._weather else {}
        elif state not in {SessionState.IDLE, SessionState.ENDED} and self._scene in {"idle", "assessment_neutral"}:
            if self._scene == "idle" or state is SessionState.CONNECTING:
                self._scene = "active"
                self._scene_payload = {"weather": self._weather} if self._weather else {}
        if self.bridge_state is not None:
            self.bridge_state.update_status(state, message)
        await self._broadcast()

    async def show_audio_level(self, level: float) -> None:
        clamped = 0.0 if level <= 0.01 else round(min(1.0, max(0.0, float(level))), 3)
        if self._state is not SessionState.RESPONDING:
            clamped = 0.0
        if clamped == self._audio_level:
            return
        self._audio_level = clamped
        if self.bridge_state is not None:
            self.bridge_state.set_audio_level(clamped)
        await self._broadcast()

    async def show_transcript(self, turn: TranscriptTurn) -> None:
        is_streaming = bool(turn.metadata.get("streaming"))
        turn_id = turn.metadata.get("turn_id")
        # A new conversation starts a new dialog: never mix turns across sessions.
        if self._session_id is not None and turn.session_id != self._session_id:
            self._recent_turns.clear()
        self._session_id = turn.session_id
        entry = {
            "session_id": turn.session_id,
            "role": turn.role,
            "text": turn.text,
            "timestamp": turn.timestamp,
            "streaming": is_streaming,
            "turn_id": turn_id if isinstance(turn_id, str) else None,
        }
        if _merges_into_previous_turn(
            self._recent_turns[-1] if self._recent_turns else None, entry
        ):
            last = self._recent_turns[-1]
            last["text"] = turn.text
            last["timestamp"] = turn.timestamp
            last["streaming"] = is_streaming
        else:
            self._recent_turns.append(entry)
        if self.bridge_state is not None:
            self.bridge_state.append_turn(turn)
        await self._broadcast()

    async def show_notice(self, message: str) -> None:
        self._notice = message
        if self.bridge_state is not None:
            self.bridge_state.set_notice(message)
        await self._broadcast()

    async def show_scene(self, scene: str, payload: dict[str, Any] | None = None) -> None:
        clean = scene.strip().lower() or "idle"
        if clean not in _RESERVED_SCENES:
            logger.debug("Unknown display scene %r; defaulting to 'active'.", scene)
            clean = "active"
        self._scene = clean
        self._scene_payload = dict(payload or {})
        for listener in list(self._scene_listeners):
            try:
                listener(clean, dict(self._scene_payload))
            except Exception:
                logger.debug("scene listener failed", exc_info=True)
        if self.bridge_state is not None:
            self.bridge_state.set_scene(clean, self._scene_payload)
        await self._broadcast()

    async def set_weather(self, weather_summary: str) -> None:
        """Update ambient weather string displayed on the idle kiosk screen."""
        self._weather = weather_summary.strip()
        if self.bridge_state is not None:
            merged = dict(self._scene_payload)
            merged["weather"] = self._weather
            self.bridge_state.set_scene(self._scene, merged)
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

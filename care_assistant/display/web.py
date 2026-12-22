"""Thread-safe in-memory hub and DisplayAdapter for the localhost tablet screen & dashboard."""

from __future__ import annotations

import json
import queue
import threading
from collections import deque
from typing import Any

from care_assistant.core.events import SessionState, TranscriptTurn, utc_now_iso


class WebBridgeState:
    """Holds latest live session state and fans out Server-Sent Events to connected browsers."""

    def __init__(self, *, app_name: str = "care-assistant", max_recent_turns: int = 40) -> None:
        self.app_name = app_name
        self._lock = threading.Lock()
        self._state: SessionState = SessionState.IDLE
        self._status_message: str = "Ready"
        self._active_session_id: str | None = None
        self._last_notice: str = ""
        self._visual_prompt: dict[str, Any] | None = None
        self._updated_at: str = utc_now_iso()
        self._recent_turns: deque[dict[str, Any]] = deque(maxlen=max_recent_turns)
        self._subscribers: set[queue.Queue[str]] = set()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "app_name": self.app_name,
                "state": self._state.value,
                "message": self._status_message,
                "session_id": self._active_session_id,
                "notice": self._last_notice,
                "visual_prompt": dict(self._visual_prompt) if self._visual_prompt else None,
                "recent_turns": list(self._recent_turns),
                "updated_at": self._updated_at,
            }

    def update_status(self, state: SessionState, message: str = "") -> None:
        now = utc_now_iso()
        with self._lock:
            self._state = state
            self._status_message = message
            self._updated_at = now
            if state is SessionState.ENDED or state is SessionState.IDLE:
                self._active_session_id = None
            payload = {
                "state": state.value,
                "message": message,
                "session_id": self._active_session_id,
                "updated_at": now,
            }
        self._publish("status", payload)

    def add_transcript(self, turn: TranscriptTurn) -> None:
        now = utc_now_iso()
        turn_dict = {
            "session_id": turn.session_id,
            "role": turn.role,
            "text": turn.text,
            "timestamp": turn.timestamp,
        }
        with self._lock:
            if self._active_session_id != turn.session_id:
                self._recent_turns.clear()
                self._active_session_id = turn.session_id
            self._recent_turns.append(turn_dict)
            self._updated_at = now
        self._publish("transcript", turn_dict)

    def add_notice(self, message: str) -> None:
        now = utc_now_iso()
        with self._lock:
            self._last_notice = message
            self._updated_at = now
        self._publish("notice", {"message": message, "updated_at": now})

    def set_visual_prompt(self, prompt: dict[str, Any] | None) -> None:
        """Optionally show/clear a calm prompt card on the tablet during structured activities."""
        now = utc_now_iso()
        with self._lock:
            self._visual_prompt = dict(prompt) if prompt else None
            self._updated_at = now
        self._publish("visual_prompt", {"visual_prompt": self._visual_prompt, "updated_at": now})

    def notify_data_updated(self, resource: str = "all") -> None:
        self._publish("data_updated", {"resource": resource, "updated_at": utc_now_iso()})

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=100)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def _publish(self, event_name: str, data: dict[str, Any]) -> None:
        encoded = f"event: {event_name}\ndata: {json.dumps(data)}\n\n"
        with self._lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                q.put_nowait(encoded)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(encoded)
                except queue.Empty:
                    pass


class WebDisplayAdapter:
    """Implements `DisplayAdapter` by pushing live state/captions to `WebBridgeState`."""

    def __init__(self, bridge_state: WebBridgeState) -> None:
        self.bridge_state = bridge_state

    async def show_status(self, state: SessionState, message: str = "") -> None:
        self.bridge_state.update_status(state, message)

    async def show_transcript(self, turn: TranscriptTurn) -> None:
        self.bridge_state.add_transcript(turn)

    async def show_notice(self, message: str) -> None:
        self.bridge_state.add_notice(message)

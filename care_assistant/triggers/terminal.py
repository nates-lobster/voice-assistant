"""Keyboard/stdin fallback trigger adapter for Phase 1 desktop development."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable
from typing import TextIO

from care_assistant.core.events import SessionEvent, SessionEventType
from care_assistant.triggers.base import EventEmitter

COMMAND_HELP = (
    "Commands: [s]tart | [p]ause | [r]esume | [e]nd | [q]uit | [h]elp"
)


def parse_terminal_command(raw_line: str, *, source: str = "terminal") -> SessionEvent | None:
    """Convert a typed terminal line into a SessionEvent (or None if unrecognized/empty)."""
    cmd = raw_line.strip().lower()
    if cmd in {"s", "start"}:
        return SessionEvent(event_type=SessionEventType.START_SESSION, source=source)
    if cmd in {"p", "pause"}:
        return SessionEvent(
            event_type=SessionEventType.PAUSE_AUDIO,
            source=source,
            metadata={"paused": True},
        )
    if cmd in {"r", "resume"}:
        return SessionEvent(
            event_type=SessionEventType.PAUSE_AUDIO,
            source=source,
            metadata={"paused": False},
        )
    if cmd in {"e", "end", "stop"}:
        return SessionEvent(event_type=SessionEventType.END_SESSION, source=source)
    if cmd in {"q", "quit", "exit"}:
        return SessionEvent(
            event_type=SessionEventType.END_SESSION,
            source=source,
            metadata={"exit_app": True},
        )
    return None


class TerminalTriggerAdapter:
    """Reads simple line commands from stdin without blocking the asyncio loop."""

    def __init__(
        self,
        *,
        stream: TextIO | None = None,
        output: Callable[[str], None] = print,
    ) -> None:
        self._stream = stream if stream is not None else sys.stdin
        self._output = output
        self._task: asyncio.Task[None] | None = None
        self._running = False

    async def start(self, emit: EventEmitter) -> None:
        if self._running:
            return
        self._running = True
        self._output(COMMAND_HELP)
        self._task = asyncio.create_task(self._read_loop(emit))

    async def stop(self) -> None:
        self._running = False
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def _read_loop(self, emit: EventEmitter) -> None:
        loop = asyncio.get_running_loop()
        while self._running:
            try:
                line = await loop.run_in_executor(None, self._stream.readline)
            except asyncio.CancelledError:
                break
            if not line:
                await emit(
                    SessionEvent(
                        event_type=SessionEventType.END_SESSION,
                        source="terminal_eof",
                        metadata={"exit_app": True},
                    )
                )
                break

            cmd = line.strip().lower()
            if not cmd:
                continue
            if cmd in {"h", "help", "?"}:
                self._output(COMMAND_HELP)
                continue

            event = parse_terminal_command(line)
            if event is None:
                self._output(f"Unknown command: {cmd!r}. {COMMAND_HELP}")
                continue
            await emit(event)
            if event.metadata.get("exit_app"):
                break

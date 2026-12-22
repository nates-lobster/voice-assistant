"""Composite trigger adapter for running terminal fallback alongside optional hardware triggers."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from care_assistant.triggers.base import EventEmitter, TriggerAdapter

logger = logging.getLogger(__name__)


class CompositeTriggerAdapter:
    """Fans out `start`, `stop`, `pause`, and `resume` across multiple trigger adapters.

    Ensures `TerminalTriggerAdapter` can always coexist with optional GPIO sensors
    and/or offline wakeword detection.
    """

    def __init__(self, triggers: Sequence[TriggerAdapter]) -> None:
        self._triggers = tuple(triggers)
        self._started_triggers: list[TriggerAdapter] = []

    @property
    def triggers(self) -> tuple[TriggerAdapter, ...]:
        return self._triggers

    async def start(self, emit: EventEmitter) -> None:
        started: list[TriggerAdapter] = []
        try:
            for trigger in self._triggers:
                await trigger.start(emit)
                started.append(trigger)
        except Exception:
            for trigger in reversed(started):
                try:
                    await trigger.stop()
                except Exception:
                    logger.exception("Error stopping trigger %s during rollback", type(trigger).__name__)
            raise
        self._started_triggers = started

    async def pause(self) -> None:
        """Pause any child trigger that exposes an async `pause()` hook (e.g. mic release)."""
        for trigger in self._started_triggers:
            pause_fn = getattr(trigger, "pause", None)
            if callable(pause_fn):
                await pause_fn()

    async def resume(self) -> None:
        """Resume any child trigger that exposes an async `resume()` hook."""
        last_exc: Exception | None = None
        for trigger in self._started_triggers:
            resume_fn = getattr(trigger, "resume", None)
            if callable(resume_fn):
                try:
                    await resume_fn()
                except Exception as exc:
                    last_exc = exc
                    logger.exception("Error resuming trigger %s", type(trigger).__name__)
        if last_exc is not None:
            raise last_exc

    async def stop(self) -> None:
        triggers = list(reversed(self._started_triggers or self._triggers))
        self._started_triggers = []
        for trigger in triggers:
            try:
                await trigger.stop()
            except Exception:
                logger.exception("Error stopping trigger %s", type(trigger).__name__)

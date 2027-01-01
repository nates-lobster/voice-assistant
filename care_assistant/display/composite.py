"""Composite display adapter fanning updates out to multiple DisplayAdapters."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from care_assistant.core.events import SessionState, TranscriptTurn
from care_assistant.display.base import DisplayAdapter

logger = logging.getLogger(__name__)


class CompositeDisplayAdapter:
    """Forwards display events to all child adapters, isolating individual failures."""

    def __init__(self, adapters: Sequence[DisplayAdapter]) -> None:
        self.adapters = tuple(adapters)

    async def start(self) -> None:
        for adapter in self.adapters:
            start_fn = getattr(adapter, "start", None)
            if not callable(start_fn):
                continue
            try:
                await start_fn()
            except Exception:
                logger.exception("Display adapter %r failed in start", adapter)

    async def stop(self) -> None:
        for adapter in self.adapters:
            stop_fn = getattr(adapter, "stop", None)
            if not callable(stop_fn):
                continue
            try:
                await stop_fn()
            except Exception:
                logger.exception("Display adapter %r failed in stop", adapter)

    async def show_status(self, state: SessionState, message: str = "") -> None:
        for adapter in self.adapters:
            try:
                await adapter.show_status(state, message)
            except Exception:
                logger.exception("Display adapter %r failed in show_status", adapter)

    async def show_transcript(self, turn: TranscriptTurn) -> None:
        for adapter in self.adapters:
            try:
                await adapter.show_transcript(turn)
            except Exception:
                logger.exception("Display adapter %r failed in show_transcript", adapter)

    async def show_notice(self, message: str) -> None:
        for adapter in self.adapters:
            try:
                await adapter.show_notice(message)
            except Exception:
                logger.exception("Display adapter %r failed in show_notice", adapter)

    async def show_scene(self, scene: str, payload: dict[str, Any] | None = None) -> None:
        for adapter in self.adapters:
            show_fn = getattr(adapter, "show_scene", None)
            if not callable(show_fn):
                continue
            try:
                await show_fn(scene, payload)
            except Exception:
                logger.exception("Display adapter %r failed in show_scene", adapter)

    async def show_audio_level(self, level: float) -> None:
        for adapter in self.adapters:
            level_fn = getattr(adapter, "show_audio_level", None)
            if not callable(level_fn):
                continue
            try:
                await level_fn(level)
            except Exception:
                logger.exception("Display adapter %r failed in show_audio_level", adapter)


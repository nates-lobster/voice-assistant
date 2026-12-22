"""Composite display adapter fanning status/transcripts/notices to multiple outputs."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from care_assistant.core.events import SessionState, TranscriptTurn
from care_assistant.display.base import DisplayAdapter

logger = logging.getLogger(__name__)


class CompositeDisplayAdapter:
    """Broadcasts display events to every configured adapter without failing the voice loop."""

    def __init__(self, adapters: Sequence[DisplayAdapter]) -> None:
        self._adapters = tuple(adapters)

    @property
    def adapters(self) -> tuple[DisplayAdapter, ...]:
        return self._adapters

    async def show_status(self, state: SessionState, message: str = "") -> None:
        for adapter in self._adapters:
            try:
                await adapter.show_status(state, message)
            except Exception:
                logger.exception("Display adapter %s failed in show_status", type(adapter).__name__)

    async def show_transcript(self, turn: TranscriptTurn) -> None:
        for adapter in self._adapters:
            try:
                await adapter.show_transcript(turn)
            except Exception:
                logger.exception(
                    "Display adapter %s failed in show_transcript", type(adapter).__name__
                )

    async def show_notice(self, message: str) -> None:
        for adapter in self._adapters:
            try:
                await adapter.show_notice(message)
            except Exception:
                logger.exception("Display adapter %s failed in show_notice", type(adapter).__name__)

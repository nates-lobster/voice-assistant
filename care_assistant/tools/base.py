"""Tool registry boundary for optional live assistant extensions."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol


class ToolProvider(Protocol):
    """Supplies optional async tool definitions when gated feature flags are enabled."""

    def get_tools(self) -> Sequence[Any]:
        """Return provider-compatible tool declarations or callables."""
        ...

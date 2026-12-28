"""Decoupled display adapter boundary (terminal output + web kiosk screens)."""

from care_assistant.display.composite import CompositeDisplayAdapter
from care_assistant.display.web import WebDisplayAdapter

__all__ = ["CompositeDisplayAdapter", "WebDisplayAdapter"]

"""Live interactive kiosk screen tools (Phase 5D).

Allows the voice model to present large touch-friendly choice cards on the
patient kiosk screen without coupling the core voice loop to any browser.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from care_assistant.memory.tools import LiveToolSpec

ChoiceWaiter = Callable[[float | None], Awaitable[dict[str, Any] | None]]


def build_screen_tools(
    display: Any,
    *,
    wait_for_choice: ChoiceWaiter | None = None,
) -> tuple[LiveToolSpec, ...]:
    """Build `present_screen_choices` and `clear_screen_scene` live tools."""

    async def _present_screen_choices(args: dict[str, Any]) -> dict[str, Any]:
        show_scene = getattr(display, "show_scene", None)
        if not callable(show_scene):
            return {
                "shown": False,
                "note": "No interactive kiosk screen attached; ask the question verbally.",
            }
        prompt = str(args.get("prompt", "")).strip()
        raw_options = args.get("options") or []
        options: list[dict[str, str]] = []
        for idx, item in enumerate(raw_options):
            if isinstance(item, dict):
                label = str(item.get("label") or item.get("id") or "").strip()
                opt_id = str(item.get("id") or f"opt_{idx + 1}").strip()
            else:
                label = str(item).strip()
                opt_id = f"opt_{idx + 1}"
            if label:
                options.append({"id": opt_id, "label": label})
        if not options:
            return {"shown": False, "error": "Provide at least one option to display."}

        payload: dict[str, Any] = {"prompt": prompt, "options": options}
        await show_scene("choices", payload)

        wait_timeout = args.get("wait_timeout_s")
        selected: dict[str, Any] | None = None
        if wait_for_choice is not None and wait_timeout:
            try:
                timeout_s = max(0.5, min(60.0, float(wait_timeout)))
            except (TypeError, ValueError):
                timeout_s = 0.0
            if timeout_s > 0:
                selected = await wait_for_choice(timeout_s)
                if selected is not None:
                    await show_scene("active", {})
        return {
            "shown": True,
            "prompt": prompt,
            "options": options,
            "selected": selected,
            "note": (
                "Speaker tapped an option."
                if selected is not None
                else "Options are now visible on screen; accept either a tap or a spoken answer."
            ),
        }

    async def _clear_screen_scene(_args: dict[str, Any]) -> dict[str, Any]:
        show_scene = getattr(display, "show_scene", None)
        if not callable(show_scene):
            return {"cleared": False}
        await show_scene("active", {})
        return {"cleared": True}

    return (
        LiveToolSpec(
            name="present_screen_choices",
            description=(
                "Show large, high-contrast touch buttons on the patient kiosk screen "
                "(for example Yes/No or 2-4 simple activity choices). Never show "
                "memory-assessment target words on screen."
            ),
            properties={
                "prompt": {
                    "type": "string",
                    "description": "Short, calm question shown above the buttons.",
                },
                "options": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "2 to 4 short button labels (e.g. ['Yes', 'No']).",
                },
                "wait_timeout_s": {
                    "type": "number",
                    "description": "Optional seconds (0-60) to wait for a tap before continuing verbally.",
                },
            },
            required=("options",),
            handler=_present_screen_choices,
        ),
        LiveToolSpec(
            name="clear_screen_scene",
            description="Return the kiosk screen from choice buttons back to the calm active view.",
            properties={},
            required=(),
            handler=_clear_screen_scene,
        ),
    )

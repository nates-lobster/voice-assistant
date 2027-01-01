"""External Markdown prompt loader."""

from __future__ import annotations

from pathlib import Path

REQUIRED_PROMPT_FILES = ("persona.md", "safety_rules.md")
CHECKIN_PROMPT_FILE = "cognitive_checkin.md"
TIER_PROMPT_FILES = {
    "coach": "tier_coach.md",
    "helper": "tier_helper.md",
    "caretaker": "tier_caretaker.md",
}


class PromptLoadError(FileNotFoundError):
    """Raised when a required external Markdown prompt file is missing or empty."""


def _read_prompt_file(path: Path, *, app_name: str) -> str:
    if not path.is_file():
        raise PromptLoadError(f"Required prompt file not found: {path}")
    content = path.read_text(encoding="utf-8").strip()
    if not content:
        raise PromptLoadError(f"Prompt file is empty: {path}")
    return content.replace("{{APP_NAME}}", app_name)


def _tool_name_and_description(tool: object) -> tuple[str, str] | None:
    name = getattr(tool, "name", None)
    if not isinstance(name, str) or not name.strip():
        return None
    description = getattr(tool, "description", "") or ""
    return name.strip(), " ".join(str(description).split())


def build_tool_catalog(tools: object) -> str:
    """Render the exact tools available this session as a system-prompt section.

    Provider APIs such as Groq reject any tool call whose name is not in the
    request's tool list, so the prompt must never advertise a tool that is not
    registered. Building the list from the live tool specs (instead of a
    hard-coded paragraph) keeps the two in sync for every feature-flag and tier
    combination.
    """
    if not tools:
        return ""
    entries: list[tuple[str, str]] = []
    seen: set[str] = set()
    for tool in tools:  # type: ignore[union-attr]
        parsed = _tool_name_and_description(tool)
        if parsed is None:
            continue
        name, description = parsed
        if name in seen:
            continue
        seen.add(name)
        entries.append((name, description))
    if not entries:
        return ""

    lines = [
        "## Available tools",
        "",
        "These are the only tools you can call. Use the exact names below: never invent a "
        "tool name, never rename or shorten one, and never call a tool that is not listed "
        "here. If none of them fit what the person asked for, say so in your own words "
        "instead of calling anything.",
        "",
    ]
    for name, description in entries:
        lines.append(f"- `{name}` — {description}" if description else f"- `{name}`")
    return "\n".join(lines)


def append_tool_catalog(system_prompt: str, tools: object) -> str:
    """Append the live tool catalog to a system prompt (no-op when there are no tools)."""
    catalog = build_tool_catalog(tools)
    if not catalog:
        return system_prompt
    return f"{system_prompt.rstrip()}\n\n---\n\n{catalog}"


def load_system_prompt(
    prompts_dir: Path,
    *,
    include_checkins: bool = False,
    app_name: str = "care-assistant",
    care_tier: str = "caretaker",
) -> str:
    """Assemble the live system prompt from standalone Markdown files.

    Safety rules are always loaded after persona and tier guidance so
    non-diagnostic boundaries remain explicit at the end of the base prompt.
    """
    persona = _read_prompt_file(prompts_dir / "persona.md", app_name=app_name)
    sections = [persona]

    tier_filename = TIER_PROMPT_FILES.get((care_tier or "caretaker").strip().lower())
    if tier_filename:
        tier_path = prompts_dir / tier_filename
        if tier_path.is_file():
            sections.append(_read_prompt_file(tier_path, app_name=app_name))

    if include_checkins:
        sections.append(_read_prompt_file(prompts_dir / CHECKIN_PROMPT_FILE, app_name=app_name))

    sections.append(_read_prompt_file(prompts_dir / "safety_rules.md", app_name=app_name))
    return "\n\n---\n\n".join(sections)

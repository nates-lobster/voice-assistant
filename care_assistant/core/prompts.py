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

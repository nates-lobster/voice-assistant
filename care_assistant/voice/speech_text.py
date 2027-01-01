"""Deterministic spoken-only text normalizer for TTS and transcripts.

Ensures the assistant outputs strictly words a voice synthesizer should read aloud:
- Removes emojis, pictographs, and decorative Unicode symbols
- Strips simple Markdown markers (bold, italics, backticks, headings)
- Expands common units and abbreviations (e.g. ``47 F`` -> ``47 degrees Fahrenheit``,
  ``12 mph`` -> ``12 miles per hour``, ``30%`` -> ``30 percent``)
"""

from __future__ import annotations

import re

# Broad coverage of emojis, pictographs, dingbats, flags, variation selectors, and ZWJ.
_EMOJI_RE = re.compile(
    "["
    "\U0001F1E0-\U0001F1FF"  # flags
    "\U0001F300-\U0001F5FF"  # symbols & pictographs
    "\U0001F600-\U0001F64F"  # emoticons
    "\U0001F680-\U0001F6FF"  # transport & map
    "\U0001F700-\U0001F77F"  # alchemical
    "\U0001F780-\U0001F7FF"  # geometric extended
    "\U0001F800-\U0001F8FF"  # supplemental arrows
    "\U0001F900-\U0001F9FF"  # supplemental symbols & pictographs
    "\U0001FA00-\U0001FA6F"  # chess symbols
    "\U0001FA70-\U0001FAFF"  # symbols & pictographs extended-A
    "\u2600-\u26FF"          # misc symbols (sun, cloud, umbrella, etc.)
    "\u2700-\u27BF"          # dingbats
    "\uFE0E\uFE0F"           # variation selectors
    "\u200D"                 # zero-width joiner
    "]+",
    flags=re.UNICODE,
)

# Degree/unit patterns normalized to natural spoken English.
_TEMP_F_RE = re.compile(
    r"(-?\d+(?:\.\d+)?)\s*(?:°\s*F\b|deg(?:rees?)?\.?\s*F\b|(?<=\d)\s+F\b|(?<=\d)F\b)",
    re.IGNORECASE,
)
_TEMP_C_RE = re.compile(
    r"(-?\d+(?:\.\d+)?)\s*(?:°\s*C\b|deg(?:rees?)?\.?\s*C\b|(?<=\d)\s+C\b|(?<=\d)C\b)",
    re.IGNORECASE,
)
_DEG_ONLY_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*°")
_MPH_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*mph\b", re.IGNORECASE)
_KPH_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:km/h|kph)\b", re.IGNORECASE)
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_MINS_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*mins?\.?\b", re.IGNORECASE)
_SECS_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*secs?\.?\b", re.IGNORECASE)
_HRS_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*hrs?\.?\b", re.IGNORECASE)
_LBS_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*lbs?\.?\b", re.IGNORECASE)
_OZ_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*oz\.?\b", re.IGNORECASE)
_FT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*ft\.?\b", re.IGNORECASE)
_MARKDOWN_INLINE_RE = re.compile(r"(\*\*|__|`|~~)")
_MARKDOWN_BULLET_RE = re.compile(r"(?m)^\s*(?:[-*+]\s+|#+\s+)")
_SINGLE_STAR_RE = re.compile(r"\*(?!\s)([^*]+?)(?<!\s)\*")


def _plural_unit(num_str: str, singular: str, plural: str) -> str:
    try:
        value = float(num_str)
    except ValueError:
        return f"{num_str} {plural}"
    return f"{num_str} {singular if value == 1.0 else plural}"


def normalize_for_speech(text: str, *, preserve_boundaries: bool = False) -> str:
    """Return clean, natural, speakable plain text free of emojis and shorthand.

    When `preserve_boundaries=True`, preserves leading and trailing spaces so streaming
    token chunks (e.g. ``" a"``, ``" calm"``) do not collapse into joined words.
    """
    if not text:
        return ""

    has_leading = preserve_boundaries and bool(text[:1].isspace())
    has_trailing = preserve_boundaries and bool(text[-1:].isspace())

    out = _EMOJI_RE.sub("", text)
    out = _MARKDOWN_BULLET_RE.sub("", out)
    out = _MARKDOWN_INLINE_RE.sub("", out)
    out = _SINGLE_STAR_RE.sub(r"\1", out)

    # Expand temperature & measurement shorthand.
    out = _TEMP_F_RE.sub(lambda m: _plural_unit(m.group(1), "degree Fahrenheit", "degrees Fahrenheit"), out)
    out = _TEMP_C_RE.sub(lambda m: _plural_unit(m.group(1), "degree Celsius", "degrees Celsius"), out)
    out = _DEG_ONLY_RE.sub(lambda m: _plural_unit(m.group(1), "degree", "degrees"), out)
    out = _MPH_RE.sub(lambda m: f"{m.group(1)} miles per hour", out)
    out = _KPH_RE.sub(lambda m: f"{m.group(1)} kilometers per hour", out)
    out = _PCT_RE.sub(r"\1 percent", out)
    out = _MINS_RE.sub(lambda m: _plural_unit(m.group(1), "minute", "minutes"), out)
    out = _SECS_RE.sub(lambda m: _plural_unit(m.group(1), "second", "seconds"), out)
    out = _HRS_RE.sub(lambda m: _plural_unit(m.group(1), "hour", "hours"), out)
    out = _LBS_RE.sub(lambda m: _plural_unit(m.group(1), "pound", "pounds"), out)
    out = _OZ_RE.sub(lambda m: _plural_unit(m.group(1), "ounce", "ounces"), out)
    out = _FT_RE.sub(lambda m: _plural_unit(m.group(1), "foot", "feet"), out)
    out = out.replace(" & ", " and ")

    # Clean up whitespace & stray punctuation spacing left by removed emojis.
    out = re.sub(r"\s+([.,!?;:])", r"\1", out)
    words = out.split()
    if not words:
        return " " if (has_leading or has_trailing) else ""
    cleaned = " ".join(words)
    if preserve_boundaries:
        if has_leading and not cleaned.startswith(" "):
            cleaned = " " + cleaned
        if has_trailing and not cleaned.endswith(" "):
            cleaned = cleaned + " "
    return cleaned

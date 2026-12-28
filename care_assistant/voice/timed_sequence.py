"""Exact-gap word sequence runner for standardized list presentation (e.g. CVLT)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence

WordCallback = Callable[[str], Awaitable[None]]
WordEndCallback = Callable[[str, int], Awaitable[None]]
SleepCallback = Callable[[float], Awaitable[None]]


def clean_word_sequence(words: Sequence[str]) -> list[str]:
    """Normalize whitespace and drop empty entries from a word list."""
    cleaned: list[str] = []
    for item in words:
        text = " ".join(str(item).split())
        if text:
            cleaned.append(text)
    return cleaned


async def run_timed_word_sequence(
    words: Sequence[str],
    *,
    gap_s: float = 1.0,
    speak_word: WordCallback,
    wait_for_word_end: WordEndCallback,
    sleep: SleepCallback = asyncio.sleep,
    should_abort: Callable[[], bool] | None = None,
) -> int:
    """Present each word, wait for it to finish, then pause `gap_s` between words.

    Returns the number of words successfully spoken.
    """
    cleaned = clean_word_sequence(words)
    gap = max(0.0, float(gap_s))
    spoken = 0
    for index, word in enumerate(cleaned):
        if should_abort is not None and should_abort():
            break
        await speak_word(word)
        await wait_for_word_end(word, index)
        spoken += 1
        if index < len(cleaned) - 1 and gap > 0:
            if should_abort is not None and should_abort():
                break
            await sleep(gap)
    return spoken

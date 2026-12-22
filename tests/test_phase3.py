"""Phase 3 & half-duplex turn buffering unit tests (stdlib only)."""

from __future__ import annotations

import asyncio
import struct
import unittest

from care_assistant.analysis.base import NoOpPostSessionAnalyzer
from care_assistant.analysis.post_session import (
    AnthropicPostSessionAnalyzer,
    GeminiPostSessionAnalyzer,
    LocalTranscriptSummaryAnalyzer,
    build_post_session_analyzer,
    enforce_non_diagnostic_guardrails,
)
from care_assistant.core.config import load_settings
from care_assistant.core.events import TranscriptTurn
from care_assistant.voice.observer import HalfDuplexAudioGate


def _pcm(amplitude: int, samples: int = 160) -> bytes:
    return struct.pack("<" + "h" * samples, *([amplitude] * samples))


class HalfDuplexAndPhase3Tests(unittest.TestCase):
    def test_half_duplex_ignores_click_and_replays_sustained_speech(self) -> None:
        now = 0.0
        gate = HalfDuplexAudioGate(
            allow_barge_in=False,
            noise_gate_rms=100.0,
            barge_in_rms_threshold=500.0,
            min_speech_chunks=3,
            echo_tail_ms=300,
            clock=lambda: now,
        )

        # Single bump while bot is speaking is dropped (not latched).
        out, muted = gate.process_chunk("bump", _pcm(900), bot_speaking=True)
        self.assertEqual(out, [])
        self.assertTrue(muted)
        self.assertFalse(gate.has_pending_audio())

        # Quiet background noise resets consecutive loud counter.
        gate.process_chunk("hum", _pcm(120), bot_speaking=True)

        # Sustained user speech overtop the bot latches & gets buffered.
        gate.process_chunk("u1", _pcm(700), bot_speaking=True)
        gate.process_chunk("u2", _pcm(750), bot_speaking=True)
        out3, _ = gate.process_chunk("u3", _pcm(800), bot_speaking=True)
        gate.process_chunk("u4", _pcm(720), bot_speaking=True)
        self.assertEqual(out3, [])
        self.assertTrue(gate.has_pending_audio())

        # Bot stops -> echo tail suppresses immediate replay during cooldown.
        gate.notify_bot_stopped_speaking()
        now = 0.1
        out_cd, _ = gate.process_chunk("tail", _pcm(200), bot_speaking=False)
        self.assertEqual(out_cd, [])

        # After cooldown ends -> remembered speech replays ahead of the new frame.
        now = 0.5
        out_after, muted_after = gate.process_chunk("live", _pcm(400), bot_speaking=False)
        self.assertFalse(muted_after)
        self.assertEqual(out_after, ["u3", "u4", "live"])
        self.assertEqual(gate.buffered_replayed_chunks, 2)
        self.assertFalse(gate.has_pending_audio())

    def test_noise_gate_mutes_low_hum_when_barge_in_enabled(self) -> None:
        gate = HalfDuplexAudioGate(allow_barge_in=True, noise_gate_rms=250.0)
        out_low, muted_low = gate.process_chunk("hum", _pcm(100), bot_speaking=False)
        self.assertEqual(out_low, [])
        self.assertTrue(muted_low)

        out_voice, muted_voice = gate.process_chunk("voice", _pcm(600), bot_speaking=False)
        self.assertEqual(out_voice, ["voice"])
        self.assertFalse(muted_voice)

    def test_non_diagnostic_guardrails_redact_clinical_claims(self) -> None:
        result = enforce_non_diagnostic_guardrails(
            {
                "session_id": "s-guard",
                "summary_text": "The speaker may be diagnosed with mild decline and should stop taking medication.",
                "highlights": [" calm tone ", ""],
                "indicators": {"mood_note": "relaxed"},
                "analyzer_model": "test-model",
            }
        )
        self.assertNotIn("diagnosed with", result["summary_text"].lower())
        self.assertNotIn("stop taking medication", result["summary_text"].lower())
        self.assertIn("non-diagnostic", result["summary_text"].lower())
        self.assertTrue(result["indicators"]["non_diagnostic"])
        self.assertEqual(len(result["indicators"]["guardrail_redactions"]), 2)
        self.assertEqual(result["highlights"], ["calm tone"])

    def test_local_transcript_summary_analyzer(self) -> None:
        async def _scenario() -> None:
            analyzer = LocalTranscriptSummaryAnalyzer()
            turns = [
                TranscriptTurn(session_id="s-loc", role="user", text="Good morning, I enjoy tea."),
                TranscriptTurn(session_id="s-loc", role="assistant", text="Good morning! Tea sounds lovely."),
            ]
            checkins = [{"category": "mood", "question_label": "feeling", "response_text": "calm"}]
            summary = await analyzer.analyze("s-loc", turns, checkins)
            self.assertEqual(summary["session_id"], "s-loc")
            self.assertEqual(summary["analyzer_model"], "local-deterministic-v1")
            self.assertEqual(summary["indicators"]["user_turn_count"], 1)
            self.assertEqual(summary["indicators"]["checkin_count"], 1)
            self.assertTrue(summary["indicators"]["non_diagnostic"])

        asyncio.run(_scenario())

    def test_build_post_session_analyzer_selection(self) -> None:
        s_off = load_settings(environ={"ENABLE_POST_SESSION_ANALYSIS": "false"})
        self.assertIsInstance(build_post_session_analyzer(s_off), NoOpPostSessionAnalyzer)

        s_local = load_settings(
            environ={"ENABLE_POST_SESSION_ANALYSIS": "true", "POST_SESSION_PROVIDER": "local"}
        )
        self.assertIsInstance(build_post_session_analyzer(s_local), LocalTranscriptSummaryAnalyzer)

        s_gemini = load_settings(
            environ={
                "ENABLE_POST_SESSION_ANALYSIS": "true",
                "POST_SESSION_PROVIDER": "gemini",
                "GEMINI_API_KEY": "gm-test-placeholder",
            }
        )
        gemini_analyzer = build_post_session_analyzer(s_gemini)
        self.assertIsInstance(gemini_analyzer, GeminiPostSessionAnalyzer)
        self.assertEqual(gemini_analyzer.api_key, "gm-test-placeholder")
        self.assertEqual(gemini_analyzer.model, "gemini-helium")

        s_anthropic = load_settings(
            environ={
                "ENABLE_POST_SESSION_ANALYSIS": "true",
                "POST_SESSION_PROVIDER": "anthropic",
                "POST_SESSION_MODEL": "claude-haiku-example",
                "POST_SESSION_API_KEY": "sk-test-placeholder",
            }
        )
        self.assertIsInstance(
            build_post_session_analyzer(s_anthropic), AnthropicPostSessionAnalyzer
        )


if __name__ == "__main__":
    unittest.main()

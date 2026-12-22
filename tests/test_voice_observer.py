"""Unit tests for transcript buffering, status transitions, and audio diagnostics."""

from __future__ import annotations

import asyncio
import struct
import unittest

from care_assistant.core.events import SessionState, TranscriptTurn
from care_assistant.voice.observer import (
    TranscriptAndAudioTracker,
    compute_pcm16_rms,
    wait_for_tracker_speech_end,
)


def _make_pcm16(amplitude: int, samples: int = 160) -> bytes:
    return struct.pack("<" + "h" * samples, *([amplitude] * samples))


class VoiceObserverTests(unittest.TestCase):
    def test_compute_pcm16_rms(self) -> None:
        self.assertEqual(compute_pcm16_rms(b""), 0.0)
        self.assertEqual(compute_pcm16_rms(_make_pcm16(0)), 0.0)
        self.assertAlmostEqual(compute_pcm16_rms(_make_pcm16(1000)), 1000.0, places=2)

    def test_input_and_output_audio_diagnostics_fire_once_and_summarize(self) -> None:
        async def _scenario() -> None:
            notices: list[str] = []

            async def _on_notice(msg: str) -> None:
                notices.append(msg)

            tracker = TranscriptAndAudioTracker("s-1", on_notice=_on_notice)

            # Silent chunk triggers active notice but not speech signal notice.
            await tracker.record_input_audio(_make_pcm16(0), sample_rate=16000)
            self.assertEqual(len(notices), 1)
            self.assertIn("Mic stream active", notices[0])

            # Paused frames are ignored completely.
            await tracker.record_input_audio(_make_pcm16(2000), sample_rate=16000, paused=True)
            self.assertEqual(tracker.input_audio_chunks, 1)

            # Active speech triggers signal notice once.
            await tracker.record_input_audio(_make_pcm16(500), sample_rate=16000)
            await tracker.record_input_audio(_make_pcm16(600), sample_rate=16000)
            self.assertEqual(len(notices), 2)
            self.assertIn("Mic speech signal detected", notices[1])

            # Output audio triggers one-time notice.
            await tracker.record_output_audio(_make_pcm16(300), sample_rate=24000, num_channels=1)
            await tracker.record_output_audio(_make_pcm16(300), sample_rate=24000, num_channels=1)
            self.assertEqual(len(notices), 3)
            self.assertIn("Model audio received", notices[2])

            await tracker.report_summary()
            self.assertIn("mic_chunks=3", notices[-1])
            self.assertIn("out_chunks=2", notices[-1])

        asyncio.run(_scenario())

    def test_status_transitions_and_no_response_warning(self) -> None:
        async def _scenario() -> None:
            now = 0.0
            states: list[SessionState] = []
            notices: list[str] = []

            async def _on_status(state: SessionState, message: str) -> None:
                states.append(state)

            async def _on_notice(msg: str) -> None:
                notices.append(msg)

            tracker = TranscriptAndAudioTracker(
                "s-status",
                on_status=_on_status,
                on_notice=_on_notice,
                silence_timeout_ms=1000,
                speech_rms_threshold=300.0,
                response_warn_s=5.0,
                clock=lambda: now,
            )

            # Mic active -> LISTENING
            await tracker.record_input_audio(_make_pcm16(0))
            # Speech -> HEARING
            now = 0.5
            await tracker.record_input_audio(_make_pcm16(600))
            await tracker.record_input_audio(_make_pcm16(650))  # debounced; no duplicate HEARING
            # Silence >= 1s -> PROCESSING
            now = 1.6
            await tracker.record_input_audio(_make_pcm16(10))
            # Still no response after >5s -> diagnostic notice once
            now = 7.0
            await tracker.record_input_audio(_make_pcm16(10))
            await tracker.record_input_audio(_make_pcm16(10))
            # Model audio arrives -> RESPONDING -> flush returns to LISTENING
            await tracker.record_output_audio(_make_pcm16(400))
            await tracker.flush_assistant_turn()

            self.assertEqual(
                states,
                [
                    SessionState.LISTENING,
                    SessionState.HEARING,
                    SessionState.PROCESSING,
                    SessionState.RESPONDING,
                    SessionState.LISTENING,
                ],
            )
            warn_notices = [n for n in notices if "0 output chunks" in n]
            self.assertEqual(len(warn_notices), 1)

        asyncio.run(_scenario())

    def test_debug_frames_logs_unique_names_once(self) -> None:
        async def _scenario() -> None:
            notices: list[str] = []

            async def _on_notice(msg: str) -> None:
                notices.append(msg)

            tracker = TranscriptAndAudioTracker("s-dbg", on_notice=_on_notice, debug_frames=True)
            await tracker.record_observed_frame("StartFrame")
            await tracker.record_observed_frame("StartFrame")
            await tracker.record_observed_frame("TranscriptionFrame")
            self.assertEqual(notices, ["[frame] StartFrame", "[frame] TranscriptionFrame"])

        asyncio.run(_scenario())

    def test_transcript_deduplication_and_text_only_warning(self) -> None:
        async def _scenario() -> None:
            turns: list[TranscriptTurn] = []
            notices: list[str] = []

            async def _on_transcript(turn: TranscriptTurn) -> None:
                turns.append(turn)

            async def _on_notice(msg: str) -> None:
                notices.append(msg)

            tracker = TranscriptAndAudioTracker(
                "s-2",
                on_transcript=_on_transcript,
                on_notice=_on_notice,
            )

            await tracker.record_user_transcript("Hello there")
            await tracker.record_user_transcript("Hello there")  # duplicate ignored
            self.assertEqual(len(turns), 1)
            self.assertEqual(turns[0].role, "user")

            await tracker.record_assistant_text("Hello! ")
            await tracker.record_assistant_text("How are you?")
            await tracker.flush_assistant_turn()

            self.assertEqual(len(turns), 2)
            self.assertEqual(turns[1].role, "assistant")
            self.assertEqual(turns[1].text, "Hello! How are you?")
            self.assertTrue(any("0 audio chunks" in n for n in notices))

        asyncio.run(_scenario())

    def test_wait_for_speech_end_waits_for_post_tool_goodbye_and_drain(self) -> None:
        async def _scenario() -> None:
            now = 0.0
            tracker = TranscriptAndAudioTracker("s-end", clock=lambda: now)
            await tracker.set_state(SessionState.LISTENING)

            finished = asyncio.Event()

            async def _waiter() -> None:
                await wait_for_tracker_speech_end(
                    tracker,
                    pre_speech_timeout_s=2.0,
                    drain_s=0.5,
                    silence_fallback_s=1.0,
                    max_wait_s=10.0,
                    poll_interval_s=0.01,
                )
                finished.set()

            task = asyncio.create_task(_waiter())
            await asyncio.sleep(0.03)
            # Tool fired before goodbye started; waiter should still be waiting.
            self.assertFalse(finished.is_set())

            # Assistant starts speaking its goodbye at t=0.4s.
            now = 0.4
            await tracker.record_output_audio(_make_pcm16(500))
            await asyncio.sleep(0.03)
            self.assertFalse(finished.is_set())

            # Still speaking at t=2.5s; must NOT cut off mid-sentence.
            now = 2.5
            await tracker.record_output_audio(_make_pcm16(500))
            await asyncio.sleep(0.03)
            self.assertFalse(finished.is_set())

            # Turn ends at t=2.6s, but playback drain (0.5s) hasn't elapsed yet.
            now = 2.6
            await tracker.flush_assistant_turn()
            await asyncio.sleep(0.03)
            self.assertFalse(finished.is_set())

            # Drain finishes at t=3.1s -> waiter exits cleanly.
            now = 3.1
            await asyncio.wait_for(task, timeout=1.0)
            self.assertTrue(finished.is_set())

        asyncio.run(_scenario())

    def test_wait_for_speech_end_handles_missing_turn_end_frame(self) -> None:
        async def _scenario() -> None:
            now = 0.0
            tracker = TranscriptAndAudioTracker("s-fallback", clock=lambda: now)
            await tracker.record_output_audio(_make_pcm16(500))  # RESPONDING at t=0.0

            task = asyncio.create_task(
                wait_for_tracker_speech_end(
                    tracker,
                    pre_speech_timeout_s=2.0,
                    drain_s=0.5,
                    silence_fallback_s=1.2,
                    max_wait_s=10.0,
                    poll_interval_s=0.01,
                )
            )
            await asyncio.sleep(0.03)
            self.assertFalse(task.done())

            # No TurnEndFrame ever arrives, but audio stopped 1.3s ago -> fallback exits.
            now = 1.3
            await asyncio.wait_for(task, timeout=1.0)

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()

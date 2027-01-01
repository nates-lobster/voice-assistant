"""Unit tests for transcript buffering, status transitions, and audio diagnostics."""

from __future__ import annotations

import asyncio
import json
import struct
import unittest

from care_assistant.assessments.registry import load_assessment_protocols
from care_assistant.assessments.tools import build_assessment_tools
from care_assistant.core.events import SessionState, TranscriptTurn
from care_assistant.display.web import WebBridgeState
from care_assistant.voice.observer import (
    TranscriptAndAudioTracker,
    _join_text_delta,
    clean_whisper_transcript,
    compute_pcm16_rms,
    pcm16_to_normalized_level,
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
                    # Stall recovery: PROCESSING must not be a dead end.
                    SessionState.LISTENING,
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
            # Streaming deltas emit live turns; the final flush emits one finalized turn.
            streaming_turns = [
                t for t in turns if t.metadata.get("streaming") and t.role == "assistant"
            ]
            self.assertEqual([t.text for t in streaming_turns], ["Hello!", "Hello! How are you?"])

            await tracker.flush_assistant_turn()
            final_turns = [t for t in turns if not t.metadata.get("streaming")]
            self.assertEqual(len(final_turns), 2)
            self.assertEqual(final_turns[0].role, "user")
            self.assertEqual(final_turns[1].role, "assistant")
            self.assertEqual(final_turns[1].text, "Hello! How are you?")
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

    def test_clean_whisper_transcript_strips_trailing_ghost_only(self) -> None:
        # A trailing ghost phrase is stripped from any message, including a message
        # that is *only* the ghost (it becomes empty and is dropped entirely).
        self.assertEqual(clean_whisper_transcript("I like tea. Thank you."), "I like tea.")
        self.assertEqual(clean_whisper_transcript("Thank you. Thank you."), "")
        self.assertEqual(clean_whisper_transcript("Thank you."), "")
        self.assertEqual(clean_whisper_transcript("thank you so much"), "")
        self.assertEqual(
            clean_whisper_transcript("Sounds lovely. Thanks for watching!"),
            "Sounds lovely.",
        )
        # Genuine sentences that merely contain the words are preserved.
        self.assertEqual(
            clean_whisper_transcript("Thank you for the soup, I really liked it."),
            "Thank you for the soup, I really liked it.",
        )
        self.assertEqual(clean_whisper_transcript("I like tea."), "I like tea.")
        self.assertEqual(clean_whisper_transcript("   "), "")

    def test_assistant_dedup_survives_response_started(self) -> None:
        async def _scenario() -> None:
            turns: list[TranscriptTurn] = []

            async def _on_transcript(turn: TranscriptTurn) -> None:
                turns.append(turn)

            tracker = TranscriptAndAudioTracker("s-dup", on_transcript=_on_transcript)
            await tracker.record_assistant_text("Hello, it is a sunny afternoon.")
            # Streaming delta emitted a live turn; flush emits the finalized turn.
            self.assertEqual(len(turns), 1)
            self.assertTrue(turns[0].metadata.get("streaming"))
            await tracker.flush_assistant_turn()
            # Simulates BotStartedSpeakingFrame hitting output_observer before assistant_agg fires.
            await tracker.record_response_started()
            await tracker.record_assistant_turn_final("Hello, it is a sunny afternoon.")

            self.assertEqual(len(turns), 2)
            self.assertEqual(turns[-1].text, "Hello, it is a sunny afternoon.")
            self.assertFalse(turns[-1].metadata.get("streaming"))

            # User transcript also strips trailing Whisper ghost phrase.
            await tracker.record_user_transcript("We had soup for lunch. Thank you.")
            self.assertEqual(len(turns), 3)
            self.assertEqual(turns[2].text, "We had soup for lunch.")

        asyncio.run(_scenario())

    def test_assistant_streaming_text_emits_live_turns_and_finalizes(self) -> None:
        async def _scenario() -> None:
            turns: list[TranscriptTurn] = []

            async def _on_transcript(turn: TranscriptTurn) -> None:
                turns.append(turn)

            tracker = TranscriptAndAudioTracker("s-stream", on_transcript=_on_transcript)

            # First delta arrives
            await tracker.record_assistant_text("I'm a")
            self.assertEqual(len(turns), 1)
            self.assertEqual(turns[0].text, "I'm a")
            self.assertTrue(turns[0].metadata.get("streaming"))

            # Next deltas arrive
            await tracker.record_assistant_text(" calm")
            self.assertEqual(len(turns), 2)
            self.assertEqual(turns[1].text, "I'm a calm")
            self.assertTrue(turns[1].metadata.get("streaming"))

            await tracker.record_assistant_text(" voice.")
            self.assertEqual(len(turns), 3)
            self.assertEqual(turns[2].text, "I'm a calm voice.")
            self.assertTrue(turns[2].metadata.get("streaming"))

            # Flush finalizes turn
            await tracker.flush_assistant_turn()
            self.assertEqual(len(turns), 4)
            self.assertEqual(turns[3].text, "I'm a calm voice.")
            self.assertFalse(turns[3].metadata.get("streaming"))

        asyncio.run(_scenario())

    def test_join_text_delta_restores_spaces_dropped_by_word_chunk_streams(self) -> None:
        # Gemini Live output transcription emits word-sized chunks that may omit the
        # leading space; joining them verbatim produced "I’macalmcompanion...".
        chunks = [
            "I’m", "a", "calm", "companion", "voice", "here", "to", "chat,", "share",
            "a", "story,", "or", "simply", "listen.", "I’m", "not", "a", "person,",
            "but", "a", "friendly", "program", "that’s", "designed", "to", "keep",
            "our", "conversations", "gentle", "and", "comforting.", "How", "can",
            "I", "make", "this", "evening", "a", "little", "brighter", "for", "you?",
        ]
        buffer = ""
        for chunk in chunks:
            buffer = _join_text_delta(buffer, chunk)
        self.assertEqual(
            buffer,
            "I’m a calm companion voice here to chat, share a story, or simply listen. "
            "I’m not a person, but a friendly program that’s designed to keep our "
            "conversations gentle and comforting. How can I make this evening a little "
            "brighter for you?",
        )

    def test_join_text_delta_preserves_existing_boundaries_punctuation_and_scripts(self) -> None:
        # Chunks that already carry their own leading space are joined verbatim.
        self.assertEqual(_join_text_delta("I", " am"), "I am")
        self.assertEqual(_join_text_delta("I am", " a calm"), "I am a calm")
        # Punctuation binds to the previous word; sentence punctuation opens a new space.
        self.assertEqual(_join_text_delta("chat,", "share"), "chat, share")
        self.assertEqual(_join_text_delta("listen.", "I’m"), "listen. I’m")
        # Contractions and decimals stay glued.
        self.assertEqual(_join_text_delta("I", "'"), "I'")
        self.assertEqual(_join_text_delta("I'", "m"), "I'm")
        self.assertEqual(_join_text_delta("3.", "5"), "3.5")
        # Hyphenated compounds stay glued.
        self.assertEqual(_join_text_delta("well-", "known"), "well-known")
        # CJK/Thai text is written without spaces and stays glued.
        self.assertEqual(_join_text_delta("今天", "天气"), "今天天气")
        # Token-level LLM streams opt out of space insertion.
        self.assertEqual(_join_text_delta("I", "'", insert_spaces=False), "I'")
        self.assertEqual(_join_text_delta("I'", "m", insert_spaces=False), "I'm")
        self.assertEqual(_join_text_delta("compan", "ion", insert_spaces=False), "companion")

    def test_record_assistant_text_streams_live_and_keeps_repeated_words(self) -> None:
        async def _scenario() -> None:
            turns: list[TranscriptTurn] = []

            async def _on_transcript(turn: TranscriptTurn) -> None:
                turns.append(turn)

            tracker = TranscriptAndAudioTracker("s-space", on_transcript=_on_transcript)
            # Word-sized chunks with no leading spaces (Gemini Live output transcription).
            for chunk in ["No", "no", "worries", "at", "all", "."]:
                await tracker.record_assistant_text(chunk)
            self.assertTrue(all(t.metadata.get("streaming") for t in turns))
            self.assertEqual(turns[-1].text, "No no worries at all.")

            await tracker.flush_assistant_turn()
            self.assertFalse(turns[-1].metadata.get("streaming"))
            self.assertEqual(turns[-1].text, "No no worries at all.")

            # Token-level LLM chunks pass insert_spaces=False and keep mid-word splits intact.
            tracker2 = TranscriptAndAudioTracker("s-token", on_transcript=_on_transcript)
            await tracker2.record_assistant_text(" I", insert_spaces=False)
            await tracker2.record_assistant_text(" am", insert_spaces=False)
            await tracker2.record_assistant_text(" here", insert_spaces=False)
            await tracker2.flush_assistant_turn()
            self.assertEqual(turns[-1].text, "I am here")

        asyncio.run(_scenario())

    def test_web_bridge_clears_recent_turns_on_new_session(self) -> None:
        bridge = WebBridgeState(app_name="test-app")
        bridge.append_turn(TranscriptTurn(session_id="sess-1", role="user", text="Hello", timestamp="2026-12-31T20:00:00Z"))
        self.assertEqual(len(bridge.snapshot()["recent_turns"]), 1)

        # Transitioning to new session ID clears turns
        bridge.update_status(SessionState.LISTENING, "listening", session_id="sess-2")
        self.assertEqual(len(bridge.snapshot()["recent_turns"]), 0)

        # In current session, append a turn
        bridge.append_turn(TranscriptTurn(session_id="sess-2", role="assistant", text="Hi there", timestamp="2026-12-31T20:01:00Z"))
        self.assertEqual(len(bridge.snapshot()["recent_turns"]), 1)

        # Ending session then waking into non-idle clears turns
        bridge.update_status(SessionState.ENDED, "done", session_id="sess-2")
        bridge.update_status(SessionState.CONNECTING, "waking", session_id="sess-2")
        self.assertEqual(len(bridge.snapshot()["recent_turns"]), 0)

    def test_tracker_reports_errors_to_the_voice_adapter(self) -> None:
        async def _scenario() -> None:
            seen: list[str] = []
            notices: list[str] = []

            async def _on_error(msg: str) -> None:
                seen.append(msg)

            async def _on_notice(msg: str) -> None:
                notices.append(msg)

            async def _noop_status(state: SessionState, message: str) -> None:
                del state, message

            tracker = TranscriptAndAudioTracker(
                "s-err",
                on_notice=_on_notice,
                on_error=_on_error,
                response_warn_s=5.0,
                clock=lambda: 0.0,
            )
            await tracker.report_error("tool call validation failed")
            self.assertEqual(len(seen), 1)
            self.assertIn("tool call validation failed", seen[0])
            self.assertTrue(any("Pipeline error" in n for n in notices))

            # A stall (PROCESSING with zero output for longer than response_warn_s)
            # must also reach the adapter so the speaker hears something.
            await tracker.set_state(SessionState.PROCESSING, "thinking")
            now = {"t": 0.0}
            stalled = TranscriptAndAudioTracker(
                "s-err2",
                on_status=_noop_status,  # type: ignore[arg-type]
                on_error=_on_error,
                response_warn_s=5.0,
                clock=lambda: now["t"],
            )
            await stalled.set_state(SessionState.PROCESSING, "thinking")
            now["t"] = 9.0
            await stalled.record_input_audio(_make_pcm16(10))
            self.assertTrue(any("No response" in m for m in seen))
            self.assertIs(stalled.current_state, SessionState.LISTENING)

        asyncio.run(_scenario())

    def test_web_bridge_resets_stuck_assessment_neutral_scene(self) -> None:
        bridge = WebBridgeState(app_name="test-app")
        bridge.set_scene("assessment_neutral", {"label": "Take your time", "weather": "62°F Sunny"})
        bridge.update_status(SessionState.ENDED, "done")
        snap = bridge.snapshot()
        self.assertEqual(snap["scene"], "idle")
        self.assertEqual(snap["scene_payload"].get("weather"), "62°F Sunny")

        bridge.set_scene("assessment_neutral", {"label": "Take your time", "weather": "62°F Sunny"})
        bridge.update_status(SessionState.CONNECTING, "waking")
        snap2 = bridge.snapshot()
        self.assertEqual(snap2["scene"], "active")
        self.assertEqual(snap2["scene_payload"].get("weather"), "62°F Sunny")

    def test_read_phase_words_timed_and_scene_clear_on_completion(self) -> None:
        class _FakeMemory:
            def start_assessment_run(self, **_kwargs) -> None:  # type: ignore[no-untyped-def]
                pass

            def update_assessment_run_phase(self, **_kwargs) -> None:  # type: ignore[no-untyped-def]
                pass

            def finish_assessment_run(self, **_kwargs) -> None:  # type: ignore[no-untyped-def]
                pass

        async def _scenario() -> None:
            from pathlib import Path

            protocols = load_assessment_protocols(Path("assessments"))
            spoken: list[tuple[list[str], float]] = []
            scenes: list[tuple[str, dict]] = []

            async def _speak_timed(words: list[str], gap_s: float) -> None:
                spoken.append((list(words), gap_s))

            async def _on_scene(scene: str, payload: dict) -> None:
                scenes.append((scene, dict(payload)))

            tools = {
                spec.name: spec
                for spec in build_assessment_tools(
                    protocols,
                    _FakeMemory(),  # type: ignore[arg-type]
                    get_active_session_id=lambda: "sess-cvlt",
                    get_session_turns=lambda: [],
                    on_phase_display=_on_scene,
                    speak_timed_sequence=_speak_timed,
                )
            }
            self.assertIn("read_phase_words_timed", tools)
            start = await tools["start_assessment_run"].handler({"protocol_id": "cvlt_style_v1"})
            self.assertTrue(start["started"])
            run_id = start["run_id"]
            self.assertEqual(scenes[-1][0], "assessment_neutral")

            read_res = await tools["read_phase_words_timed"].handler({"run_id": run_id, "gap_s": 1.2})
            self.assertTrue(read_res["spoken"])
            # The introduction is always spoken first, then the word list: a model that
            # calls this tool immediately can never skip the instructions.
            self.assertEqual(len(spoken), 2)
            self.assertEqual(spoken[0][1], 0.6)
            self.assertEqual(spoken[1][1], 1.2)
            self.assertGreater(len(spoken[1][0]), 0)

            # Advance through remaining phases of story_retell_exercise_v1 to verify display resets.
            story_start = await tools["start_assessment_run"].handler(
                {"protocol_id": "story_retell_exercise_v1"}
            )
            story_run_id = story_start["run_id"]
            for _ in range(10):
                adv = await tools["advance_assessment_phase"].handler({"run_id": story_run_id})
                if adv.get("all_phases_complete"):
                    break
            self.assertEqual(scenes[-1][0], "active")

        asyncio.run(_scenario())

    def test_audio_level_normalization_throttle_and_resets(self) -> None:
        self.assertEqual(pcm16_to_normalized_level(b""), 0.0)
        self.assertEqual(pcm16_to_normalized_level(_make_pcm16(50)), 0.0)
        mid = pcm16_to_normalized_level(_make_pcm16(1500))
        loud = pcm16_to_normalized_level(_make_pcm16(4500))
        self.assertGreater(mid, 0.2)
        self.assertGreater(loud, mid)
        self.assertLessEqual(loud, 1.0)

        async def _scenario() -> None:
            now = 0.0
            levels: list[float] = []

            async def _on_level(val: float) -> None:
                levels.append(val)

            tracker = TranscriptAndAudioTracker(
                "s-wave",
                on_audio_level=_on_level,
                audio_level_interval_s=0.04,
                clock=lambda: now,
            )
            await tracker.record_output_audio(_make_pcm16(1600))
            self.assertEqual(len(levels), 1)
            self.assertGreater(levels[0], 0.0)

            # Throttled within 0.04s window.
            now = 0.02
            await tracker.record_output_audio(_make_pcm16(2400))
            self.assertEqual(len(levels), 1)

            # Emits again once interval elapses.
            now = 0.05
            await tracker.record_output_audio(_make_pcm16(2400))
            self.assertEqual(len(levels), 2)

            # Flushing assistant turn returns to LISTENING and zeroes audio level.
            await tracker.flush_assistant_turn()
            self.assertEqual(levels[-1], 0.0)
            self.assertEqual(tracker.current_audio_level, 0.0)

            # Changing away from RESPONDING also forces 0.0 level.
            now = 0.20
            await tracker.record_output_audio(_make_pcm16(2000))
            self.assertGreater(tracker.current_audio_level, 0.0)
            await tracker.set_state(SessionState.PAUSED, "paused")
            self.assertEqual(tracker.current_audio_level, 0.0)
            self.assertEqual(levels[-1], 0.0)

        asyncio.run(_scenario())

    def test_no_processing_overlap_while_talking_or_draining(self) -> None:
        async def _scenario() -> None:
            now = 0.0
            states: list[SessionState] = []

            async def _on_status(state: SessionState, _msg: str) -> None:
                states.append(state)

            tracker = TranscriptAndAudioTracker("s-sync", on_status=_on_status, clock=lambda: now)
            await tracker.set_state(SessionState.LISTENING)

            # Spoken turn -> RESPONDING; LLMFullResponseStartFrame (is_speaking=False) must NOT revert to PROCESSING.
            now = 1.0
            await tracker.record_output_audio(_make_pcm16(800))
            await tracker.record_response_started(is_speaking=False)
            self.assertEqual(tracker.current_state, SessionState.RESPONDING)

            # Partial flush before BotStoppedSpeakingFrame still blocks immediate LISTENING -> PROCESSING flap within 0.35s.
            now = 1.1
            await tracker.flush_assistant_turn(return_to_listening=True)
            await tracker.record_user_transcript("Okay sure")
            self.assertEqual(tracker.current_state, SessionState.LISTENING)

            # After cooldown (>0.35s), a real BotStartedSpeakingFrame jumps cleanly to RESPONDING without PROCESSING.
            now = 1.6
            await tracker.record_response_started(is_speaking=True)
            self.assertEqual(tracker.current_state, SessionState.RESPONDING)
            self.assertNotIn(SessionState.PROCESSING, states)

        asyncio.run(_scenario())

    def test_web_bridge_audio_level_gates_non_responding_states(self) -> None:
        bridge = WebBridgeState(app_name="test-app")
        bridge.set_audio_level(0.75)
        self.assertEqual(bridge.snapshot()["audio_level"], 0.0)

        bridge.update_status(SessionState.RESPONDING, "Speaking")
        bridge.set_audio_level(0.64)
        self.assertEqual(bridge.snapshot()["audio_level"], 0.64)

        bridge.update_status(SessionState.PROCESSING, "Thinking")
        self.assertEqual(bridge.snapshot()["audio_level"], 0.0)

        bridge.update_status(SessionState.LISTENING, "Listening")
        self.assertEqual(bridge.snapshot()["audio_level"], 0.0)

    def test_user_speech_chunks_stream_into_one_turn_and_finalize_once(self) -> None:
        async def _scenario() -> None:
            turns: list[TranscriptTurn] = []

            async def _on_transcript(turn: TranscriptTurn) -> None:
                turns.append(turn)

            tracker = TranscriptAndAudioTracker("s-user-stream", on_transcript=_on_transcript)
            # Gemini Live sends user speech word by word, with no leading spaces.
            for chunk in ["Hi", "how", "are", "you"]:
                await tracker.record_user_transcript(chunk)
            self.assertEqual([t.text for t in turns], ["Hi", "Hi how", "Hi how are", "Hi how are you"])
            self.assertTrue(all(t.metadata.get("streaming") for t in turns))
            # Every chunk belongs to the same dialog turn, so the UI merges them.
            self.assertEqual(len({t.metadata.get("turn_id") for t in turns}), 1)

            # The assistant starts responding -> the user turn is finalized once.
            await tracker.record_assistant_text("I am well")
            finalized_user = [t for t in turns if t.role == "user" and not t.metadata.get("streaming")]
            self.assertEqual([t.text for t in finalized_user], ["Hi how are you"])
            self.assertEqual(finalized_user[0].metadata.get("turn_id"), turns[0].metadata.get("turn_id"))

        asyncio.run(_scenario())

    def test_user_turn_that_is_only_thank_you_is_dropped_entirely(self) -> None:
        async def _scenario() -> None:
            turns: list[TranscriptTurn] = []

            async def _on_transcript(turn: TranscriptTurn) -> None:
                turns.append(turn)

            tracker = TranscriptAndAudioTracker("s-thanks", on_transcript=_on_transcript)
            await tracker.record_user_transcript("Thank you.")
            await tracker.flush_user_turn()
            self.assertEqual(turns, [])

            # A real sentence with a trailing ghost keeps the sentence and drops the ghost.
            await tracker.record_user_transcript("I like tea. Thank you.")
            self.assertEqual(turns[-1].text, "I like tea.")
            self.assertTrue(turns[-1].metadata.get("streaming"))
            await tracker.flush_user_turn()
            self.assertEqual(turns[-1].text, "I like tea.")
            self.assertFalse(turns[-1].metadata.get("streaming"))

        asyncio.run(_scenario())

    def test_web_bridge_status_event_carries_dialog_and_ended_clears_it(self) -> None:
        bridge = WebBridgeState(app_name="test-app")
        bridge.append_turn(
            TranscriptTurn(session_id="sess-1", role="assistant", text="Hi", timestamp="2026-12-31T20:00:00Z")
        )
        sub = bridge.subscribe()
        bridge.update_status(SessionState.RESPONDING, "Speaking", session_id="sess-1")
        # Clients get the dialog with the status event, so they never render stale rows.
        event = ""
        while True:
            raw = sub.get_nowait()
            if raw.startswith("event: status"):
                event = raw
                break
        payload = json.loads(event.split("data: ", 1)[1])
        self.assertEqual([t["text"] for t in payload["recent_turns"]], ["Hi"])
        bridge.unsubscribe(sub)

        bridge.update_status(SessionState.ENDED, "Ended", session_id="sess-1")
        self.assertEqual(bridge.snapshot()["recent_turns"], [])

    def test_web_bridge_merges_by_turn_id_and_keeps_separate_turns_apart(self) -> None:
        bridge = WebBridgeState(app_name="test-app")
        for chunk in ["Hi", "Hi how", "Hi how are you"]:
            bridge.append_turn(
                TranscriptTurn(
                    session_id="sess-1",
                    role="user",
                    text=chunk,
                    timestamp="2026-12-31T20:00:00Z",
                    metadata={"streaming": True, "turn_id": "user-1"},
                )
            )
        bridge.append_turn(
            TranscriptTurn(
                session_id="sess-1",
                role="user",
                text="Hi how are you",
                timestamp="2026-12-31T20:00:01Z",
                metadata={"streaming": False, "turn_id": "user-1"},
            )
        )
        # A new utterance with a fresh turn id starts a new row instead of merging.
        bridge.append_turn(
            TranscriptTurn(
                session_id="sess-1",
                role="user",
                text="Yes",
                timestamp="2026-12-31T20:00:05Z",
                metadata={"streaming": True, "turn_id": "user-2"},
            )
        )
        rows = bridge.snapshot()["recent_turns"]
        self.assertEqual([r["text"] for r in rows], ["Hi how are you", "Yes"])
        self.assertFalse(rows[0]["streaming"])
        self.assertTrue(rows[1]["streaming"])


if __name__ == "__main__":
    unittest.main()

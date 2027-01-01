"""Context-trimming and media-mute tests.

Two behaviors:

* Assessment runs reset the LLM conversation at every phase and keep a compact
  "log of what happened" note instead of a growing verbatim transcript. That is the
  fix for ``Failed to parse tool call arguments as JSON`` on long CVLT runs.
* While media (video / music) is on screen the microphone is muted, otherwise the mic
  hears the video, turn detection fires, and the model answers the TV.
"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from typing import Any

from care_assistant.assessments.tools import build_assessment_tools
from care_assistant.core.events import SessionState
from care_assistant.core.orchestrator import SessionOrchestrator
from care_assistant.display.web import WebDisplayAdapter
from care_assistant.memory.sqlite_store import SQLiteMemoryStore
from care_assistant.voice.pipecat_cascaded import PipecatCascadedAdapter


class _ContextLike:
    def __init__(self, messages: list[dict[str, Any]]) -> None:
        self.messages = messages


def _adapter_with_context(messages: list[dict[str, Any]]) -> PipecatCascadedAdapter:
    adapter = PipecatCascadedAdapter.__new__(PipecatCascadedAdapter)
    adapter._context = _ContextLike(messages)
    adapter._media_playing = False
    adapter._paused = False
    adapter._timed_sequence_active = False
    adapter._stopping = False
    adapter._audio_gate = None
    adapter._tracker = None
    adapter._session_id = "sess-test"
    return adapter


class _RecordingVoice:
    def __init__(self, calls: list[str] | None = None) -> None:
        self.calls = calls if calls is not None else []

    async def start(self, session_id: str, system_prompt: str, tools=()) -> None:  # type: ignore[no-untyped-def]
        self.calls.append("start")

    async def set_paused(self, paused: bool) -> None:
        self.calls.append(f"pause:{paused}")

    async def stop(self) -> None:
        self.calls.append("stop")

    async def speak_timed_sequence(self, words, gap_s: float = 1.0) -> None:  # type: ignore[no-untyped-def]
        pass

    def set_media_playing(self, playing: bool) -> None:
        self.calls.append(f"media:{playing}")


class _RecordingTrigger:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def start(self, emit) -> None:  # type: ignore[no-untyped-def]
        pass

    async def pause(self) -> None:
        self.calls.append("pause")

    async def resume(self) -> None:
        self.calls.append("resume")

    async def stop(self) -> None:
        pass


class _RecordingDisplay:
    def __init__(self) -> None:
        self.scenes: list[str] = []
        self._scene_listeners: list[Any] = []

    def add_scene_listener(self, callback) -> None:  # type: ignore[no-untyped-def]
        self._scene_listeners.append(callback)

    async def show_status(self, state: SessionState, message: str = "") -> None:
        pass

    async def show_transcript(self, turn) -> None:  # type: ignore[no-untyped-def]
        pass

    async def show_notice(self, message: str) -> None:
        pass

    async def show_scene(self, scene: str, payload: dict[str, Any] | None = None) -> None:
        self.scenes.append(scene)
        for listener in list(self._scene_listeners):
            listener(scene, dict(payload or {}))


class ContextTrimTests(unittest.TestCase):
    def tearDown(self) -> None:
        # _GATE is process-global; leave it open so later test modules are not blocked.
        from care_assistant.assessments.tools import release_assessment_gate

        release_assessment_gate()

    def test_reset_keeps_system_prompt_and_note_only(self) -> None:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": "persona"},
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
            {"role": "user", "content": "let me tell you a long story"},
            {"role": "assistant", "content": "ok"},
        ]
        adapter = _adapter_with_context(messages)

        async def _scenario() -> None:
            await adapter.reset_conversation_context("Assessment run started, phase 1 of 4.")

        asyncio.run(_scenario())
        roles = [m["role"] for m in messages]
        self.assertEqual(roles, ["system", "system"])
        self.assertEqual(messages[0]["content"], "persona")
        self.assertIn("phase 1 of 4", messages[1]["content"])

    def test_reset_without_note_keeps_only_system_prompt(self) -> None:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": "persona"},
            {"role": "user", "content": "hello"},
        ]
        adapter = _adapter_with_context(messages)
        asyncio.run(adapter.reset_conversation_context(""))
        self.assertEqual(len(messages), 1)

    def test_trim_condenses_old_turns_into_one_recap_message(self) -> None:
        body = [{"role": "user", "content": f"turn {i}"} for i in range(30)]
        messages = [{"role": "system", "content": "persona"}, *body]
        adapter = _adapter_with_context(messages)

        async def _scenario() -> None:
            dropped = await adapter.trim_conversation_context(keep_turns=6)
            self.assertEqual(dropped, 24)
            self.assertEqual(len(messages), 2 + 6)
            self.assertEqual(messages[0]["content"], "persona")
            self.assertEqual(messages[1]["role"], "system")
            self.assertIn("condensed log", messages[1]["content"])
            self.assertEqual([m["content"] for m in messages[2:]], [f"turn {i}" for i in range(24, 30)])

        asyncio.run(_scenario())

    def test_trim_is_noop_when_context_already_short(self) -> None:
        messages = [{"role": "system", "content": "p"}, {"role": "user", "content": "hi"}]
        adapter = _adapter_with_context(messages)
        self.assertEqual(asyncio.run(adapter.trim_conversation_context(keep_turns=12)), 0)
        self.assertEqual(len(messages), 2)

    def test_reset_without_context_is_a_noop(self) -> None:
        adapter = PipecatCascadedAdapter.__new__(PipecatCascadedAdapter)
        adapter._context = None
        asyncio.run(adapter.reset_conversation_context("note"))

    def test_assessment_phase_advance_resets_context_with_a_phase_log(self) -> None:
        reset_notes: list[str] = []
        display: list[tuple[str, dict[str, Any]]] = []
        with tempfile.TemporaryDirectory() as tmp:
            memory = SQLiteMemoryStore(Path(tmp) / "assistant.db")
            memory.initialize()
            memory.start_session("sess-1", "terminal", "mock")
            _run_assessment_reset_case(reset_notes, display, memory)


def _release_gate() -> None:
    from care_assistant.assessments.tools import release_assessment_gate

    release_assessment_gate()


def _run_assessment_reset_case(reset_notes, display, memory) -> None:  # type: ignore[no-untyped-def]
    async def _on_reset(note: str) -> None:
        reset_notes.append(note)

    tools = {
        spec.name: spec
        for spec in build_assessment_tools(
            _protocols(),
            memory,
            get_active_session_id=lambda: "sess-1",
            get_session_turns=lambda: [],
            on_phase_display=lambda scene, payload: _capture(display, scene, payload),
            speak_timed_sequence=None,
            speak_word_list=None,
            set_assessment_hold=lambda enabled: None,
            on_context_reset=_on_reset,
        )
    }

    async def _scenario() -> None:
        start = await tools["start_assessment_run"].handler(
            {"protocol_id": "story_retell_exercise_v1"}
        )
        assert start["started"], start
        assert len(reset_notes) == 1, reset_notes
        # The tablet's Done button: release the speaker gate before advancing.
        _release_gate()
        assert "story_retell_exercise_v1" in reset_notes[0], reset_notes[0]
        assert "phase 1 of 3" in reset_notes[0], reset_notes[0]

        advanced = await tools["advance_assessment_phase"].handler(
            {"run_id": start["run_id"]}
        )
        assert advanced["advanced"], advanced
        assert len(reset_notes) == 2, reset_notes
        assert "phase 2 of 3" in reset_notes[-1], reset_notes[-1]
        assert "story_share" in reset_notes[-1], reset_notes[-1]

    asyncio.run(_scenario())


class MediaMuteTests(unittest.TestCase):
    def _orchestrator(self) -> tuple[SessionOrchestrator, _RecordingVoice]:
        voice = _RecordingVoice()
        orch = SessionOrchestrator(
            settings=_settings(),
            memory=None,
            voice=voice,
            display=_RecordingDisplay(),
            trigger=_RecordingTrigger(),
        )
        return orch, voice

    def test_media_scene_mutes_microphone_and_scene_change_unmutes(self) -> None:
        orch, voice = self._orchestrator()

        async def _scenario() -> None:
            await orch.handle_client_action({"type": "media_playing", "playing": True})
            await orch.handle_client_action({"type": "media_playing", "playing": True})
            await orch.handle_client_action({"type": "media_playing", "playing": False})

        asyncio.run(_scenario())
        self.assertEqual(voice.calls, ["media:True", "media:False"])

    def test_media_playing_action_requires_a_boolean(self) -> None:
        orch, voice = self._orchestrator()
        asyncio.run(orch.handle_client_action({"type": "media_playing"}))
        self.assertEqual(voice.calls, [])

    def test_web_display_notifies_scene_listener_on_video_scene(self) -> None:
        seen: list[tuple[str, dict[str, Any]]] = []
        display = WebDisplayAdapter(host="127.0.0.1", port=0, app_name="test")
        display.add_scene_listener(lambda scene, payload: seen.append((scene, payload)))

        async def _scenario() -> None:
            await display.show_scene("video", {"video": {"selected_id": "v1"}})
            await display.show_scene("active", {})

        asyncio.run(_scenario())
        self.assertEqual([s for s, _ in seen], ["video", "active"])
        self.assertIn("video", seen[0][1])

    def test_adapter_mute_is_idempotent_and_resume_clears_it(self) -> None:
        adapter = _adapter_with_context([])
        adapter.set_media_playing(True)
        adapter.set_media_playing(True)
        self.assertTrue(adapter._media_playing)
        asyncio.run(adapter.set_paused(False))
        self.assertFalse(adapter._media_playing)

    def test_media_playing_blocks_input_audio_gate(self) -> None:
        adapter = _adapter_with_context([])
        adapter.set_media_playing(True)
        gate = _build_gate(adapter)
        self.assertTrue(gate)

    def test_orchestrator_mutes_when_a_media_scene_is_shown(self) -> None:
        orch, voice = self._orchestrator()

        async def _scenario() -> None:
            await orch.display.show_scene("media", {"media": {"playing": True}})
            await orch.display.show_scene("active", {})

        asyncio.run(_scenario())
        self.assertEqual(voice.calls, ["media:True", "media:False"])


def _build_gate(adapter: Any) -> Any:
    """Rebuild the same ``is_paused`` predicate the pipeline uses for the input gate."""
    return bool(
        adapter._paused
        or adapter._timed_sequence_active
        or adapter._media_playing
        or adapter._stopping
    )


async def _capture(
    sink: list[tuple[str, dict[str, Any]]], scene: str, payload: dict[str, Any]
) -> None:
    sink.append((scene, dict(payload)))


def _settings() -> Any:
    from care_assistant.core.config import load_settings

    return load_settings()


def _protocols() -> dict[str, Any]:
    from care_assistant.assessments.registry import load_assessment_protocols

    return load_assessment_protocols("assessments")


if __name__ == "__main__":
    unittest.main()
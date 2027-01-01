# Agent Handoff Log

> **Append-only.** Always add newest entries at the **bottom** of this file.
> Read `PLAN.md` and the latest entries here before starting any task.

## Entry Template

```markdown
### YYYY-MM-DDTHH:MM±TZ — <Agent A | Agent B> — <short summary>
- **Branch:** `agent-a/...` or `agent-b/...`
- **Files touched:**
  - `path/to/file`
- **What changed:**
  - Concise bullet summary
- **Interface / `.env` / SQLite schema changes:**
  - None (or exact details)
- **Errors / blockers / open questions:**
  - None (or exact issue)
- **Recommended next step:**
  - Single clear action for the next agent
```

---

### 2026-12-19T19:41-08:00 — Agent B (Architect) — Phase 0 foundation initialized
- **Branch:** `main` (initial foundation commit in workspace)
- **Files touched:**
  - `PLAN.md`, `HANDOFF_LOG.md`, `README.md`
  - `pyproject.toml`, `.env.example`, `.gitignore`
  - `metadata.json`, `index.html` (synced neutral `Care Assistant` placeholder metadata)
  - `prompts/persona.md`, `prompts/safety_rules.md`, `prompts/cognitive_checkin.md`
  - `care_assistant/` package stubs (`core/`, `voice/`, `triggers/`, `display/`, `memory/`, `analysis/`, `tools/`)
  - `scripts/README.md`, `tests/README.md`, `tests/test_contracts.py`
- **What changed:**
  - Established decoupled naming via `APP_NAME` (`care-assistant` default) with zero hardcoded brand names across modules or prompts.
  - Defined strict modular Protocol boundaries so the standalone core voice loop can run with all optional flags disabled.
  - Externalized persona, non-diagnostic safety rules, and cognitive check-in script into plain Markdown files under `prompts/`.
  - Preserved existing React/Vite template files untouched in repo root.
  - Documented Python 3.10+ / `uv` setup, optional extras (`voice`, `analysis`, `rpi`, `dev`), and planned SQLite WAL schema contract.
- **Interface / `.env` / SQLite schema changes:**
  - Initialized `.env.example` with `APP_NAME`, `GOOGLE_API_KEY`, `GEMINI_LIVE_MODEL`, `GEMINI_LIVE_VOICE`, `SILENCE_TIMEOUT_MS`, `ALLOW_BARGE_IN`, `AUDIO_INPUT_SAMPLE_RATE`, `AUDIO_OUTPUT_SAMPLE_RATE`, `INPUT_DEVICE_INDEX`, `OUTPUT_DEVICE_INDEX`, `PROMPTS_DIR`, `SQLITE_DB_PATH`, feature flags (`ENABLE_MEMORY`, `ENABLE_TRIGGERS`, `ENABLE_CHECKINS`, `ENABLE_WEB_SEARCH`, `ENABLE_POST_SESSION_ANALYSIS`, `ENABLE_DISPLAY_ADAPTER`), and `POST_SESSION_*` placeholders.
  - Defined initial Protocol contracts in `care_assistant/*` and planned SQLite schema in `PLAN.md` (no database file created yet).
- **Errors / blockers / open questions:**
  - Verify exact `GEMINI_LIVE_MODEL` string supported by the installed `pipecat-ai[google]` version and user API key tier before running live audio in Phase 1 (keep configurable via `.env`, never hardcoded).
  - Verify PortAudio installation on both Arch Linux dev machine and Raspberry Pi 4B target when installing `uv sync --extra voice`.
- **Recommended next step:**
  - **Agent A** creates branch `agent-a/phase1-core-voice` and begins Phase 1: implement `load_settings()` in `care_assistant/core/config.py`, `load_system_prompt()` in `care_assistant/core/prompts.py`, `scripts/list_audio_devices.py`, and the terminal trigger/display adapters before wiring Pipecat + Gemini Live.

---

### 2026-12-19T19:46-08:00 — Agent B (Architect) — Phase 1 core voice loop + AGENTS.md
- **Branch:** `main` (repo not yet pushed/synced with external agents)
- **Files touched:**
  - `AGENTS.md` (new onboarding guide for connecting new agents)
  - `care_assistant/core/config.py`, `care_assistant/core/prompts.py`, `care_assistant/core/orchestrator.py`, `care_assistant/core/entrypoint.py`
  - `care_assistant/triggers/terminal.py`
  - `care_assistant/display/terminal.py`
  - `care_assistant/voice/pipecat_gemini.py`, `care_assistant/voice/mock.py`
  - `scripts/list_audio_devices.py`
  - `tests/test_phase1.py`
  - `PLAN.md`, `README.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Added `AGENTS.md` so any new agent can onboard by reading `AGENTS.md` -> `PLAN.md` -> `HANDOFF_LOG.md`.
  - Implemented `.env` settings loader with validation, `GOOGLE_API_KEY` -> `GEMINI_API_KEY` fallback, and redacted summary helper (works with `python-dotenv` or stdlib fallback).
  - Implemented Markdown prompt loader (`persona.md`, `safety_rules.md`, optional `cognitive_checkin.md`).
  - Implemented `SessionOrchestrator` coordinating triggers, display, live voice, optional memory, and post-session analysis strictly after voice teardown.
  - Implemented non-blocking `TerminalTriggerAdapter` (`start`/`pause`/`resume`/`end`/`quit`/`help`), `TerminalDisplayAdapter`, `NoOpDisplayAdapter`, `MockVoiceSessionAdapter`, and `PipecatGeminiLiveAdapter` (lazy-imported Pipecat single-stream speech-to-speech pipeline with pause gate and side-channel transcript forwarding).
  - Implemented CLI entrypoint supporting `--check`, `--dry-run`, `--auto-start`, and standalone live mode.
  - Added `scripts/list_audio_devices.py` and stdlib-runnable `tests/test_phase1.py`.
- **Interface / `.env` / SQLite schema changes:**
  - No `.env` keys or SQLite schema changes.
  - Added concrete implementations matching the existing Protocols; added `SessionOrchestrator`, `MockVoiceSessionAdapter`, `PipecatGeminiLiveAdapter`, `TerminalTriggerAdapter`, `TerminalDisplayAdapter`, `NoOpDisplayAdapter`, `ConfigError`, and `PromptLoadError`.
- **Errors / blockers / open questions:**
  - Live microphone/speaker + Gemini Live API connection has **not** been tested in this sandbox (no audio hardware, no `pipecat-ai` installed, no API key). Verify constructor compatibility against the exact installed `pipecat-ai[google]` version on Arch Linux.
  - Repo has not yet been pushed to GitHub or shared with Agent A.
- **Recommended next step:**
  - Push current changes to GitHub so the repo is synced. On Arch Linux, run `uv sync --extra voice --extra dev`, `uv run python scripts/list_audio_devices.py`, and smoke-test `uv run care-assistant --check`, `--dry-run`, and live mode. Next build milestone is **Phase 2** (SQLite memory store, synthetic seed script, read-only live fact tools, and `log_cognitive_checkin`).

---

### 2026-12-21T16:23-08:00 — Agent B (Architect) — Phase 2 SQLite memory, read-only live tools & synthetic seed
- **Branch:** `main` (ready to push to GitHub)
- **Files touched:**
  - `care_assistant/memory/base.py` (added `list_transcript_turns`, `list_cognitive_checkins` read helpers)
  - `care_assistant/memory/sqlite_store.py` (new single-file WAL SQLite repository with `schema_meta`)
  - `care_assistant/memory/tools.py` (new provider-agnostic `LiveToolSpec` & `build_memory_tools`)
  - `care_assistant/core/orchestrator.py` (added `set_tools()`, forwarded stored check-ins to post-session analyzer)
  - `care_assistant/core/entrypoint.py` (auto-wires `SQLiteMemoryStore` + live tools when `ENABLE_MEMORY=true`; `--check` reports DB status)
  - `care_assistant/voice/pipecat_gemini.py` (adapts `LiveToolSpec` to Pipecat `ToolsSchema`/`FunctionSchema` and registers async callbacks)
  - `scripts/seed_synthetic_data.py` (idempotent synthetic-only seed script)
  - `tests/test_phase2.py`
  - `PLAN.md`, `README.md`, `AGENTS.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Implemented built-in `sqlite3` persistence with WAL mode, foreign keys, parameterized queries, and idempotent schema initialization (`schema_version=1`).
  - Exposed strictly read-only `get_patient_fact` and `list_patient_facts` tools (zero mutation tools) plus optional append-only `log_cognitive_checkin` when `ENABLE_CHECKINS=true`.
  - Wired side-channel transcript persistence and post-session check-in forwarding in `SessionOrchestrator`.
  - Kept standalone voice loop completely untouched when `ENABLE_MEMORY=false`.
- **Interface / `.env` / SQLite schema changes:**
  - Added `schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)` table alongside the 5 planned tables from `PLAN.md`.
  - Added `list_transcript_turns(session_id)` and `list_cognitive_checkins(session_id)` to `MemoryStore`.
  - No `.env` key changes.
- **Errors / blockers / open questions:**
  - Live end-to-end voice + tool call execution still needs verification on Arch Linux with PortAudio, `pipecat-ai[google,local]`, and a real API key in `.env`.
- **Recommended next step:**
  - Push to GitHub to sync, run live audio + tool call smoke test on Arch Linux (`seed_synthetic_data.py` + `ENABLE_MEMORY=true`), then proceed to **Phase 3** (optional post-session async reasoning hook, e.g., Claude Haiku 5.5) or **Phase 4** (Raspberry Pi 4B + sensor trigger adapter).

---

### 2026-12-21T16:35-08:00 — Agent B (Architect) — Live terminal transcription observer, audio diagnostics & wakeword plan
- **Branch:** `main` (ready to push/pull on Arch Linux for live retest)
- **Files touched:**
  - `care_assistant/voice/observer.py` (new stdlib-only `TranscriptAndAudioTracker` + `compute_pcm16_rms`)
  - `care_assistant/voice/pipecat_gemini.py` (added output frame observer for transcriptions/audio/errors, mic RMS tap in pause gate, explicit `PipelineParams` sample rates, preserved `modalities`/`vad` on Settings fallback, teardown audio summary)
  - `care_assistant/core/entrypoint.py` (wired `on_notice=display.show_notice` into `PipecatGeminiLiveAdapter`)
  - `scripts/list_audio_devices.py` (added default device markers, 16kHz/24kHz format support probes, and `--play-test` 0.5s 440 Hz tone)
  - `tests/test_voice_observer.py`
  - `PLAN.md` (added Phase 4A offline wakeword architecture plan & checklist)
  - `AGENTS.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Live transcriptions now capture Pipecat pipeline frames (`TranscriptionFrame`, `TTSTextFrame`/`LLMTextFrame`/`TextFrame`, `LLMFullResponseEndFrame`/`BotStoppedSpeakingFrame`) directly rather than relying solely on optional `on_input_transcription` / `on_output_transcription` service events.
  - Added low-noise, one-time `[NOTICE]` diagnostics showing: mic active + RMS speech detection, model audio chunk arrival (`sample_rate`, `channels`, bytes/chunk), text-only zero-audio warnings, `ErrorFrame` forwarding, and end-of-session audio summary.
  - Added `Phase 4A — Optional Offline Wakeword Mechanism` to `PLAN.md` with mic ownership handoff rules (`pause` before live session, `resume` after teardown).
- **Interface / `.env` / SQLite schema changes:**
  - Added optional `on_notice` callback parameter to `PipecatGeminiLiveAdapter.__init__`.
  - No `.env` or SQLite schema changes yet (wakeword env flags are planned only in `PLAN.md`).
- **Errors / blockers / open questions:**
  - Root cause of silent audio output on Arch Linux is not yet confirmed from device logs; run `list_audio_devices.py --play-test` and a live session with the new diagnostics to distinguish speaker/PipeWire routing vs. model returning 0 audio chunks.
- **Recommended next step:**
  - Pull these updates onto Arch Linux, run `uv run python scripts/list_audio_devices.py --play-test`, then test `uv run care-assistant` and share the `[NOTICE]` / transcript lines if audio is still silent.

---

### 2026-12-21T16:42-08:00 — Agent B (Architect) — Live model status states + `--greet` & `--debug-frames` diagnostics
- **Branch:** `main` (ready to pull onto Arch Linux to diagnose `out_chunks=0`)
- **Files touched:**
  - `care_assistant/core/events.py` (added `CONNECTING`, `HEARING`, `PROCESSING` to `SessionState`)
  - `care_assistant/voice/observer.py` (debounced live state transitions, 8s no-response notice, unique `--debug-frames` tracking)
  - `care_assistant/voice/pipecat_gemini.py` (wired `on_status`, `greet_on_start`, `debug_frames`, response start/end frame detection, richer startup INFO log)
  - `care_assistant/core/entrypoint.py` (added `--greet` and `--debug-frames` CLI flags)
  - `tests/test_voice_observer.py`
  - `HANDOFF_LOG.md`
- **What changed:**
  - Added clear, debounced terminal state transitions (`CONNECTING` -> `LISTENING` -> `HEARING` -> `PROCESSING` -> `RESPONDING` -> `LISTENING`) that work even when Gemini Live uses server-side VAD and emits no `UserStartedSpeakingFrame`/`UserStoppedSpeakingFrame`.
  - Added `--greet` to queue a spoken test prompt 1.5s after connection so Arch Linux debugging can immediately bisect output playback vs. mic-to-VAD turn detection.
  - Added `--debug-frames` to print each unique frame class name emitted after `GeminiLiveLLMService` once.
- **Interface / `.env` / SQLite schema changes:**
  - Expanded `SessionState` enum with `CONNECTING`, `HEARING`, `PROCESSING`.
  - Added optional `on_status`, `greet_on_start`, `debug_frames` kwargs to `PipecatGeminiLiveAdapter.__init__`.
  - No `.env` or SQLite schema changes.
- **Errors / blockers / open questions:**
  - User's Arch Linux log showed `mic_chunks=904 (peak_rms=1876)` and `Connected to Gemini service`, but `out_chunks=0 (0 B)` and no transcripts. The Pipecat warning (`_warn_if_realtime_service_emits_no_turn_frames`) is normal for server-side VAD, **but** `out_chunks=0` indicates Gemini Live is either ignoring the audio turn or not returning audio frames.
- **Recommended next step:**
  - Pull changes on Arch Linux and run `uv run care-assistant --greet --debug-frames` (plus `uv run python scripts/list_audio_devices.py --play-test` if not run yet), then paste the output lines from `[CONNECTING]` through `[ENDED]`.

---

### 2026-12-21T16:55-08:00 — Agent B (Architect) — Add LLMContextAggregatorPair & LLM state diagnostics
- **Branch:** `main` (ready to pull onto Arch Linux for retest)
- **Files touched:**
  - `care_assistant/voice/pipecat_gemini.py`
  - `HANDOFF_LOG.md`
- **What changed:**
  - Diagnosed from `--debug-frames` log that `LLMMessagesAppendFrame` passed straight through `GeminiLiveLLMService` untouched because `LLMContext` + `LLMContextAggregatorPair` (`user_aggregator` / `assistant_aggregator`) were missing from the pipeline.
  - Wired universal `LLMContext` + `LLMContextAggregatorPair` into the pipeline (keeping strictly single-stream speech-to-speech, no separate STT/TTS) along with `on_user_turn_stopped` / `on_assistant_turn_stopped` transcript hooks.
  - Added delayed `[llm-state]` diagnostic dump under `--debug-frames` to expose internal readiness flags if `out_chunks` stays 0.
- **Interface / `.env` / SQLite schema changes:**
  - None.
- **Errors / blockers / open questions:**
  - Confirm on Arch Linux whether adding `LLMContextAggregatorPair` unblocks both `--greet` audio output and normal mic-to-voice replies. If `out_chunks` is still 0, share the `[llm-state]` line from `--debug-frames`.
- **Recommended next step:**
  - Pull onto Arch Linux and run `uv run care-assistant --greet --debug-frames`, type `start`, wait ~6–8 seconds without speaking first so `--greet` runs cleanly, then speak once.

---

### 2026-12-21T17:08-08:00 — Agent B (Architect) — Half-duplex noise/barge-in buffer + Phase 3 post-session analyzer
- **Branch:** `main` (ready to push/pull to Arch Linux)
- **Files touched:**
  - `.env.example`, `care_assistant/core/config.py` (added `VAD_START_SENSITIVITY=LOW`, `VAD_END_SENSITIVITY=LOW`, `NOISE_GATE_RMS=0`, `ECHO_TAIL_MS=300`, switched default `ALLOW_BARGE_IN=false`)
  - `care_assistant/voice/observer.py` (added `HalfDuplexAudioGate` buffering sustained speech overtop the bot & replaying after cooldown)
  - `care_assistant/voice/pipecat_gemini.py` (wired `HalfDuplexAudioGate` + `StartSensitivity`/`EndSensitivity` into `GeminiVADParams`)
  - `care_assistant/analysis/post_session.py` (new Phase 3 module: `enforce_non_diagnostic_guardrails`, `LocalTranscriptSummaryAnalyzer`, `AnthropicPostSessionAnalyzer`, `build_post_session_analyzer`)
  - `care_assistant/core/orchestrator.py` (prints concise post-session summary preview on completion)
  - `care_assistant/core/entrypoint.py` (wired `build_post_session_analyzer` & reported status in `--check`)
  - `tests/test_phase3.py`
  - `PLAN.md`, `README.md`, `AGENTS.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Confirmed live Gemini Live audio works on Arch Linux after adding `LLMContextAggregatorPair`.
  - Addressed false interruptions from background noise/speaker echo by defaulting `ALLOW_BARGE_IN=false` with `HalfDuplexAudioGate` (ignores short bumps, remembers sustained speech spoken overtop the assistant, waits `ECHO_TAIL_MS`, then replays the buffered audio so nothing is lost) plus `GeminiVADParams` LOW sensitivity and optional `NOISE_GATE_RMS`.
  - Implemented Phase 3 strictly outside the live voice loop, including a zero-API `LocalTranscriptSummaryAnalyzer` and lazy-imported `AnthropicPostSessionAnalyzer` (for e.g. Claude Haiku 5.5) with non-diagnostic guardrail redaction.
- **Interface / `.env` / SQLite schema changes:**
  - Added `.env` keys: `VAD_START_SENSITIVITY`, `VAD_END_SENSITIVITY`, `NOISE_GATE_RMS`, `ECHO_TAIL_MS`. Default `ALLOW_BARGE_IN` changed to `false` (override to `true` in `.env` if wearing headphones).
  - No SQLite schema changes.
- **Errors / blockers / open questions:**
  - Verify noise resistance and speech replay feel on Arch Linux with real speakers/background noise; tune `NOISE_GATE_RMS` (e.g. `200`–`350`) and `ECHO_TAIL_MS` if needed.
- **Recommended next step:**
  - Pull changes on Arch Linux, run the verification checklist (noise/turn buffering, memory tools, check-ins, and local post-session summary), push checkpoint to GitHub, then decide between Phase 4 (Raspberry Pi 4B + sensor trigger), Phase 4A (wakeword), or Phase 5 (caregiver dashboard).

---

### 2026-12-21T17:16-08:00 — Agent B (Architect) — Added Gemini post-session analyzer & noted memory-update queue
- **Branch:** `main`
- **Files touched:**
  - `care_assistant/analysis/post_session.py` (added `GeminiPostSessionAnalyzer`, shared `_format_session_payload`, routed `POST_SESSION_PROVIDER=gemini`)
  - `.env.example`, `pyproject.toml`, `tests/test_phase3.py`, `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Full Arch Linux verification checklist confirmed working by user.
  - Added `GeminiPostSessionAnalyzer` reusing the existing `GOOGLE_API_KEY` / `GEMINI_API_KEY` (default model `gemini-helium`, overridable via `POST_SESSION_MODEL`), preferring `client.interactions.create` with a `generate_content` fallback for `google-genai` 1.x.
  - Noted future caregiver-approved `memory_candidates` queue in `PLAN.md` so verified `patient_facts` remain protected during casual chat.
- **Interface / `.env` / SQLite schema changes:**
  - `POST_SESSION_PROVIDER` now supports `local | gemini | anthropic`. No new `.env` keys or SQLite schema changes.
- **Errors / blockers / open questions:**
  - None.
- **Recommended next step:**
  - Pull changes on Arch Linux and optionally set `ENABLE_POST_SESSION_ANALYSIS=true` and `POST_SESSION_PROVIDER=gemini` to test Gemini-generated summaries after `end`. Next major milestone is Phase 4 (Raspberry Pi 4B + sensors), Phase 4A (wakeword), or Phase 5 (caregiver dashboard).

---

### 2026-12-21T18:30-08:00 — Agent B (Architect) — Transcript capture/dedup fixes + Phase 4 & 4A triggers
- **Branch:** `main`
- **Files touched:**
  - `care_assistant/voice/observer.py`, `care_assistant/voice/pipecat_gemini.py` (fixed missing upstream user `TranscriptionFrame` capture + eliminated doubled assistant chunks and duplicate assistant turn logging)
  - `care_assistant/triggers/sensor.py` (new Phase 4 `SensorTriggerAdapter` + lazy `GpioZeroSensorBackend` + injectable `SensorBackend`)
  - `care_assistant/triggers/composite.py` (new `CompositeTriggerAdapter` forwarding `pause()`/`resume()`)
  - `care_assistant/triggers/wakeword.py` (new Phase 4A `WakeWordTriggerAdapter` + lazy `OpenWakeWordEngine`/`PyAudioFrameSource` with strict mic-release `pause()`/`resume()`)
  - `care_assistant/core/config.py`, `care_assistant/core/orchestrator.py`, `care_assistant/core/entrypoint.py`
  - `.env.example`, `pyproject.toml`, `PLAN.md`, `README.md`, `tests/test_phase4.py`, `HANDOFF_LOG.md`
- **What changed:**
  - Diagnosed from Arch Linux logs:
    1. **0 user utterances in summary:** Pipecat's `GeminiLiveLLMService._handle_msg_input_transcription` pushes `TranscriptionFrame` **upstream**, so our downstream `output_observer` never saw it. Fixed by inspecting `TranscriptionFrame` inside `_AudioPauseGate` (upstream of `llm`).
    2. **Doubled assistant text & 12 rows for 6 messages:** `GeminiLiveLLMService` emits both `LLMTextFrame` and `TTSTextFrame` for each chunk, and we also subscribed to `on_output_transcription` and `on_assistant_turn_stopped`. Fixed by selecting one canonical downstream text frame class, disabling redundant `on_output_transcription` when text frames exist, suppressing duplicate consecutive chunks, and deduplicating `on_assistant_turn_stopped` via `record_assistant_turn_final()`.
  - Implemented Phase 4 (`SensorTriggerAdapter` for PIR/ultrasonic with cooldown + optional absence auto-end) and Phase 4A (`WakeWordTriggerAdapter` with strict ALSA mic release before `voice.start()` and re-acquire after `voice.stop()`), wired via `CompositeTriggerAdapter` so terminal commands always stay available.
- **Interface / `.env` / SQLite schema changes:**
  - Added `.env` keys: `ENABLE_SENSOR_TRIGGER`, `SENSOR_TYPE`, `SENSOR_GPIO_PIN`, `SENSOR_ECHO_PIN`, `SENSOR_DISTANCE_THRESHOLD_M`, `SENSOR_COOLDOWN_S`, `SENSOR_END_AFTER_ABSENCE_S`, `ENABLE_WAKEWORD`, `WAKEWORD_PROVIDER`, `WAKEWORD_MODEL`, `WAKEWORD_THRESHOLD`, `WAKEWORD_COOLDOWN_S`.
  - Added `wakeword` optional extra (`openwakeword>=0.6.0`) to `pyproject.toml`.
  - Added `enable_sensor_trigger` and `enable_wakeword` to `FeatureFlags`.
  - No SQLite schema changes.
- **Errors / blockers / open questions:**
  - Hardware PIR/ultrasonic sensor and live `openWakeWord` testing pending until connected on Arch Linux / Raspberry Pi 4B (`aarch64`).
- **Recommended next step:**
  - Pull changes on Arch Linux, run one short voice conversation with `ENABLE_POST_SESSION_ANALYSIS=true` and `POST_SESSION_PROVIDER=gemini` to confirm user transcripts now appear and assistant text is clean/single (no doubling). Optionally test `uv sync --extra voice --extra wakeword` with `ENABLE_WAKEWORD=true`. Next milestone is **Phase 5** (read-only caregiver dashboard) or optional `memory_candidates` caregiver-approval queue.

---

### 2026-12-21T19:21-08:00 — Agent B (Architect) — OpenWakeWord ONNX preference & Python 3.11 guidance
- **Branch:** `main`
- **Files touched:**
  - `care_assistant/triggers/wakeword.py`, `README.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Updated `OpenWakeWordEngine` to prefer `inference_framework="onnx"` (avoiding legacy `tflite-runtime` issues) and auto-download built-in models if missing, while still accepting custom `.onnx` model paths.
  - Documented Python 3.11 clean venv reset (`rm -rf .venv && uv sync --extra voice --extra wakeword --extra dev`) and built-in wakeword options in `README.md`.
- **Interface / `.env` / SQLite schema changes:**
  - None.
- **Errors / blockers / open questions:**
  - User reported breakage after running `uv python pin 3.11` over an existing Python 3.14 `.venv`; share exact traceback if anything still fails after recreating `.venv`.
- **Recommended next step:**
  - Recreate `.venv` cleanly on Python 3.11 and run `uv run care-assistant --check` and a short wakeword test.

---

### 2026-12-21T19:44-08:00 — Agent B (Architect) — Live demo mode, memory candidates & generic rubric assessments
- **Branch:** `main`
- **Files touched:**
  - `care_assistant/memory/base.py`, `care_assistant/memory/sqlite_store.py` (schema v2: `memory_candidates`, `assessment_runs`, `assessment_scores`, `list_session_summaries`, caregiver review helpers)
  - `care_assistant/memory/tools.py` (added `propose_memory_candidate` & `list_unverified_notes`; `patient_facts` stays strictly read-only)
  - `care_assistant/assessments/` (`registry.py`, `tools.py`, `analyzer.py`), `assessments/README.md`, `assessments/word_recall_example.json`
  - `care_assistant/triggers/wakeword.py` (added `release_delay_ms=200` settle delay after closing wakeword mic stream)
  - `care_assistant/core/config.py`, `care_assistant/core/orchestrator.py`, `care_assistant/core/entrypoint.py`, `.env.example`
  - `prompts/safety_rules.md`, `scripts/review_data.py`, `PLAN.md`, `tests/test_phase2.py`, `tests/test_assessments_and_demo.py`, `HANDOFF_LOG.md`
- **What changed:**
  - Added hands-free `--demo` mode (`DEMO_MODE`, `DEMO_IDLE_TIMEOUT_S=45`): starts only on wakeword/trigger, gives the live model an `end_conversation` goodbye tool + idle timeout, runs post-session summary & assessment scoring, and automatically returns to wakeword listening.
  - Added `memory_candidates` review queue so the assistant remembers new preferences and unverified beliefs/delusions cautiously (`list_unverified_notes` + `caregiver_note`) without overwriting verified `patient_facts`.
  - Added fully data-driven, protocol-agnostic assessment framework (`assessments/*.json`): live model gets delivery rules + stimuli *only* (no rubric, never scores live) and saves the sliced exchange transcript; post-session analyzer scores strictly against the protocol rubric into `assessment_scores` for longitudinal comparison.
  - Added `scripts/review_data.py` CLI helper and updated `PLAN.md` Phase 5 architecture for future localhost Android tablet screen (`WebDisplayAdapter`), caregiver dashboard, and optional web capabilities.
- **Interface / `.env` / SQLite schema changes:**
  - SQLite `SCHEMA_VERSION = 2` (adds `memory_candidates`, `assessment_runs`, `assessment_scores`).
  - Added `.env` keys: `ENABLE_ASSESSMENTS`, `ASSESSMENTS_DIR`, `DEMO_MODE`, `DEMO_IDLE_TIMEOUT_S`, `WAKEWORD_RELEASE_DELAY_MS`.
  - Added CLI flag `--demo`.
- **Errors / blockers / open questions:**
  - Wakeword + voice loop confirmed working on Arch Linux; ALSA `pa_linux_alsa.c` lines are PortAudio probe/handoff noise (added 200ms `WAKEWORD_RELEASE_DELAY_MS` to minimize race conditions).
- **Recommended next step:**
  - Pull changes on Arch Linux, test `uv run care-assistant --demo` with `ENABLE_MEMORY=true ENABLE_ASSESSMENTS=true ENABLE_POST_SESSION_ANALYSIS=true POST_SESSION_PROVIDER=gemini`, and inspect saved records with `uv run python scripts/review_data.py`. Next major milestone is **Phase 5** (localhost web bridge serving the caregiver dashboard + old Android tablet screen).

---

### 2026-12-21T20:20-08:00 — Agent B (Architect) — Fix mid-sentence goodbye cutoff & wakeword return reliability
- **Branch:** `main`
- **Files touched:**
  - `care_assistant/voice/observer.py` (added `last_output_audio_at`, `last_turn_ended_at`, `clock_now()`, and `wait_for_tracker_speech_end()`)
  - `care_assistant/voice/pipecat_gemini.py` (added `wait_for_speech_end()`, `PipelineRunner(handle_sigint=False)`, and graceful 3s wait on `runner_task` before forced cancel in `stop()`)
  - `care_assistant/triggers/wakeword.py` (added symmetric `release_delay_s` settle wait and retry backoff in `resume()` without corrupting `_paused` state)
  - `care_assistant/triggers/composite.py` (isolated child `resume()` exceptions so terminal fallback stays alive)
  - `care_assistant/core/orchestrator.py` (deduplicated `_pending_end_task`, waited on `voice.wait_for_speech_end()`, guarded `_resume_trigger()`, announced wakeword standby whenever `enable_wakeword=True`, passed `exit_app=True` during `_shutdown`)
  - `care_assistant/core/entrypoint.py` (updated `end_conversation` description/response note and wakeword standby startup hint)
  - `tests/test_voice_observer.py`, `tests/test_assessments_and_demo.py`, `HANDOFF_LOG.md`
- **What changed:**
  - Replaced the blind `await asyncio.sleep(1.5)` teardown delay in `_delayed_end_session()` with `wait_for_tracker_speech_end()`, which waits for the assistant's closing goodbye audio to start (if called before speaking), finish its turn, and drain for `1.2s` before closing the session (with a `2.0s` missing-turn-end fallback and `25s` cap).
  - Hardened session-to-wakeword return so `PipelineRunner` doesn't hijack global `SIGINT`, `LocalAudioTransport` gets up to 3s to release ALSA cleanly before forced cancel, `WakeWordTriggerAdapter.resume()` waits `release_delay_ms` and retries transient mic-busy `OSError`s, and `_resume_trigger()` failures emit a clear `[NOTICE]` instead of killing the trigger loop.
- **Interface / `.env` / SQLite schema changes:**
  - Added optional `wait_for_speech_end()` method on `PipecatGeminiLiveAdapter`.
  - No `.env` or SQLite schema changes.
- **Errors / blockers / open questions:**
  - Verify live on Arch Linux with `--demo` (and if the Python process itself ever exits back to the shell prompt after saying `"end"`, share the terminal lines from `[ENDED]` onward so we can confirm whether any platform-specific exit occurs).
- **Recommended next step:**
  - Pull changes onto Arch Linux, test saying `"end"` / goodbye in wakeword mode, and confirm it finishes its full sentence and returns to `Waiting for wakeword '...'...`.

---

### 2026-12-26T16:36-05:00 — Agent B (Architect) — Updated roadmap & implemented Phase 4B phase-gated CVLT-style runner
- **Branch:** `agent-b/cvlt-phase-gated-runner`
- **Files touched:**
  - `PLAN.md` (updated constraints for optional HTTPS sync hub, added Phases 4B, 4C, updated Phase 5 & Phase 6 calling hooks, schema v3)
  - `care_assistant/memory/base.py`, `care_assistant/memory/sqlite_store.py` (schema v3 idempotent migration adding `current_phase_index`, `phase_log_json`, `resume_after` + `update_assessment_run_phase`, `get_assessment_run`, `status=` filter)
  - `care_assistant/assessments/registry.py` (extended with `mode`, `phase_gated`, `word_lists`, `phase_type`, `stimuli_list`, `display_policy`, `next_delay_seconds`, `read_list`, `recognition_items`, `to_phase_payload`)
  - `care_assistant/assessments/tools.py` (added `advance_assessment_phase`, `list_pending_assessment_runs`, `resume_assessment_run`; persisted `paused_for_delay` across sessions; phase-gated live payloads hide future lists, rubric, and recognition truth labels)
  - `care_assistant/assessments/cvlt_scorer.py` (new deterministic CVLT-style scorer with clause-scoped yes/no recognition parsing)
  - `care_assistant/assessments/analyzer.py` (delegates `LocalAssessmentRubricAnalyzer` to `score_cvlt_run` for `phase_gated` + `word_lists` protocols)
  - `assessments/cvlt_style_v1.json`, `assessments/story_retell_exercise_v1.json`, `assessments/README.md`
  - `tests/test_cvlt_phase_gated.py`
  - `HANDOFF_LOG.md`
- **What changed:**
  - Recorded the agreed architecture in `PLAN.md`: local-first device SQLite + optional thin HTTPS sync hub for remote multi-device caregiver login, phase-gated CVLT-style + conversational memory exercises, adaptive local cron scheduler with `ProactivePolicyGate` (caregiver sets frequency/quiet hours; model adjusts windows post-session; wakeword always bypasses), state-reflective localhost/LAN web kiosk UI, and reserved Phase 6+ voice/video call hooks.
  - Built Phase 4B end-to-end: schema v3 migration, phase-gated tool delivery (one phase at a time, cross-session `paused_for_delay` persistence for the 20-minute delayed recall), deterministic CVLT-style scorer (trials 1–5, learning slope, semantic clustering, serial position, List B interference, short/long-delay free & cued recall, retention %, perseverations, cross-list intrusions, recognition hits/false positives/discriminability), custom synthetic 16-word `cvlt_style_v1.json`, and conversational `story_retell_exercise_v1.json`.
- **Interface / `.env` / SQLite schema changes:**
  - SQLite `SCHEMA_VERSION = 3` (adds `current_phase_index`, `phase_log_json`, `resume_after` to `assessment_runs`; idempotent migration from v2).
  - Added `update_assessment_run_phase`, `get_assessment_run`, and optional `status=` filter on `list_assessment_runs` to `MemoryStore` / `SQLiteMemoryStore`.
  - Added `advance_assessment_phase`, `list_pending_assessment_runs`, `resume_assessment_run` live tools (backward-compatible with non-phase-gated protocols).
  - No `.env` key changes.
- **Errors / blockers / open questions:**
  - Verified via unit tests only (`uv run pytest`: 43 passed; `uv run ruff check --ignore E501` clean on touched files). Pre-existing repo-wide `E501` line-length warnings remain outside this PR.
  - Live voice administration of `cvlt_style_v1` with Gemini Live has not yet been tested on real audio hardware.
- **Recommended next step:**
  - Build **Phase 4C** (`care_assistant/scheduler/`): `schedule_rules`, `scheduled_jobs`, `interaction_preferences`, `ProactivePolicyGate` wrapping `SensorTriggerAdapter`, and automatic `assessment_resume` job enqueueing when `advance_assessment_phase` returns `paused_for_delay=True`.

---

### 2026-12-26T16:40-05:00 — Agent B (Architect) — Phase 4C scheduler, ProactivePolicyGate & AdaptiveSchedulePlanner
- **Branch:** `agent-b/cvlt-phase-gated-runner`
- **Files touched:**
  - `care_assistant/memory/sqlite_store.py` (schema v4: `schedule_rules`, `scheduled_jobs`, `interaction_preferences` + CRUD methods)
  - `care_assistant/scheduler/__init__.py`, `care_assistant/scheduler/policy.py`, `care_assistant/scheduler/adaptive.py`
  - `care_assistant/assessments/tools.py` (added optional `on_delay_scheduled` callback to enqueue `assessment_resume` jobs)
  - `tests/test_phase4c_scheduler.py`
  - `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Added local-first scheduling tables (schema v4) so caregivers define frequency/quiet hours/caps while the device manages concrete due windows and learned timing preferences offline.
  - Implemented `ProactivePolicyGate` enforcing quiet hours, active-session mute, global cooldown (with exemption for `assessment_resume`), daily cap, priority ordering, stale job expiration, and exponential backoff on `declined`/`deferred`/`no_answer`.
  - Implemented `AdaptiveSchedulePlanner` (strictly outside the live loop) computing preferred/avoid hour buckets with Laplace smoothing and saving human-readable rationales in `interaction_preferences`.
  - Wired `on_delay_scheduled` hook into `build_assessment_tools` so CVLT 20-minute `paused_for_delay` checkpoints automatically enqueue a high-priority `assessment_resume` job.
- **Interface / `.env` / SQLite schema changes:**
  - SQLite `SCHEMA_VERSION = 4` (adds `schedule_rules`, `scheduled_jobs`, `interaction_preferences`).
  - Added optional `on_delay_scheduled` kwarg to `build_assessment_tools`.
  - No `.env` key changes.
- **Errors / blockers / open questions:**
  - Verified via unit tests (`uv run pytest`: 47 passed; `uv run ruff check --ignore E501` clean on touched files).
- **Recommended next step:**
  - Proceed to **Phase 5A**: localhost/LAN kiosk bridge + `WebDisplayAdapter` (ambient clock/date, state-driven avatar/orb, live captions, `present_screen_choices`, and `ASSESSMENT_NEUTRAL` screen), keeping voice fully functional when the browser is disconnected.

---

### 2026-12-26T16:41-05:00 — Agent B (Architect) — Phase 5A WebDisplayAdapter (HTTP + SSE kiosk) & CompositeDisplayAdapter
- **Branch:** `agent-b/cvlt-phase-gated-runner`
- **Files touched:**
  - `care_assistant/display/web.py` (new stdlib-only async HTTP + SSE `WebDisplayAdapter`)
  - `care_assistant/display/composite.py` (new `CompositeDisplayAdapter` isolating per-adapter failures)
  - `care_assistant/display/__init__.py`
  - `tests/test_phase5a_web_display.py`
  - `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Built zero-extra-dependency localhost/LAN kiosk server serving a self-contained high-contrast HTML/CSS/JS fallback screen (or built static `index.html` when `static_dir` is provided).
  - Supports `GET /`, `GET /api/state`, `GET /events` (SSE live updates), and `POST /api/action` (touch choices forwarded to `on_client_action`).
  - Renders ambient clock/date (`idle`), calm animated breathing orb synced to `SessionState` + live captions (`active`), big tap targets (`choices`), distraction-free recall screen (`assessment_neutral`), and reserved Phase 6+ call scenes (`incoming_call`, `in_call`).
  - Added `CompositeDisplayAdapter` so terminal display and web kiosk display can run simultaneously with isolated error handling.
- **Interface / `.env` / SQLite schema changes:**
  - Added `WebDisplayAdapter` and `CompositeDisplayAdapter` (plus optional `show_scene(scene, payload)` method) in `care_assistant.display`.
  - No `.env` or SQLite schema changes.
- **Errors / blockers / open questions:**
  - Verified via unit tests (`uv run pytest`: 49 passed; `uv run ruff check --ignore E501` clean on touched files).
  - Not yet wired into `core/entrypoint.py` via env flags (next quick wiring step alongside Phase 5B sync hub / dashboard).
- **Recommended next step:**
  - Wire `WebDisplayAdapter` + `ProactivePolicyGate` optionally into `core/entrypoint.py` (behind `.env` flags), then proceed to **Phase 5B** (device `sync_outbox` worker + thin HTTPS sync hub + React caregiver dashboard).

---

### 2026-12-26T16:43-05:00 — Agent B (Architect) — Wired WebDisplayAdapter & ProactivePolicyGate behind .env flags
- **Branch:** `agent-b/cvlt-phase-gated-runner`
- **Files touched:**
  - `.env.example`, `care_assistant/core/config.py` (added `ENABLE_WEB_DISPLAY`, `WEB_DISPLAY_HOST`, `WEB_DISPLAY_PORT`, `ENABLE_SCHEDULER`, `SCHEDULER_QUIET_START`, `SCHEDULER_QUIET_END`, `SCHEDULER_COOLDOWN_MINUTES`, `SCHEDULER_MAX_PROACTIVE_PER_DAY`)
  - `care_assistant/display/composite.py` (added optional `start()` / `stop()` forwarding)
  - `care_assistant/core/orchestrator.py` (starts/stops display server cleanly if supported)
  - `care_assistant/core/entrypoint.py` (composes `TerminalDisplayAdapter` + `WebDisplayAdapter`, instantiates `ProactivePolicyGate`, wires `on_delay_scheduled` into assessment tools, reports status in `--check`)
  - `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Both the localhost/LAN kiosk screen (`ENABLE_WEB_DISPLAY=false` default) and the local scheduler/gate (`ENABLE_SCHEDULER=false` default) are now cleanly configurable via `.env` and automatically managed by `SessionOrchestrator`.
- **Interface / `.env` / SQLite schema changes:**
  - Added `.env` keys: `ENABLE_WEB_DISPLAY`, `WEB_DISPLAY_HOST`, `WEB_DISPLAY_PORT`, `ENABLE_SCHEDULER`, `SCHEDULER_QUIET_START`, `SCHEDULER_QUIET_END`, `SCHEDULER_COOLDOWN_MINUTES`, `SCHEDULER_MAX_PROACTIVE_PER_DAY`.
  - No SQLite schema changes.
- **Errors / blockers / open questions:**
  - Verified with `uv run pytest` (49 passed), `uv run ruff check --ignore E501`, and `uv run care-assistant --check`.
- **Recommended next step:**
  - Either test locally with `ENABLE_WEB_DISPLAY=true uv run care-assistant --dry-run` (open `http://127.0.0.1:8765`), or start **Phase 5B** (`sync_outbox` / `sync_state` device worker + HTTPS sync hub API + React caregiver dashboard).

---

### 2026-12-26T19:05-05:00 — Agent B (Architect) — Documented full remaining roadmap (touch-to-activate, optional cascaded STT/LLM/TTS, sync hub, calling)
- **Branch:** `agent-b/cvlt-phase-gated-runner`
- **Files touched:**
  - `PLAN.md`
  - `HANDOFF_LOG.md`
- **What changed:**
  - **Planning only (no code edits).**
  - Added **Phase 4D** (touch-to-activate / pause / end buttons on the kiosk screen routed through `POST /api/action` into `SessionOrchestrator.handle_event()`).
  - Added **Phase 4E** (optional cascaded STT → LLM → TTS adapter behind `VOICE_PIPELINE_MODE=gemini_live | cascaded`, keeping `gemini_live` as default), including latency breakdown (~0.8–1.8 s TTFA vs. ~0.4–0.9 s Gemini Live), sentence-level streaming TTS, local **Silero VAD** / **Smart Turn** vs. optional Deepgram endpointing, and `speak_timed_sequence()` for standardized 1.0 s CVLT list delivery.
  - Expanded **Phase 5** into **5A** (done), **5B** (schema v5 `sync_outbox`/`sync_state`, background HTTPS sync worker, hub API with caregiver auth/RBAC, React caregiver dashboard), **5C** (`ENABLE_WEB_SEARCH` / weather widget), and **5D** (live `present_screen_choices` & CVLT recognition Yes/No cards).
  - Added **Remaining Manual / Hardware Verification Backlog** covering Phases 2–5A and repo hygiene notes.
- **Interface / `.env` / SQLite schema changes:**
  - Planned only (documented in `PLAN.md`; no runtime code or schema changed in this turn).
- **Errors / blockers / open questions:**
  - None.
- **Recommended next step:**
  - Another coder agent can pick up directly from `PLAN.md` — recommended quick win is **Phase 4D** (touch-to-activate button in `web.py` + `entrypoint.py`), followed by either **Phase 4E** (cascaded STT/LLM/TTS adapter) or **Phase 5B** (sync outbox + hub + caregiver dashboard).

---

### 2026-12-26T21:53-05:00 — Agent B (Architect) — Phase 4D touch-to-activate kiosk controls
- **Branch:** `agent-b/cvlt-phase-gated-runner`
- **Files touched:**
  - `care_assistant/display/web.py`
  - `care_assistant/core/orchestrator.py`
  - `care_assistant/core/entrypoint.py`
  - `tests/test_phase4d_touch_kiosk.py`
  - `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Added large calm **Tap to Talk** button on the `idle` kiosk view sending `POST /api/action {"type": "start_session"}`.
  - Added subtle **Pause / Resume** and **End** buttons during active scenes (hidden on `idle`, `assessment_neutral`, and call scenes; button label reflects paused state).
  - Added `SessionOrchestrator.handle_client_action()` translating `start_session`, `pause_audio` (optional explicit `paused` bool), and `end_session` into `SessionEvent`s with `source="display:touch"`; `choice_selected` resolves the new `wait_for_choice()` pending-choice future for Phase 5D.
  - Wired `WebDisplayAdapter(on_client_action=...)` in `core/entrypoint.py`; touch-initiated sessions reuse the same orchestrator flow, including wakeword trigger `pause()` before voice `start()` and `resume()` after `stop()`.
- **Interface / `.env` / SQLite schema changes:**
  - Added `SessionOrchestrator.handle_client_action(action)` and `wait_for_choice(timeout_s=None)` (documented in `PLAN.md`).
  - Kiosk `POST /api/action` now handles `start_session`, `pause_audio`, `end_session`, and `choice_selected` via orchestrator callback.
  - No `.env` or SQLite schema changes.
- **Errors / blockers / open questions:**
  - Verified via unit tests (`uv run pytest`: 53 passed) and targeted `ruff` check clean on touched files.
  - Browser/tablet touch preview not yet run on Arch Linux or LAN tablet.
- **Recommended next step:**
  - Run `ENABLE_WEB_DISPLAY=true uv run care-assistant --dry-run` and preview `http://127.0.0.1:8765` to verify touch controls, or proceed to **Phase 5B** (sync outbox + hub + React caregiver dashboard) / **Phase 4E** (optional cascaded voice pipeline).

---

### 2026-12-26T22:04-05:00 — Agent B (Architect) — Phase 4E optional cascaded STT → LLM → TTS adapter
- **Branch:** `agent-b/cvlt-phase-gated-runner`
- **Files touched:**
  - `care_assistant/voice/pipecat_cascaded.py` (new `PipecatCascadedAdapter`, provider builders, VAD/Smart Turn/silence wiring, `speak_timed_sequence`)
  - `care_assistant/voice/timed_sequence.py` (new reusable exact-gap word sequence runner)
  - `care_assistant/voice/base.py`, `care_assistant/voice/mock.py`, `care_assistant/voice/pipecat_gemini.py` (`speak_timed_sequence` helper; observer suppresses timed-sequence assistant text)
  - `care_assistant/core/config.py`, `care_assistant/core/entrypoint.py` (cascaded settings validation, provider routing, `--check` pipeline-mode output)
  - `.env.example`, `pyproject.toml` (`cascaded` extras: `cascaded`, `cascaded-anthropic`, `cascaded-openai`, `cascaded-local`)
  - `tests/test_phase4e_cascaded.py`
  - `PLAN.md`, `README.md`, `AGENTS.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Implemented optional streaming cascaded pipeline behind `VoiceSessionAdapter`: `transport.input() → pause_gate → STT → user_aggregator (Silero VAD + silence timeout or local Smart Turn) → LLM → TTS → output_observer → transport.output() → assistant_aggregator`, reusing `TranscriptAndAudioTracker`, `HalfDuplexAudioGate`, `wait_for_speech_end()`, and `LiveToolSpec` registration.
  - Added lazy-import provider builders with Pipecat 1.x `Settings` API preference and legacy fallback for STT (`deepgram`, `assemblyai`, `faster_whisper`), LLM (`gemini`, `anthropic`, `openai_compat`), and TTS (`cartesia`, `deepgram`, `elevenlabs`, `piper`, `kokoro`).
  - Added `speak_timed_sequence(words, gap_s=1.0)` to the adapter contract: cascaded mode queues `TTSSpeakFrame` directly to TTS (bypasses LLM, mutes mic, suppresses transcript capture, waits for each word to finish then pauses `gap_s`); mock adapter records sequences; Gemini Live raises `NotImplementedError`.
  - Routed `VOICE_PIPELINE_MODE` in `core/entrypoint.py` (default remains `gemini_live`) and printed active pipeline mode/providers in `--check` and cascaded startup.
- **Interface / `.env` / SQLite schema changes:**
  - Added `.env` keys: `VOICE_PIPELINE_MODE`, `STT_PROVIDER`, `STT_API_KEY`, `STT_MODEL`, `CASCADE_LLM_PROVIDER`, `CASCADE_LLM_MODEL`, `CASCADE_LLM_API_KEY`, `CASCADE_LLM_BASE_URL` (optional OpenAI-compatible endpoint), `TTS_PROVIDER`, `TTS_API_KEY`, `TTS_VOICE`, `TURN_DETECTION_MODE`.
  - Added `Settings` fields matching those keys; `validate_for_live_voice()` validates cascaded providers/keys separately from `gemini_live`.
  - Added `PipecatCascadedAdapter` and `run_timed_word_sequence`; optional `speak_timed_sequence` method documented on `VoiceSessionAdapter` Protocol.
  - No SQLite schema changes.
- **Errors / blockers / open questions:**
  - Verified via unit tests (`uv run pytest`: 62 passed), targeted `ruff` check clean on touched files, and real Pipecat 1.19 smoke construction of `LLMUserAggregatorParams`/aggregators for both `silence` and `smart_turn`.
  - Live provider smoke test (real STT/LLM/TTS keys) and TTFA/CPU benchmark on Arch Linux and Raspberry Pi 4B remain pending; optional provider extras are not installed in this environment.
- **Recommended next step:**
  - Pull on Arch Linux, run `uv sync --extra cascaded` (or provider-specific cascaded extra), configure a cascaded provider trio in `.env`, verify `uv run care-assistant --check` reports `Voice pipeline mode: cascaded`, then smoke-test live conversation + `speak_timed_sequence()`. Otherwise proceed to Phase 5B (sync outbox + hub + React caregiver dashboard).

---

### 2026-12-27T19:25-08:00 — Agent B (Architect) — Reconciled web bridge imports + completed Phase 5B (schema v5/sync/hub), 5C weather hook, 5D screen tools, and Phase 6 call hooks
- **Branch:** `main` (current workspace)
- **Files touched:**
  - `care_assistant/display/web.py` (restored `WebBridgeState`, kept standalone HTTP+SSE mode and bridge-backed mode, added `set_weather()`)
  - `care_assistant/display/tools.py` (new Phase 5D `present_screen_choices` & `clear_screen_scene` live tools)
  - `care_assistant/core/config.py`, `.env.example` (restored `ENABLE_WEB_DASHBOARD`/`WEB_*`, added `ENABLE_SYNC`/`SYNC_*`)
  - `care_assistant/core/entrypoint.py` (fixed missing `WebBridgeState`/`build_web_lookup_tools` imports, wired `bridge_state`, `build_screen_tools`, `on_phase_display`, `on_weather_update`, and optional `SyncWorker`)
  - `care_assistant/memory/sqlite_store.py` (schema v5: `sync_outbox`, `sync_state`, `enqueue_sync_event`, `list_pending_sync_events`, `ack_sync_events`, `get_sync_state`, `update_sync_state`, `apply_remote_sync_pull`)
  - `care_assistant/sync/__init__.py`, `care_assistant/sync/worker.py` (new Phase 5B async background sync worker with exponential backoff & injectable transport)
  - `hub/__init__.py`, `hub/store.py`, `hub/server.py`, `hub/README.md` (new zero-dep sync hub server with `scrypt` caregiver auth, hashed device tokens, RBAC, cursor-based sync pull/push)
  - `care_assistant/assessments/tools.py` (added `on_phase_display` hook for automatic `assessment_neutral` / `yes_no_card` transitions)
  - `care_assistant/tools/web_lookup.py` (added `format_weather_summary()` and `on_weather_update` callback)
  - `care_assistant/comms/__init__.py`, `care_assistant/comms/base.py` (reserved Phase 6 `CallAdapter` Protocol, `CALL_SIGNAL_TYPES`, `CallSignalEnvelope`, `NoOpCallAdapter`)
  - `tests/test_phase5b_sync_and_hub.py`, `tests/test_phase5cd_and_phase6.py`
  - `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Fixed merge regression across `display/web.py`, `core/config.py`, and `core/entrypoint.py` that broke `test_phase1`, `test_phase4d_touch_kiosk`, `test_phase4e_cascaded`, and `test_phase5` (4 previously failing modules now green).
  - Implemented Phase 5B device sync (`sync_outbox`/`sync_state` schema v5 + `SyncWorker` strictly outside live voice loop) and minimal stdlib remote hub server (`hub/`) with caregiver auth, RBAC, and TLS reverse-proxy docs.
  - Implemented Phase 5C weather idle-screen push formatter/hook and Phase 5D interactive screen tools (`present_screen_choices`, automatic `assessment_neutral` / `yes_no_card` display policy transitions).
  - Reserved Phase 6 `CallAdapter` Protocol and signaling envelope (`call.offer`, `call.answer`, `call.ice`, `call.end`, `call.decline`).
  - Left `src/` web template files untouched.
- **Interface / `.env` / SQLite schema changes:**
  - SQLite `SCHEMA_VERSION = 5` (adds `sync_outbox`, `sync_state`).
  - Added `.env` keys: `ENABLE_SYNC`, `SYNC_SERVER_URL`, `SYNC_DEVICE_ID`, `SYNC_DEVICE_TOKEN`, `SYNC_INTERVAL_S`.
  - Restored `ENABLE_WEB_DASHBOARD`, `WEB_HOST`, `WEB_PORT`, `WEB_STATIC_DIR` in `config.py`.
  - Added `WebBridgeState` back in `care_assistant/display/web.py` and `set_weather()` on `WebDisplayAdapter`.
  - Added optional `on_phase_display` kwarg on `build_assessment_tools` and `on_weather_update` kwarg on `build_web_lookup_tools`.
- **Errors / blockers / open questions:**
  - Verified with `python3 -m unittest discover -s tests` (69/69 tests passing). `uv` and `ruff` are not installed in this container.
  - Live audio/hardware verification items in `PLAN.md` remain pending on Arch Linux / Raspberry Pi 4B.
- **Recommended next step:**
  - Run `uv run pytest && uv run ruff check .` on Arch Linux, verify the remaining live hardware/smoke-test checklist in `PLAN.md`, and connect the remote caregiver dashboard (`src/`) + TLS proxy to `hub/server.py` when ready to deploy.

---

### 2026-12-27T19:35-08:00 — Agent B (Architect) — Synced Care Dashboard Tablet Screen with kiosk & added interactive jelly orb mascot
- **Branch:** `main` (current workspace)
- **Files touched:**
  - `src/components/JellyMascot.tsx` (new canvas physics jelly orb mascot)
  - `src/components/TabletScreen.tsx`, `src/App.tsx`, `src/types.ts`, `src/lib/api.ts`, `src/lib/previewData.ts`
  - `care_assistant/display/web.py` (`_default_kiosk_html` updated with identical dark layout & vanilla-JS jelly mascot)
  - `care_assistant/web/server.py`, `care_assistant/core/entrypoint.py` (added `POST /api/action` forwarding to `SessionOrchestrator.handle_client_action`)
  - `tests/test_phase4d_touch_kiosk.py`, `tests/test_phase5.py`
  - `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Replaced the earlier light-theme SVG ring in `TabletScreen.tsx` with the dark `#0f172a` kiosk layout (`Tap to Talk`, `Pause`/`Resume`, `End`, `choices`, `assessment_neutral`, weather slot, call scenes, and preview-mode state/scene switcher).
  - Created `JellyMascot.tsx` (24-node damped radial spring-mass ring, smooth closed spline, translucent jelly highlights, pointer tracking/wandering pill eyes, blinking, sleeping curved eyes + drifting `z` wisps, asymmetric thinking eyes, animated talking mouth in `responding`, tap-to-squish impulse, `prefers-reduced-motion` support).
  - Mirrored the same dark layout and vanilla-JS jelly mascot in `care_assistant/display/web.py`'s `_default_kiosk_html` fallback so both Python standalone and React dashboard views stay synced.
  - Added `POST /api/action` support to `LocalWebBridgeServer` and wired a thread-safe `asyncio.run_coroutine_threadsafe` dispatcher in `core/entrypoint.py`.
- **Interface / `.env` / SQLite schema changes:**
  - Added optional `on_client_action` callback parameter on `LocalWebBridgeServer` and `POST /api/action` route.
  - Added `KioskScene`, `ChoiceOption`, `ScenePayload`, and `scene`/`scene_payload` fields on `LiveSnapshot` in `src/types.ts`.
  - No `.env` or SQLite schema changes.
- **Errors / blockers / open questions:**
  - Live tablet touch & audio verification on physical hardware/LAN browser remains pending.
- **Recommended next step:**
  - Preview the Care Dashboard Tablet Screen in browser and test `ENABLE_WEB_DASHBOARD=true` (or `ENABLE_WEB_DISPLAY=true`) on Arch Linux / LAN tablet. Keep `src/components/TabletScreen.tsx` + `JellyMascot.tsx` and `care_assistant/display/web.py` `_default_kiosk_html` in sync going forward.

---

### 2026-12-27T19:45-08:00 — Agent B (Architect) — Reworked tablet UI, gravity jelly mascot, Web Audio thinking hums & tool-call cues
- **Branch:** `main` (current workspace)
- **Files touched:**
  - `src/lib/thinkingAudio.ts` (new offline Web Audio API formant hum/chime engine)
  - `src/components/JellyMascot.tsx` (gravity + floor squash/bounce, flatter breathing sleeping puddle, energetic hops, thinking dots)
  - `src/components/TabletScreen.tsx`, `src/App.tsx` (tap mascot to talk, cohesive dark-glass buttons, responsive small-screen sizing, mute toggle, collapsible `Test preview` drawer with tool-cue buttons)
  - `care_assistant/display/web.py` (`_default_kiosk_html` synced with new layout, gravity mascot, responsive sizing, and Web Audio hums)
  - `care_assistant/core/entrypoint.py` (added `get_tool_status_cue()` and `_wrap_tool_with_status_cue()` for contextual tool-call cues)
  - `tests/test_phase4d_touch_kiosk.py`, `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Replaced the separate bulky `Tap to Talk` button with tapping the sleeping jelly mascot directly (with a subtle `"Tap to talk"` hint underneath).
  - Upgraded mascot physics with real gravity, a grounded floor plane with squishy impact/rebound bounces, gravity-sagged flatter sleeping puddle with calm breathing, energetic state hops, and drifting thinking dots.
  - Added warm, subtle Web Audio API thinking sounds (`hmm`, `uhh`, rising `lookup`, `wake`, `boing`) with a persistent mute toggle button, unlocked on first user gesture.
  - Reworked all kiosk buttons (choices, `Pause`/`Resume`, `End`, call `Answer`/`Decline`) into one cohesive dark-glass style, scaled the mascot larger on smaller portrait screens, and tucked preview-only state/tool-cue buttons into a collapsible `Test preview` drawer.
  - Wrapped registered live tools in `core/entrypoint.py` so web search, weather, memory lookups, and check-ins automatically emit contextual processing phrases (`"Let me look that up for you…"`, `"Let me check the weather for you…"`, `"Let me check my notes…"`, etc.).
- **Interface / `.env` / SQLite schema changes:**
  - Added `get_tool_status_cue(tool_name)` helper in `care_assistant/core/entrypoint.py`.
  - No `.env` or SQLite schema changes.
- **Errors / blockers / open questions:**
  - Live audio/tablet hardware verification remains pending.
- **Recommended next step:**
  - Preview the reworked Tablet Screen in browser (tap the sleeping mascot to wake it, open `Test preview` to try `Think` and tool cues with sound on), then push via GitHub when ready.

---

### 2026-12-28T08:56-08:00 — Agent B (Architect) — Unified morphing mascot rig, decoupled colors, variants & zero-cut single-canvas transitions
- **Branch:** `main` (current workspace)
- **Files touched:**
  - `src/lib/mascotRig.ts` (new decoupled color themes, unified continuous `MascotPose`, `ANIMATION_VARIANTS`, `sampleStatePose`, `easePoseToward`)
  - `src/components/JellyMascot.tsx` (rewritten to consume `mascotRig.ts` with continuous `drawMorphEye`/`drawMorphMouth`, wide pseudo-3D gaze + far-eye foreshortening, double-blinks, horizontal `swayX`/`leanX`, energetic hops, and faded `z`/thinking-dot/spark overlays)
  - `src/components/TabletScreen.tsx` (merged into a single persistent `<JellyMascot>` across `idle ↔ active` + added preview Color theme & Variant pickers in `Test preview`)
  - `care_assistant/display/web.py` (`_default_kiosk_html` synced 1:1 with single persistent `<canvas id="mascot">`, decoupled `COLOR_THEMES`, `ANIMATION_VARIANTS`, `sampleStatePose`, `drawMorphEye`, `drawMorphMouth`)
  - `tests/test_phase4d_touch_kiosk.py`, `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Replaced rigid pill/arc branching with a single continuous `MascotPose` vector and morphing eye/mouth renderers so eyes swell rounder, narrow, tilt, curve into sleeping arcs or happy crescents, double-blink, and sweep across a wide pseudo-3D range with foreshortening.
  - Eliminated the `idle ↔ active` transition cut by rendering one persistent mascot canvas in both React (`TabletScreen.tsx`) and the Python kiosk fallback (`web.py`).
  - Decoupled color palettes (`auto`, `ocean`, `sage`, `amber`, `lavender`, `coral`, `slate`) completely from animation math so any state or variant renders in any color theme without code changes.
  - Added multiple animation variants per state that auto-cycle naturally (or can be selected manually in `Test preview`).
- **Interface / `.env` / SQLite schema changes:**
  - Added optional `colorTheme` and `variantIndex` props on `JellyMascot`.
  - No `.env` or SQLite schema changes.
- **Errors / blockers / open questions:**
  - Live audio/tablet hardware verification remains pending.
- **Recommended next step:**
  - Preview the Tablet Screen in browser, open `Test preview` to switch between states, animation variants, and color themes, and push via GitHub when ready.

---

### 2026-12-28T09:10-08:00 — Agent B (Architect) — Calmed mascot bounce/transition physics & removed synthesized hmm sounds
- **Branch:** `main` (current workspace)
- **Files touched:**
  - `src/lib/mascotRig.ts` (softened `easePoseToward` rates for smoother transitions)
  - `src/components/JellyMascot.tsx` (softer transition impulses, no sideways kicks, delayed/non-stacking periodic hops, higher damping and lower floor restitution)
  - `src/components/TabletScreen.tsx` (removed `mascotAudio` hooks and mute button; kept visual status cues and `Test preview` controls)
  - `src/lib/thinkingAudio.ts` (deleted)
  - `care_assistant/display/web.py` (removed `#mute-btn` and Web Audio hum synthesizer; mirrored calmed bounce/transition physics 1:1)
  - `tests/test_phase4d_touch_kiosk.py`, `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Eliminated erratic double-bouncing and snappy transitions by reducing transition impulse magnitudes, resetting the hop timer on every state change so hops never stack mid-air, increasing spring damping, and lowering floor bounce restitution.
  - Removed all synthesized Web Audio `hmm`/`uhh`/`lookup`/`wake`/`boing` sounds and the mute button so custom audio can be synthesized and plugged in later.
- **Interface / `.env` / SQLite schema changes:**
  - Deleted `src/lib/thinkingAudio.ts`.
  - No `.env` or SQLite schema changes.
- **Errors / blockers / open questions:**
  - Live audio/tablet hardware verification remains pending.
- **Recommended next step:**
  - Preview the calmer mascot transitions in browser; add custom synthesized sound assets later when ready.

---

### 2026-12-28T09:58-08:00 — Agent B (Architect) — Added Groq + Silero VAD + resident Piper TTS cascaded voice stack
- **Branch:** `main` (current workspace)
- **Files touched:**
  - `pyproject.toml` (added `cascaded-groq` extra: `pipecat-ai[groq,silero,piper,local]` + `piper-tts`)
  - `.env.example`, `care_assistant/core/config.py` (added `groq` provider for STT/LLM, `GROQ_API_KEY` fallback, `CASCADE_LLM_REASONING_EFFORT="low"`, `VAD_STOP_SECS=0.25`, `PIPER_MODEL_DIR`, `ENABLE_FILLER_AUDIO`, `FILLER_PHRASES`)
  - `care_assistant/voice/piper_runtime.py` (new resident `PiperVoiceRegistry`, single `espeak-ng` synthesis lock, CPU-only `build_piper_tts_service` enforcing `TextAggregationMode.SENTENCE` and `en_US-ryan-medium` default, and round-robin `FillerAudioBank`)
  - `care_assistant/voice/pipecat_cascaded.py` (added `GroqSTTService` / `GroqLLMService` using `Settings` API, single-pass `VADProcessor` placed between `pause_gate` and `stt`, optional filler processor on `UserStoppedSpeaking`, and Groq-only 1–2 sentence / 2–4 word opener response pacing addendum)
  - `care_assistant/core/entrypoint.py` (printed `vad_stop`, Groq `reasoning`, and `filler` status in cascaded `--check`/startup output)
  - `tests/test_groq_piper_cascaded.py`
  - `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Implemented the Raspberry Pi 4B drop-in cascaded stack (`VOICE_PIPELINE_MODE=cascaded`, `STT_PROVIDER=groq`, `CASCADE_LLM_PROVIDER=groq`, `TTS_PROVIDER=piper`) while keeping Gemini Live completely intact as default.
  - Wired `GroqSTTService` (`whisper-large-v3-turbo`) and `GroqLLMService` (`openai/gpt-oss-20b`, configurable to `openai/gpt-oss-120b`, `reasoning_effort="low"`) strictly via Pipecat's `Settings` API with graceful fallback dropping `reasoning_effort` if an older Pipecat release lacks it.
  - Added single-pass `VADProcessor` upstream of `stt` (with `VAD_STOP_SECS=0.25`) so segmented Groq Whisper receives VAD start/stop frames without running Silero twice on CPU-only Pi 4B.
  - Built `piper_runtime.py` so the `.onnx` model loads once and stays resident across sessions, all `espeak-ng` synthesis calls are strictly serialized under a shared lock, and optional filler WAVs (`"Got it."`, `"One sec."`, `"Let me check."`) pre-render at startup and play on `UserStoppedSpeaking`.
- **Interface / `.env` / SQLite schema changes:**
  - Added `.env` keys: `GROQ_API_KEY`, `CASCADE_LLM_REASONING_EFFORT` (default `"low"`), `VAD_STOP_SECS` (default `0.25`), `PIPER_MODEL_DIR`, `ENABLE_FILLER_AUDIO` (default `false`), `FILLER_PHRASES`.
  - Extended `STT_PROVIDER` and `CASCADE_LLM_PROVIDER` with `groq`.
  - Added optional `piper_registry` and `filler_bank` kwargs on `PipecatCascadedAdapter.__init__`.
  - No SQLite schema changes.
- **Errors / blockers / open questions:**
  - Live audio/API testing with `GROQ_API_KEY`, `pipecat-ai[groq,silero,piper]`, and `piper-tts` has not been run in this container (no audio hardware, no `pipecat-ai`, no `uv`/`ruff`).
- **Recommended next step:**
  - On Arch Linux or Pi 4B, install `uv sync --extra cascaded-groq`, configure `VOICE_PIPELINE_MODE=cascaded`, `GROQ_API_KEY`, `STT_PROVIDER=groq`, `CASCADE_LLM_PROVIDER=groq`, `TTS_PROVIDER=piper` (optionally `AUDIO_OUTPUT_SAMPLE_RATE=22050` and `ENABLE_FILLER_AUDIO=true`), run `uv run care-assistant --check`, and benchmark live end-to-end latency and CPU usage vs. Gemini Live.

---

### 2026-12-28T10:15-08:00 — Agent B (Architect) — Renamed voice pipeline modes to `unified` and `segmented`
- **Branch:** `main` (current workspace)
- **Files touched:**
  - `care_assistant/core/config.py`, `care_assistant/core/entrypoint.py`
  - `care_assistant/voice/pipecat_cascaded.py`, `care_assistant/voice/pipecat_gemini.py`
  - `.env.example`, `pyproject.toml`, `PLAN.md`, `README.md`
  - `tests/test_phase4e_cascaded.py`, `tests/test_groq_piper_cascaded.py`, `HANDOFF_LOG.md`
- **What changed:**
  - Renamed `VOICE_PIPELINE_MODE` values from `gemini_live` / `cascaded` to `unified` (default) / `segmented` across config validation, CLI `--check`/startup output, `.env.example`, docs, and tests.
  - Renamed `cascaded-groq` optional extra in `pyproject.toml` to `segmented-groq`.
  - Updated `test_groq_piper_cascaded.py` and `test_phase4e_cascaded.py` accordingly.
- **Interface / `.env` / SQLite schema changes:**
  - `VOICE_PIPELINE_MODE` now accepts `unified` (default) or `segmented`.
  - `pyproject.toml` extra renamed from `cascaded-groq` to `segmented-groq`.
  - No SQLite schema changes.
- **Errors / blockers / open questions:**
  - None (all unit tests pass).
- **Recommended next step:**
  - Use `VOICE_PIPELINE_MODE=unified` or `VOICE_PIPELINE_MODE=segmented` in local `.env` and install `uv sync --extra segmented-groq` for the Groq + Silero + Piper stack.

---

### 2026-12-28T21:00-08:00 — Agent B (Architect) — Completed 6-pillar Memory Assistant v7 upgrade & CVLT frontend alignment
- **Branch:** `main` (current workspace)
- **Files touched:**
  - `.env.example`, `care_assistant/core/config.py`, `care_assistant/core/prompts.py`, `prompts/tier_coach.md`, `prompts/tier_helper.md`, `prompts/tier_caretaker.md`
  - `care_assistant/memory/sqlite_store.py` (Schema v7: `app_settings`, `scheduled_checkins`, `care_checklists`, dynamic columns on `caregiver_review_items`)
  - `care_assistant/analysis/post_session.py`, `care_assistant/assessments/cvlt_scorer.py`, `assessments/cvlt_style_v1.json`, `care_assistant/assessments/analyzer.py`, `care_assistant/assessments/tools.py`
  - `care_assistant/scheduler/adaptive.py`, `care_assistant/tools/home_commands.py`, `care_assistant/voice/pipecat_gemini.py`, `care_assistant/voice/pipecat_cascaded.py`, `care_assistant/display/web.py`, `care_assistant/core/orchestrator.py`, `care_assistant/web/server.py`, `care_assistant/core/entrypoint.py`
  - `index.html`, `src/types.ts`, `src/lib/api.ts`, `src/lib/previewData.ts`, `src/App.tsx`, `src/components/OverviewView.tsx`, `src/components/PersonalizationView.tsx`, `src/components/MemoryReviewView.tsx`, `src/components/CalendarView.tsx`, `src/components/CoachGamesPanel.tsx`, `src/components/AssessmentsView.tsx`, `src/components/TabletScreen.tsx`
  - `tests/test_v7_features.py`, `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - Grouped all provider API keys at the top of `.env.example` with `${VAR}` expansion and `CARE_TIER` + `TTS_PROVIDER=polly` support in `config.py`.
  - Upgraded the caregiver dashboard to **Memory Assistant** with dynamic review containers (`fact_candidate`, `event_claim` without Reject, `observation_concern` with custom options + follow-up question), categorized **Personalization** tabs, and a **Calendar & Check-Ins** manager with 14-day frequency tracking, routine auto-adjustment, and live-context question/instruction injection.
  - Added a distraction-free **Live Transcript Only** tablet view + manual **`Continue`** button (`assessment_continue`) gating CVLT recall turns cleanly, and aligned `AssessmentsView.tsx` + `previewData.ts` with canonical `cvlt_scorer.py` metrics (`trials_1_5_total`, `list_b_interference_count`, `long_delay_retention_pct`, `primacy_total`/`middle_total`/`recency_total`, and array `phase_breakdown`).
  - Added **Coach**, **Helper**, and **Caretaker** selectable product tiers backed by SQLite `app_settings`, tier prompts, Coach brain games (`Number Span` & `N-Back` saved to `assessment_scores`), and Helper interactive checklists (`show_checklist`).
- **Interface / `.env` / SQLite schema changes:**
  - SQLite `SCHEMA_VERSION = 7` (`app_settings`, `scheduled_checkins`, `care_checklists`, and `item_type`/`follow_up_question`/`custom_options_json`/`caregiver_response_label` on `caregiver_review_items`).
  - Added `.env` keys: `CARE_TIER`, centralized provider secrets (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `DEEPGRAM_API_KEY`, `ASSEMBLYAI_API_KEY`, `CARTESIA_API_KEY`, `ELEVENLABS_API_KEY`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`).
  - Added API routes: `GET/POST /api/settings/tier`, `GET /api/calendar`, `POST /api/checkins`, `POST /api/checkins/<id>/update`, `DELETE /api/checkins/<id>`, `POST /api/calendar/auto-adjust`, `GET/POST /api/checklists`, `POST /api/checklists/<id>/toggle`, `DELETE /api/checklists/<id>`, `POST /api/games/score`.
- **Errors / blockers / open questions:**
  - Verified offline with `python3 -m unittest discover -s tests`, `python3 -m compileall`, `compile_applet`, and `lint_applet`. Live microphone/speaker hardware, third-party LLM/STT/TTS calls, and browser preview on tablet/desktop remain to be verified manually.
- **Recommended next step:**
  - Run `uv run pytest && uv run ruff check .` and preview the Memory Assistant dashboard + Tablet Screen (`npm run build && uv run care-assistant --dry-run`) on target hardware.


---

### 2026-12-28T21:40-08:00 — Agent B (Architect) — Expanded Brain Lab tests, SaaS tier authority pruning & workspace onboarding
- **Branch:** `main` (current workspace)
- **Files touched:**
  - `prompts/tier_coach.md`, `prompts/tier_helper.md`, `prompts/tier_caretaker.md`
  - `care_assistant/memory/tools.py`, `care_assistant/memory/sqlite_store.py`, `care_assistant/core/orchestrator.py`, `care_assistant/core/entrypoint.py`, `care_assistant/web/server.py`
  - `src/types.ts`, `src/lib/api.ts`, `src/lib/previewData.ts`, `src/App.tsx`, `src/components/AccountSetupModal.tsx`, `src/components/BrainLabView.tsx`, `src/components/CoachGamesPanel.tsx`, `src/components/OverviewView.tsx`, `src/components/PersonalizationView.tsx`, `src/components/CalendarView.tsx`, `src/components/AssessmentsView.tsx`, `src/components/TabletScreen.tsx`
  - `tests/test_v8_tier_authority.py`, `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - **Voice & Memory Authority Split:** Updated `build_memory_tools` (`allow_direct_fact_writes`), `SessionOrchestrator.tool_factory`, and `entrypoint.py` so `coach` and `helper` users hold live write authority (`upsert_patient_fact`, `delete_patient_fact`), omit dementia caregiver guidance/check-in notes/review queue generation (`caregiver_review_items` suppressed outside `caretaker`), and rewrite `prompts/tier_coach.md` + `prompts/tier_helper.md` for crisp direct/accountable behavior. Kept `caretaker` strictly locked to read-only `patient_facts` + `propose_memory_candidate`.
  - **6-Game Cognitive & Brain Lab Suite:** Expanded `CoachGamesPanel.tsx` and `/api/games/score` to support `dual_n_back` (1–3 Back spatial + spoken letter), `n_back` (1–3 Back), `number_span` (Forward & Backward), `stroop` (color-word interference + RT/cost), `trail_making` (Part A 1–16 & Part B alternating 1-A-2-B…8-H), and `go_no_go` (impulse & reaction sprint), paired with a dedicated `BrainLabView.tsx` benchmark and trend dashboard.
  - **Production SaaS Workspace & Onboarding:** Removed `Tablet Screen` from primary navigation and replaced `"Open Tablet View"` header CTA with `Account & Plan` (`AccountSetupModal` backed by `/api/settings/account` or `localStorage`), pruned nav/cards/widgets strictly by tier across `App.tsx`, `OverviewView.tsx`, `PersonalizationView.tsx`, and `CalendarView.tsx`, and added `DELETE /api/memory/facts?key=...`. Kept `?view=tablet` and subtle footer preview link for hardware kiosk verification.
- **Interface / `.env` / SQLite schema changes:**
  - Added `allow_direct_fact_writes`, `include_unverified_review_tools`, and `fact_source` kwargs to `build_memory_tools` (default `allow_direct_fact_writes=False` preserves Phase 2 safety contract).
  - Added `tool_factory: Callable[[str], Sequence[Any]] | None` on `SessionOrchestrator`.
  - Added `delete_patient_fact`, `get_account_profile`, and `set_account_profile` on `SQLiteMemoryStore`.
  - Added API routes: `GET/POST /api/settings/account`, `DELETE /api/memory/facts?key=...`, and extended `/api/games/score` allowed types (`dual_n_back`, `n_back`, `number_span`, `stroop`, `trail_making`, `go_no_go`).
- **Errors / blockers / open questions:**
  - Verified offline via `python3 -m unittest discover -s tests`, `python3 -m compileall`, `compile_applet`, and `lint_applet`. Live microphone/speaker hardware and live cloud SaaS multi-tenant auth/WebRTC calling remain outside offline container scope.
- **Recommended next step:**
  - Decide on cloud infrastructure options (hosted auth/Postgres vs local SQLite hub sync, Stripe billing, WebRTC TURN/LiveKit for video calling, and wearable/push integrations) and run hardware audio verification when deploying on device.

---

### 2026-12-31T16:52-08:00 — Agent B (Architect) — Focus Caretaker mode with Coach/Helper features, solid whole-body orb, waveform mouth sync & state isolation
- **Branch:** `main` (current workspace)
- **Files touched:**
  - `care_assistant/voice/observer.py`, `care_assistant/voice/pipecat_gemini.py`, `care_assistant/voice/pipecat_cascaded.py`, `care_assistant/display/composite.py`, `care_assistant/display/web.py`, `care_assistant/core/entrypoint.py`, `care_assistant/core/orchestrator.py`
  - `src/types.ts`, `src/lib/api.ts`, `src/lib/mascotRig.ts`, `src/components/JellyMascot.tsx`, `src/components/TabletScreen.tsx`, `src/App.tsx`, `src/components/AccountSetupModal.tsx`, `src/components/OverviewView.tsx`, `src/components/CalendarView.tsx`
  - `tests/test_voice_observer.py`, `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - **Waveform Mouth Sync & Speech/Thinking Mutual Exclusion:** Added `pcm16_to_normalized_level` + throttled `on_audio_level` SSE (`audio_level`) streaming from `TranscriptAndAudioTracker` -> `WebDisplayAdapter.show_audio_level`, paired with strict guards in `observer.py`, `pipecat_gemini.py`, `pipecat_cascaded.py`, `entrypoint.py`, and `web.py` preventing `LLMFullResponseStartFrame`, tool status cues, or stale user transcripts from flipping `RESPONDING` into `PROCESSING` while speaking or draining audio. Zeroed `audio_level` automatically whenever leaving `RESPONDING`.
  - **Solid Whole-Body Orb & Reactive Mouth (`mascotRig.ts`, `JellyMascot.tsx`, `web.py`):** Removed erratic radial perimeter spring-mass waves so the orb renders cleanly and bounces/squashes/leans as one cohesive solid body. Synced mouth dimensions/opening directly to live `audio_level` RMS waveforms (keeping synthetic cadence only in offline preview) and ensured thinking dots/ring never render while talking, with a calm closed mouth during `processing`.
  - **Focused Caretaker Mode + Shared Features:** Greyed out/disabled `Coach` and `Helper` plan selectors in `App.tsx` and `AccountSetupModal.tsx` (keeping backend tier logic/tests intact), brought `Brain Lab` (`brain_lab` nav + Quick-Launch Drills + best scores) and Interactive Routine Checklists (`OverviewView`, `CalendarView`, `TabletScreen`, and Caretaker `show_checklist` tool access) into Caretaker mode while preserving Caretaker's read-only `patient_facts` guardrails.
- **Interface / `.env` / SQLite schema changes:**
  - Added optional `show_audio_level(level)` on display adapters, `on_audio_level` on voice adapters, and `"audio_level"` field/SSE event in `WebBridgeState` / `LiveSnapshot`.
  - No `.env` or SQLite schema changes.
- **Errors / blockers / open questions:**
  - Verified offline via `python3 -m unittest discover -s tests`, `python3 -m compileall`, `npm run build`, and `lint_applet`. Live speaker playback / real microphone audio waveform timing still requires manual verification on target hardware (`pipecat` is not installed in this container).
- **Recommended next step:**
  - Run live voice test on Arch Linux / Raspberry Pi 4B (`npm run build && uv run care-assistant --dry-run` and live audio session) to tune waveform mouth sensitivity (`pcm16_to_normalized_level`) and verify talking/thinking transitions on real TTS output.

---

### 2026-12-31T17:11-08:00 — Agent B (Architect) — Fixed tools UnboundLocalError during orchestrator startup
- **Branch:** `main` (current workspace)
- **Files touched:**
  - `care_assistant/core/entrypoint.py`, `tests/test_assessments_and_demo.py`, `HANDOFF_LOG.md`
- **What changed:**
  - Fixed `UnboundLocalError: cannot access local variable 'tools' where it is not associated with a value` in `care_assistant/core/entrypoint.py` by initializing `tools: list[LiveToolSpec] = []` prior to conditional assessment tool registration and removing the conflicting late assignment.
  - Added unit test `test_create_orchestrator_with_demo_web_and_assessments` in `tests/test_assessments_and_demo.py` verifying full orchestrator initialization with assessments, demo mode, web display, and memory enabled.
- **Interface / `.env` / SQLite schema changes:**
  - None.
- **Errors / blockers / open questions:**
  - Verified offline via `python3 -m unittest discover -s tests` (118 tests passed), `compile_applet`, and `lint_applet`.
- **Recommended next step:**
  - Pull latest changes on Arch Linux and re-run `uv run care-assistant --demo --web`.


---

### 2027-01-01T00:00+00:00 — Arena Agent — Fixed missing transcript spaces, streaming on-screen dialog, hidden scrollbars & new-session dialog reset
- **Branch:** `arena/55783518-voice-assistant`
- **Files touched:**
  - `care_assistant/voice/observer.py`
  - `care_assistant/voice/pipecat_gemini.py`
  - `care_assistant/voice/pipecat_cascaded.py`
  - `care_assistant/display/web.py`
  - `src/App.tsx`, `src/components/TabletScreen.tsx`
  - `tests/test_voice_observer.py`, `tests/test_home_and_speech.py`, `tests/test_phase4.py`, `tests/test_phase5a_web_display.py`
  - `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - **Root cause of `"I’macalmcompanion..."`:** `_join_text_delta` was a no-op stub — both branches returned `buffer + chunk`. Gemini Live streams word-sized `outputTranscription` chunks that sometimes omit the leading space, so every word boundary was glued. Rewrote it to insert a single space at word seams (`insert_spaces=True`, default) while leaving chunks with existing whitespace, closing punctuation, contractions (`I'` + `m`), decimals (`3.` + `5`), hyphenated compounds, and unspaced scripts (CJK/Thai) untouched. Cumulative snapshots (`chunk.startswith(buffer)`) replace the buffer instead of doubling.
  - `TranscriptAndAudioTracker.record_assistant_text(text, *, insert_spaces=True)` now emits live `streaming=True` turns as chunks arrive, keeps whitespace-only chunks for joining, and only suppresses identical consecutive chunks arriving within 50 ms (parallel frame-type duplicates) so genuine repeats like `"no no"` survive.
  - **Cascaded pipeline:** `_WholeTurnTextBufferProcessor` and `_SpeechTextSanitizerProcessor` feed every LLM token chunk into the tracker with `insert_spaces=False` (token streams already carry leading spaces), and `_build_output_observer(..., record_text_frames=False)` ignores TTS `TTSTextFrame` re-emissions so cascaded transcripts are never doubled. The observer is now created after the text processors so the flag reflects whether they exist.
  - **Streaming on-screen dialog:** `WebBridgeState.append_turn` merges streaming deltas into the last turn and emits the merged entry; `WebDisplayAdapter.show_transcript` does the same (previously appended each delta as a separate row); the standalone kiosk fallback HTML (`_default_kiosk_html`) now renders a rolling 6-turn dialog with speaker labels + streaming cursor instead of a single caption line.
  - **Hidden scrollbars + auto-scroll:** `TabletScreen.tsx` transcript/assessment/side-panel containers use `.no-scrollbar`; auto-scroll now pins `scrollTop = scrollHeight` on every text change (removed `scrollIntoView`, which could scroll the outer page); turn keys no longer remount on every streaming delta; kiosk fallback keeps its hidden-scrollbar caption and auto-scrolls.
  - **New conversation = new dialog:** fixed `WebBridgeState.update_status` (captured `previous_state` before overwriting it — the wake-from-`IDLE`/`ENDED` clear never fired), plus clearing on session-id change in `WebBridgeState.append_turn`, `WebDisplayAdapter.show_transcript`, `WebDisplayAdapter.show_status`, and `App.tsx`'s `onTranscript` handler.
  - Fixed missing `TranscriptTurn` type import in `src/App.tsx` (was a `tsc` error from the partial streaming edit).
- **Interface / `.env` / SQLite schema changes:**
  - `TranscriptTurn.metadata["streaming"] = True/False` on live/finalized turns (already typed as optional `streaming?: boolean` on `LiveSnapshot.recent_turns` entries).
  - `record_assistant_text` gained keyword-only `insert_spaces: bool = True`; `_build_output_observer` gained keyword-only `record_text_frames: bool = True`.
  - No `.env` or SQLite schema changes.
- **Errors / blockers / open questions:**
  - Fixed the 4 failing tests left by the partial edit (`test_transcript_deduplication_and_text_only_warning`, `test_assistant_dedup_survives_response_started`, `test_tracker_deduplicates_assistant_chunks_and_final_hook_and_allows_repeated_user_reply`, `test_web_bridge_clears_recent_turns_on_new_session`) by updating them to the streaming contract and fixing the `update_status` previous-state bug.
  - `python3 -m unittest discover -s tests` → 126 tests OK; `npm run lint` (tsc --noEmit) and `npm run build` clean; kiosk fallback JS verified with `node --check`.
  - Live Gemini Live audio + browser/tablet verification still pending on hardware (`pipecat` is not installed in this container).
- **Recommended next step:**
  - Pull the branch on Arch Linux and run a short live voice session (`uv run care-assistant --demo --web` or the real pipeline) to confirm spoken/transcribed text now keeps spaces and streams onto the tablet screen, then verify that ending and restarting a session starts a fresh dialog.

---

### 2027-01-01T02:30+00:00 — Arena Agent — One line per turn (not per word), thank-you ghost filter, clear-on-end + fresh LLM context, scrollbars fully hidden
- **Branch:** `arena/55783518-voice-assistant`
- **Files touched:**
  - `care_assistant/core/events.py` (new `same_dialog_turn` helper)
  - `care_assistant/core/orchestrator.py` (`handle_transcript` merges by turn id)
  - `care_assistant/voice/observer.py` (user streaming buffer + turn ids + thank-you filter)
  - `care_assistant/voice/pipecat_gemini.py`, `care_assistant/voice/pipecat_cascaded.py` (aggregator hook → `record_user_turn_final`, flush user turn on stop)
  - `care_assistant/display/web.py` (`_merges_into_previous_turn`, clear-on-end, `recent_turns` in status events, kiosk render/scrollbars)
  - `src/App.tsx`, `src/lib/api.ts`, `src/types.ts`, `src/components/TabletScreen.tsx`, `src/components/AccountSetupModal.tsx`, `src/components/AssessmentsView.tsx`, `src/components/OverviewView.tsx`, `src/index.css`
  - `tests/test_voice_observer.py`, `tests/test_phase4.py`, `tests/test_phase5a_web_display.py`, `tests/test_home_and_speech.py`
  - `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - **Root cause of "one line per word":** the *user* side of the dialog was never streamed. Gemini Live pushes user speech as word-sized `TranscriptionFrame`s, and `record_user_transcript` emitted a fresh finalized turn per chunk, so every word became its own row (the assistant side was already merged). `TranscriptAndAudioTracker` now buffers user speech exactly like assistant speech: `record_user_transcript` appends to a buffer with `_join_text_delta` and re-emits the same `streaming` turn (same `turn_id`), and `flush_user_turn()` finalizes it when the assistant starts responding, the aggregator reports `on_user_turn_stopped` (`record_user_turn_final`), the state returns to `IDLE`/`ENDED`/`PAUSED`, or the voice session stops.
  - **Turn ids:** every streamed turn carries `metadata["turn_id"]` (`"user-1"`, `"assistant-2"`, ... minted per session tracker). `_merges_into_previous_turn` (in `display/web.py`), `App.tsx`'s `onTranscript` and the new `same_dialog_turn` (in `core/events.py`, used by `SessionOrchestrator.handle_transcript`) merge chunks by `turn_id` into the single last row of that turn, falling back to the `streaming` flag only for legacy producers without ids. A finalized row is therefore never re-merged with a *different* turn, and a 4-word utterance renders as exactly one row.
  - **Thank-you filter restored/strengthened:** `clean_whisper_transcript` now strips the trailing ghost phrase from *any* message, including a message that is only the ghost (`"Thank you."` → `""`, so nothing is emitted to the LLM/memory/transcript at all). `"I like tea. Thank you."` → `"I like tea."`, `"Thank you. Thank you."` → `""`, while genuine sentences containing the words (`"Thank you for the soup, I really liked it."`) are preserved. Applies to the user speech path only — assistant output is never filtered.
  - **Ending / restarting a chat clears the dialog:** `WebBridgeState.update_status` and `WebDisplayAdapter.show_status` clear `recent_turns` on `IDLE`/`ENDED` as well as on a new `session_id` or wake-from-idle transition; `App.tsx`'s `onStatus` clears whenever the state is `idle`/`ended` or a new session appears, and otherwise renders the server rows. `WebBridgeState` status SSE events now carry `recent_turns`, so every client (React tablet, standalone kiosk HTML) renders the server's dialog instead of its own stale copy. The standalone kiosk HTML also keeps the last dialog across non-transcript events and drops it on `idle`/`ended` or session change.
  - **Fresh LLM chat per conversation:** confirmed that each session already builds a brand-new `GeminiLiveLLMService`, `LLMContext`/`LLMContextAggregatorPair` (`_build_context_aggregators`, one call per `voice.start`) and `TranscriptAndAudioTracker`, with `_turns` reset in `_start_session` — so context length stays bounded per chat; added a regression test asserting each call returns a distinct context and that turns do not leak across chats.
  - **Scrollbars:** hidden globally in the React app (`src/index.css`: `scrollbar-width: none` on `html/body`, `*::-webkit-scrollbar { width:0; height:0; display:none }`) instead of only on a couple of panels, plus `no-scrollbar` added to every remaining scroll container (`App.tsx` nav, `AccountSetupModal`, `AssessmentsView`, `OverviewView` tables) and in the kiosk HTML (`html, body` + `*::-webkit-scrollbar`, `body { overflow-y: hidden }`).
- **Interface / `.env` / SQLite schema changes:**
  - `TranscriptTurn.metadata` gains `turn_id` (string, optional). `WebBridgeState.snapshot`/`append_turn` and `WebDisplayAdapter.snapshot`/`show_transcript` rows include `turn_id` (`null` when absent) and `session_id`; the `status` SSE event gains `recent_turns: [...]`; the `WebDisplayAdapter` snapshot gains `session_id`.
  - New tracker methods: `flush_user_turn()` (async → str), `record_user_turn_final(text)`; new helper `care_assistant.core.events.same_dialog_turn(previous, current)`; `src/types.ts` `TranscriptTurn.turn_id?: string | null`, `LiveEventHandlers.onStatus` payload gains optional `recent_turns`.
  - No `.env` or SQLite schema changes.
- **Errors / blockers / open questions:**
  - Three pre-existing tests encoded the old "user turns are never streaming / thank-you-only utterance is kept" contract and were updated to the new one (`test_clean_whisper_transcript_strips_trailing_ghost_only`, `test_transcript_deduplication_and_text_only_warning`, `test_tracker_deduplicates_assistant_chunks_and_final_hook_and_allows_repeated_user_reply`); no streaming behavior was suppressed to make them pass.
  - `python3 -m unittest discover -s tests` → 134 tests OK; `python3 -m compileall -q care_assistant tests` OK; `npm run lint` (tsc --noEmit) clean; `npm run build` OK; kiosk fallback JS verified with `node --check`; live SSE harness confirms the `/api/events` snapshot carries exactly 2 merged rows (1 user, 1 assistant) with `turn_id`s and `streaming: false` after finalize.
  - `uv run pytest` / `uv run ruff` still unavailable in this container (no `uv`, `pytest`, `ruff`, `pipecat`) — Python checks are `python3 -m unittest discover -s tests` + `compileall`. Live Gemini Live audio verification still needs the device.
- **Recommended next step:**
  - On the device, run a live session and confirm: user speech renders as one growing line per utterance, assistant replies likewise, saying "thank you" alone produces no transcript row and no LLM turn, ending the chat clears the screen, and a new chat starts with no visible old dialog (fresh LLM context).

---

### 2027-01-01T03:05+00:00 — Arena Agent — Fix Groq "tool call validation failed" by generating the tool list from the live tool specs
- **Branch:** `arena/55783518-voice-assistant`
- **Files touched:**
  - `care_assistant/core/prompts.py` (`build_tool_catalog`, `append_tool_catalog`)
  - `care_assistant/core/orchestrator.py` (append the catalog in `_start_session`)
  - `care_assistant/voice/observer.py` (`report_error` hint for tool-validation failures)
  - `prompts/persona.md` (dropped the hard-coded tool list)
  - `tests/test_phase1.py`, `tests/test_phase4.py`, `tests/test_phase4e_cascaded.py`
  - `PLAN.md`, `HANDOFF_LOG.md`
- **Symptom:** `GroqLLMService#0 exception: Error during completion: Tool call validation failed: tool call validation failed: attempted to call tool 'show_images' which was not in [request.tools]` → `ErrorFrame` → turn aborted in `[PROCESSING] — Model preparing response...`.
- **Root cause:** the prompt advertised tools that are not (always) registered. `prompts/persona.md` hard-coded `go_home, play_music, show_videos, show_gallery, search_images, tell_joke, set_timer, get_local_weather, lookup_web_topic`, but `search_images`/`get_local_weather`/`lookup_web_topic` only exist when `ENABLE_WEB_SEARCH=true` (default `false`), while `show_checklist`, `end_conversation` and the memory tools were never listed. With a drifting list the model invented a blended name (`show_images` = `show_gallery` + `search_images`), and Groq validates tool-call names server-side, so the whole completion fails. (Gemini Live tolerated the same drift, which is why this only surfaced on the cascaded/Groq path.)
- **What changed:**
  - New `core/prompts.py::build_tool_catalog(tools)` renders an `## Available tools` section from the **live** `LiveToolSpec`s (exact backticked names + descriptions) with an explicit instruction to use exact names, never invent/rename one, and never call a tool that is not listed. `append_tool_catalog(prompt, tools)` appends it (no-op with no tools).
  - `SessionOrchestrator._start_session` now appends the catalog **after** the session tools are resolved, so every feature-flag/tier combination advertises exactly what is registered. Verified in `tests/test_phase4.py::test_orchestrator_prompt_includes_the_live_tool_catalog`.
  - `prompts/persona.md` no longer hard-codes tool names (it points at the `Available tools` section instead), so the list can never drift again.
  - `TranscriptAndAudioTracker.report_error` appends an actionable hint when the provider reports a tool-validation failure.
  - New `tests/test_phase4e_cascaded.py::test_every_live_tool_is_advertised_registered_and_listed_in_the_prompt` proves, for the full home + web-search tool set, that (1) the provider-facing schema advertises every name, (2) `register_function` registers a callback for every name, (3) the prompt catalog lists exactly those names and no others, and (4) every registered callback runs and returns a dict result. Also ran each handler by hand: all 10 tools return normal results (`go_home`, `play_music`, `show_videos`, `show_gallery`, `tell_joke`, `set_timer`, `show_checklist`, `get_local_weather`, `lookup_web_topic`, `search_images`; the only `error` keys are legitimate "missing required argument" responses).
- **Interface / `.env` / SQLite schema changes:** none. New helpers only (`build_tool_catalog`, `append_tool_catalog`); the system prompt gains a trailing `## Available tools` section.
- **Errors / blockers / open questions:**
  - No new failures; full suite `python3 -m unittest discover -s tests` → 139 tests OK, `python3 -m compileall -q care_assistant tests` OK.
  - A determined model can still emit an invented name occasionally; there is no way to make Groq accept a name that is not in `request.tools`. A possible follow-up (not implemented, deliberately) is a one-shot retry of the completion with a corrective system note on tool-validation errors — skipped because the failure can happen mid-stream and a retry would duplicate already-emitted text.
  - Live verification on the device (Groq + cascaded) still pending; `pipecat`/`uv` are not installed in this container.
- **Recommended next step:**
  - Re-run the live Groq session that produced the `show_images` error and confirm tool turns complete; if a model still invents a name, consider the mid-stream retry or lowering `CASCADE_LLM_REASONING_EFFORT` further.

---

### 2027-01-01T05:20+00:00 — Arena Agent — Button-driven assessment pacing (Next/Done + stepper) and tool-failure recovery
- **Branch:** `arena/55783518-voice-assistant`
- **Files touched:**
  - `care_assistant/assessments/tools.py` (`_phase_progress`, `_with_done_hint`, `_GATE`, `release_assessment_gate`, `_speaker_says_done`, refuse-to-advance in `_advance_assessment_phase`)
  - `care_assistant/core/orchestrator.py` (`assessment_next`, `assessment_continue` opens the gate, sharpened default prompt)
  - `care_assistant/voice/observer.py` (`on_error` hook, `report_error` + stall recovery, `LISTENING` after a stalled `PROCESSING`)
  - `care_assistant/voice/pipecat_cascaded.py` (`_on_tracker_error` spoken apology), `care_assistant/voice/pipecat_gemini.py` (`_on_tracker_error` nudge, `_with_tool_failure_guidance`)
  - `src/components/TabletScreen.tsx`, `src/types.ts`, `src/App.tsx` (phase stepper, hard-coded Next/Done buttons, preview fixture)
  - `care_assistant/display/web.py` (kiosk `Next`/`Done` button + phase stepper chips)
  - `tests/test_phase5cd_and_phase6.py`, `tests/test_v7_features.py`, `tests/test_voice_observer.py`, `tests/test_phase4e_cascaded.py`, `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - **Assessment pacing is now button-driven.** `_emit_phase_display` / `_read_phase_words_timed` payloads carry `assessment_buttons: {next: true, done: true}`, `phase_index`, `phase_total` and `phase_steps` (labels), and every instruction ends with "Press Done when you are finished." The tablet (React app + fallback kiosk HTML) renders a phase stepper and a single big hard-coded button: `Next` (locked with "Listening to instructions…" while the model is `responding`/`processing`/`connecting`), flipping to `Done` as soon as the speaker has produced a user turn in this phase. `Next` sends `assessment_next` (no model nudge, the hold stays on so the model cannot interrupt the recall); `Done` sends `assessment_continue` (releases the hold, opens the advance gate, nudges the model to advance).
  - **The model can no longer advance early or stall waiting.** New module-level `_GATE` in `assessments/tools.py`: while a phase is held the model's `advance_assessment_phase` returns `{advanced: false, waiting_for_speaker: true, instruction: …}` instead of advancing. The gate opens only when the Done button is pressed (`orchestrator._release_assessment_gate` → `release_assessment_gate()`), when the run is cleared, or when the speaker explicitly says they are done (`_speaker_says_done` scans the phase's user turns — voice-only escape hatch so a session without a tablet can never deadlock).
  - **Failed tool calls / stalled turns no longer produce silence.** `pipecat_gemini.py::_with_tool_failure_guidance` appends a `note` to any tool result carrying `error`, telling the model to say in one sentence what went wrong and keep going. `TranscriptAndAudioTracker` gained an `on_error` callback: `report_error` and the `response_warn_s` stall path invoke it, and a stalled `PROCESSING` turn now returns to `LISTENING` instead of hanging forever. Cascaded mode speaks a short apology through `TTSSpeakFrame` ("Sorry, that tool did not work just now. Could you say that again?") throttled to one per 20s; Gemini Live injects a user nudge ("Something went wrong on your side just now…") so the model explains and continues.
- **Interface / `.env` / SQLite schema changes:** none. New client actions `assessment_next` (no-op besides UI state + notice) and `assessment_continue` (unchanged wire name, now also opens the assessment gate). Scene payload gains `assessment_buttons`, `phase_index`, `phase_total`, `phase_steps`. New tracker constructor arg `on_error` (default `None`).
- **Errors / blockers / open questions:**
  - Full suite `python3 -m unittest discover -s tests` → 144 tests OK; `python3 -m compileall -q care_assistant tests` OK; `npm run lint` + `npm run build` OK; `node --check` on the kiosk script OK. `uv`/`pytest`/`ruff` still unavailable in this container.
  - Updated `test_status_transitions_and_no_response_warning`: a stalled turn now emits `LISTENING` before the later `RESPONDING`.
  - Still not verifiable here: real Pipecat runtime behaviour (tool-result `note` propagation through the Gemini Live adapter, `TTSSpeakFrame` apology audibility, the advance gate on a live tablet).
  - In `VOICE_PIPELINE_MODE=unified` the model still reads the CVLT word list itself (no hardware-timed `speak_timed_sequence`); the new gate + buttons fix pacing/advancement but not word spacing, which needs the segmented pipeline.
- **Recommended next step:**
  - On the device, start a CVLT run and confirm: the `Next` button stays locked while the instructions are being read, unlocks when they finish, the speaker's words appear live, `Done` advances exactly one phase, and the model never advances on its own. Then force a tool failure (e.g. a bogus tool name or a failing search) and confirm the assistant says what went wrong instead of leaving dead air.

---

### 2027-01-01T05:10+00:00 — Arena Agent — Frontend bundle staleness guard, CVLT intro-before-list, Brave image search gating
- **Branch:** `arena/55783518-voice-assistant`
- **Files touched:**
  - `care_assistant/web/server.py` (`frontend_build_info`, `_inject_stale_bundle_banner`, `maybe_auto_build_frontend`, `GET /api/build`, startup warning)
  - `src/components/TabletScreen.tsx` (build-id stamp + stale-bundle warning)
  - `care_assistant/assessments/tools.py` (phase screen emitted immediately for `read_list` phases; timed reader speaks `instruction_to_speaker` first)
  - `care_assistant/core/entrypoint.py` (`web_lookup_tools_enabled`, web tools registered when `BRAVE_API_KEY` is set)
  - `tests/test_phase5.py`, `tests/test_phase4d_touch_kiosk.py`, `tests/test_voice_observer.py`, `PLAN.md`, `HANDOFF_LOG.md`
- **Symptom (user report):** "Still no buttons… the branch is 4 commits behind main but on main I see the hard coded next/done buttons commit… as soon as it starts it jumps right into the word list… still can't find images of a wombat, Brave records no calls… the agent response is still coming back all staggered."
- **Root cause 1 — the code *is* on main, the browser bundle is not.** `git show origin/main:src/components/TabletScreen.tsx` and `origin/main:care_assistant/assessments/tools.py` both contain the Next/Done button, stepper and `_GATE` code (verified: 12 and 10 matching lines). But `dist/` is **git-ignored**, so `git pull` never updates the React bundle the tablet loads at `http://localhost:8765/?view=tablet&kiosk=1` — the server keeps serving the old `dist/` forever, which explains both "no buttons" and "responses still staggered" (the old bundle predates the one-row-per-turn transcript merge).
- **Root cause 2 — CVLT jumped straight into the word list.** For `read_list=true` phases `_emit_phase_display` deliberately *skipped* the phase screen and the hold, and the phase tool-result hint told the model to call `read_phase_words_timed(run_id)`; an eager model calls it immediately, so the 16 words were spoken before any introduction.
- **Root cause 3 — wombat.** `search_images` was only built when `ENABLE_WEB_SEARCH=true` (`entrypoint.py:362`), so a configured `BRAVE_API_KEY` with the default `false` flag produced no image tool at all: the model talked about searching, Brave logged zero calls.
- **What changed:**
  - `frontend_build_info()` returns `{present, stale, build_id, built_at, source_newer, reason}` by comparing `dist/index.html` (and `dist/assets/*` for the id) against the newest `src/**`/`index.html`/`vite.config.*` mtime (5 s cache). `GET /api/build` exposes it.
  - Served `index.html` gets an injected red banner when stale ("FRONTEND BUNDLE IS OUT OF DATE — run `npm install && npm run build` and restart"), plus a loud startup log/print.
  - `maybe_auto_build_frontend()` runs `npm run build` when the bundle is stale and `node_modules` exists (`WEB_AUTO_BUILD=0` to disable); failures are logged and the old bundle is served as before.
  - Tablet screen shows a tiny `web <build-id>` stamp bottom-left (and "stale bundle — run `npm run build`" when the server reports stale), so the running build is verifiable at a glance.
  - `_emit_phase_display` now always emits the phase screen + hold (including `read_list` phases); `read_phase_words_timed` speaks `instruction_to_speaker` through the timed TTS first (`gap_s=0.6`), then the word list, and its result/instructions tell the model not to read the introduction or the list itself and not to advance until the speaker presses Done.
  - `web_lookup_tools_enabled(settings)` = `enable_web_search or bool(brave_api_key)`; the weather/topic/image tools are registered on either signal, and `--check` prints which one is active.
- **Interface / `.env` / SQLite schema changes:** none required. New `WEB_AUTO_BUILD` env (default on). New endpoint `GET /api/build`. `read_phase_words_timed` now issues **two** timed sequences (intro, then list) — `tests/test_voice_observer.py::test_read_phase_words_timed_and_scene_clear_on_completion` updated accordingly.
- **Errors / blockers / open questions:**
  - Full suite `python3 -m unittest discover -s tests` → 146 tests OK; `compileall`, `npm run lint`, `npm run build`, `node --check` on the kiosk script all OK. `npm install` was needed again (node_modules is not persisted in this container); `package-lock.json` is removed again after install.
  - End-to-end check: served `/api/state` returns the `assessment_neutral` payload with `assessment_buttons {next,done}`, `phase_index 0`, 10 `phase_steps`; served bundle contains "Listening to instructions"/"Done"/"Assessment steps"; `/api/build` reports `stale:false`.
  - "Staggered" responses: with a fresh bundle the server merges streamed assistant chunks into one row (`recent_turns` = 1 row for a 9-chunk turn, verified). If it still looks staggered after rebuilding, it is a different problem (most likely per-chunk TTS) and needs a screenshot.
  - Live device verification still pending (no pipecat/audio/Groq/Brave in this container).
- **Recommended next step:**
  - On the device: `git pull`, then `npm install && npm run build` (the server also auto-rebuilds now — watch for the `*** FRONTEND BUNDLE IS OUT OF DATE ***` warning if it does not), restart, hard-reload `http://localhost:8765/?view=tablet&kiosk=1` and check the bottom-left `web <build-id>` stamp. Then run a CVLT phase (introduction first, then the list, `Next` unlocks after the list) and ask for a wombat photo with `BRAVE_API_KEY` set — Brave should now record the call.

---

### 2027-01-01T06:05+00:00 — Arena Agent — Live key probe, assessment progress bar, transcript refresh, no turn detection in phases, list-paced word reading
- **Branch:** `arena/55783518-voice-assistant`
- **Files touched:**
  - `care_assistant/core/key_probe.py` (new: `probe_keys`, `format_probe_report`), `care_assistant/core/entrypoint.py` (`--check-live`, `web_lookup_tools_enabled` tip)
  - `care_assistant/core/config.py` (`assessment_word_pacing` + validation), `care_assistant/voice/pipecat_cascaded.py` (`build_word_list_text`, `speak_word_list`, hold gate drops turn-detection frames)
  - `care_assistant/assessments/tools.py` (`speak_word_list` preference)
  - `care_assistant/display/web.py` (progress bar, `clear_turns`, clear-on-new-activity), `src/components/TabletScreen.tsx`, `src/App.tsx` (load cutoff)
  - `prompts/persona.md` (image-search instruction), `.env.example`, `README.md`
  - `tests/test_phase5.py`, `tests/test_phase4d_touch_kiosk.py`, `PLAN.md`, `HANDOFF_LOG.md`
- **What changed:**
  - **`uv run care-assistant --check-live`** (new): one real request per configured provider with a PASS/FAIL table and a non-zero exit when a configured provider fails. Probes Groq chat completions, Deepgram `/v1/speak` + `/v1/projects`, Brave images (`?q=wombat&count=1`), Gemini models, OpenAI/Anthropic/ElevenLabs/Cartesia models/voices, plus keyless Open-Meteo. Missing keys are reported as `----` (skipped), network/DNS/TLS failures as `FAIL` with the exception type, HTTP errors with status + body.
  - **Progress bar** replaces the 11 step chips in both the React tablet (`TabletScreen.tsx`) and the Python kiosk (`display/web.py`): one bar, `Step N of M`, no chip row.
  - **Transcript refreshes on new activity:** `WebBridgeState.clear_turns()` and `set_scene()` clear `_recent_turns` when the scene changes or an assessment `phase_id` changes; `App.tsx` also applies a page-load cutoff so a reload never replays the previous conversation. The model context is untouched.
  - **No turn detection during a phase:** `_build_assessment_hold_gate` now also drops `UserStartedSpeakingFrame`/`UserStoppedSpeakingFrame` (VAD variants included) while held — the speaker talks as long as they want and only `Done` ends the turn.
  - **Word lists spoken as one sentence:** `build_word_list_text()` + `PipecatCascadedAdapter.speak_word_list()`; `ASSESSMENT_WORD_PACING=list` (default, comma-separated), `list_pauses` (Deepgram `<#0.7#>`), `timed` (legacy per-word). Fixes the slurring from one TTS request per word.
  - `persona.md` now explicitly tells the model to call the image-search tool when asked for a picture, instead of describing it or claiming it cannot find one.
- **Interface / `.env` / SQLite schema changes:** new `ASSESSMENT_WORD_PACING` (list | list_pauses | timed, default `list`), documented `WEB_AUTO_BUILD` in `.env.example`, new `--check-live` CLI flag. No schema changes.
- **Errors / blockers / open questions:**
  - Full suite `python3 -m unittest discover -s tests` → 151 tests OK; `compileall`, `npm run lint`, `npm run build` OK; `node --check` on the kiosk script OK.
  - The live probes cannot be verified from this sandbox (outbound network is restricted to github/npm/pypi — every probe returns `URLError TLS/SSL` here). Mocked-request tests cover the probe logic and the HTTP-error path.
  - `tests/test_phase1.py::test_persona_prompt_does_not_hardcode_tool_names` forbids backticked tool names in `prompts/persona.md`, so the image instruction points at the generated **Available tools** list instead of naming `search_images`.
- **Recommended next step:**
  - Run `uv run care-assistant --check-live` on the device: it will show exactly which provider rejects the key. Then rebuild the frontend (`npm install && npm run build`, or restart and let the auto-build run), reload the tablet, and run one CVLT phase (progress bar, intro first, list read as one sentence, `Next`/`Done`, no turn detection) and one wombat image request.

---

### 2027-01-01T09:40+00:00 — Arena Agent — Fresh context per assessment phase + short-term action log, sticky Done button, mic mute during media, split transcript/web viewer
- **Branch:** `arena/55783518-voice-assistant`
- **Files touched:**
  - `care_assistant/voice/pipecat_cascaded.py` (`reset_conversation_context`, `trim_conversation_context`, `_maybe_trim_context`, `set_media_playing`, `_media_playing` in the input gate, `set_paused(False)` clears the media mute, transcript hook triggers trimming)
  - `care_assistant/core/orchestrator.py` (`_attach_scene_listener`, `_on_display_scene`, `_set_media_playing`, `reset_conversation_context`, `trim_conversation_context`, `media_playing` client action)
  - `care_assistant/display/web.py` (`WebDisplayAdapter.add_scene_listener`, listeners fired in `show_scene`)
  - `care_assistant/assessments/tools.py` (`on_context_reset`, `_reset_context`, `_phase_log_note`; reset at run start and on every phase advance)
  - `care_assistant/core/entrypoint.py` (passes `voice.reset_conversation_context` into the assessment tools)
  - `src/components/TabletScreen.tsx` (side-panel/transcript split, `webFrameUrl` in-card viewer, sticky `answeredPhases`, `media_playing` reporting + "Mic muted while this plays" pill)
  - `src/App.tsx` (`media_playing` action typing + preview mirror)
  - `tests/test_context_and_media_mute.py` (new, 12 tests), `PLAN.md`, `HANDOFF_LOG.md`
- **Symptom (user report):** CVLT round 2 died with `GroqLLMService#0 exception (openai/_streaming.py:261): Error during completion: Failed to parse tool call arguments as JSON`, which the user attributed to "a massive block of text over time"; the Next/Done button "sometimes swaps, but then comes back"; "sometimes it should stop listening. Like when I pull up a video … it just buffers"; the search-results popup "completely covers the transcript"; and "render webpages in there, so when I press another link I can view the webpage inside".
- **What changed:**
  - **Context cut per phase.** `start_assessment_run` and `advance_assessment_phase` now call `on_context_reset` → `PipecatCascadedAdapter.reset_conversation_context(note)`, which keeps the system prompt and replaces the whole conversation with one compact note built by `_phase_log_note`: protocol id, completed phases with their captured turn counts, and "Now on phase N of M". The run's own memory stays in the SQLite `phase_log`/`exchange_transcript`, only the model's verbatim context is dropped.
  - **Short-term log + mid-phase trim.** A recap note replaces the dropped turns, and the cascaded adapter trims the live context once it exceeds 36 messages (`keep_turns=20`), writing the discarded turns into a single condensed "log of what happened" system message. Trim is skipped while an assessment phase holds, while a timed sequence is playing, and during shutdown.
  - **Sticky Done button.** `TabletScreen` keeps `answeredPhases` per `phase_id`; `assessmentStage` resets only when `phase_id` changes (it previously also reset on `phase_started_at`, so any re-emitted payload — timed word list, status refresh — flipped `Done` back to `Next`).
  - **Mic muted while media plays.** The display adapter exposes `add_scene_listener`; the orchestrator subscribes and calls `voice.set_media_playing(True)` for `video`/`media` scenes. The cascaded input gate (`_build_pause_gate` → `_build_pause_gate(is_paused=lambda: … or self._media_playing or …)`) drops `InputAudioRawFrame`/turn frames, so the mic hears nothing while a video plays; output audio is untouched. The tablet also reports `media_playing` and shows a "Mic muted while this plays — tap to talk" pill; the orchestrator's `media_playing` client action is a no-op without a boolean, and `set_paused(False)` clears the mute because the user explicitly tapped Resume.
  - **Transcript / web card split.** Side panel `max-h-[46vh] lg:max-h-[52vh]` when the transcript is visible (was `lg:max-h-[74vh]`), transcript `lg:mr-auto lg:ml-0 lg:w-[38%] lg:max-w-[38%] lg:max-h-[30vh]` in split mode. Search results gained `View here` (sandboxed iframe, `no-referrer`, `h-[34vh]`) plus `Back to results` / `Open in new tab`, and `webFrameUrl` clears on every scene change.
- **Interface / `.env` / SQLite schema changes:** new `DisplayAdapter.add_scene_listener(callback)` (optional; `SessionOrchestrator` tolerates displays without it), new orchestrator client action `{"type": "media_playing", "playing": bool}`, new `PipecatCascadedAdapter.reset_conversation_context/trim_conversation_context/set_media_playing`, new `build_assessment_tools(..., on_context_reset=…)` argument. No env or schema changes.
- **Errors / blockers / open questions:**
  - Full suite `python3 -m unittest discover -s tests` → **163 tests OK** (151 + 12 new); `npm run lint`, `npm run build`, `compileall` OK. `_GATE` is process-global, so the new assessment test releases it in `tearDown` (otherwise `test_cvlt_phase_gated` and `test_phase4c_scheduler` fail on a held gate).
  - The first attempt wrapped `self.display` in a `_SceneAwareDisplay` proxy — `test_entrypoint_wires_web_touch_actions_to_orchestrator` asserts `isinstance(display, WebDisplayAdapter)`, so the orchestrator now keeps the real display and subscribes via `add_scene_listener` instead.
  - Gemini Live (`VOICE_PIPELINE_MODE=unified`) does **not** get context resetting/trimming yet: it has its own `LLMContext` in `pipecat_gemini.py`; the reset/trim methods are cascaded-only for now.
  - Cannot verify live (no pipecat/audio/Groq/Brave in this sandbox).
  - **The progress bar is not visible on the device because the React bundle is stale** — the bar lives in `dist/`, which is git-ignored. The transcript refresh the user saw is server-side (`WebBridgeState.clear_turns`), which is why one half of the change appeared without a rebuild.
- **Recommended next step:**
  - On the device: `git pull`, then `npm install && npm run build` (or restart and let the auto-build run), restart, and hard-reload `http://localhost:8765/?view=tablet&kiosk=1` — check the bottom-left `web <build-id>` stamp and confirm the `Assessment progress` bar shows. Then: (1) run a CVLT and watch `assessment_tools` reset the context each phase (log line `context reset`), (2) pull up a video and confirm the mic is muted and a "Mic muted while this plays" pill appears, (3) open a search result and confirm the transcript stays visible on the left with the page inside the card, (4) run `--check-live` once to confirm Groq/Deepgram/Brave keys are live.

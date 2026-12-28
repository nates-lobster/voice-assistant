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

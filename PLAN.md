# Project Plan — Proactive Voice-Based Care Assistant

> **Read `AGENTS.md`, this file, and the latest entries in `HANDOFF_LOG.md` before making any edits.**
> Working codename is decoupled via `APP_NAME` in `.env` (default: `care-assistant`). Do **not** hardcode product names across modules, prompts, or filenames.

---

## 1. Current Status

| Phase | Milestone | Status | Primary Owner |
| --- | --- | --- | --- |
| **Phase 0** | Foundation, coordination docs, config, Markdown prompts, minimal interface stubs | Complete | Agent B (Architect) |
| **Phase 1** | Standalone core voice loop (Pipecat + Gemini Live + terminal trigger/display) | Working on Arch Linux (anti-noise tuning added) | Agent B (built here) |
| **Phase 2** | Local SQLite memory, synthetic seed data, async live tool calls | Code Complete (live tool test pending) | Agent B (built here) |
| **Phase 3** | Optional post-session async reasoning hook (e.g., Claude Haiku 5.5) | Code Complete (live check pending) | Agent B (built here) |
| **Phase 4** | Raspberry Pi 4B (`aarch64`) portability + real sensor trigger adapter | Code Complete (Pi hardware validation pending) | Agent B + Agent A |
| **Phase 4A** | Optional offline wakeword trigger (`WakeWordTriggerAdapter`) | Code Complete (live wakeword test pending) | Agent A / Agent B |
| **Phase 4B** | Phase-gated CVLT-style assessment runner, deterministic scorer & memory exercises | Code Complete (live test pending) | Agent B |
| **Phase 4C** | Local cron scheduler, adaptive timing & `ProactivePolicyGate` | Code Complete (sensor/entrypoint wiring pending) | Agent B |
| **Phase 4D** | Touch-to-activate from patient kiosk screen | Code Complete (browser preview pending) | Agent B |
| **Phase 4E** | Optional cascaded STT → LLM → TTS adapter (`VOICE_PIPELINE_MODE=cascaded`) | Code Complete (live provider benchmark pending) | Agent B |
| **Phase 5A** | Localhost/LAN web kiosk bridge (`WebDisplayAdapter` + `CompositeDisplayAdapter`) | Code Complete (live preview pending) | Agent B |
| **Phase 5B** | `sync_outbox` worker, HTTPS sync hub (auth/RBAC) & remote React caregiver dashboard | Backend & Hub Code Complete (remote dashboard/TLS deploy pending) | Agent B |
| **Phase 5C** | Optional web/weather tool (`ENABLE_WEB_SEARCH`) feeding kiosk idle screen | Code Complete (live weather check pending) | Agent B |
| **Phase 5D** | Live `present_screen_choices` tool & CVLT recognition Yes/No cards | Code Complete (live voice test pending) | Agent B |
| **Phase 6** | Caregiver–patient voice/video calling (hooks reserved; media stack undecided) | Protocol Hooks Reserved | Agent B |

---

## 2. Hard Constraints (Off-Limits)

Do **not** violate any of these without explicit project-owner approval and an update to this file:

- **Gemini Live Default + Optional Cascaded Adapter:** Default live voice uses **Pipecat + Gemini Live** single-stream speech-to-speech (`VOICE_PIPELINE_MODE=gemini_live`, `16 kHz` input / `24 kHz` output PCM). An **optional** cascaded STT → LLM → TTS pipeline (`VOICE_PIPELINE_MODE=cascaded`, Phase 4E) is approved *behind the same `VoiceSessionAdapter` Protocol* for exact-paced CVLT word delivery, swappable LLMs/voices, and dedicated STT transcripts — never breaking Gemini Live as the default.
- **Local-First Core, Optional Remote Sync Hub:** The device core voice loop runs standalone on Python 3.10+, `uv` (`pyproject.toml`), and built-in `sqlite3` (single local file under `data/`) with zero required external infrastructure. Multi-device remote caregiver access uses an **optional** thin HTTPS sync hub (caregiver login, device registry, RBAC, outbox sync) gated behind `ENABLE_SYNC=false` — never required for offline voice operation.
- **Standalone Core Loop:** The core voice loop must run cleanly with all optional feature flags disabled.
- **Strictly Non-Diagnostic:** No medical advice, diagnosis, or clinical claims in prompts, tool descriptions, logs, or summaries. Use **synthetic/simulated patient data only**.
- **Async Reasoning Outside Live Loop:** Any post-session LLM (e.g., Claude Haiku 5.5) runs strictly *after* `end_session`. Never place it inside the live audio loop.
- **Cross-Platform Portability:** Dev is Arch Linux (`x86_64`); deployment target is Raspberry Pi 4B (`aarch64`). Hardware dependencies stay behind abstract interfaces with working local terminal/keyboard fallbacks.
- **Secrets & Data Hygiene:** All keys, model names, audio indices, `APP_NAME`, and flags live in `.env`. Never commit `.env` or `data/`.
- **Existing Workspace Files:** Leave starter web template files (`package.json`, `index.html`, `src/`, `vite.config.ts`, `tsconfig.json`) intact unless explicitly tasked with building Phase 5's caregiver dashboard.

---

## 3. Minimal Repository Layout

```text
.
├── PLAN.md                     # Phased roadmap, contracts, checklists (this file)
├── HANDOFF_LOG.md              # Append-only timestamped agent handoff log
├── README.md                   # Quickstart for Arch Linux & Raspberry Pi 4B
├── pyproject.toml              # uv-managed Python 3.10+ project & optional extras
├── .env.example                # Committed env template (secrets blank/placeholder)
├── .gitignore                  # Ignores .env*, data/, *.db, .venv/, __pycache__/
├── prompts/                    # Standalone plain Markdown prompts
│   ├── persona.md              # Warm, calm, patient-friendly conversational persona
│   ├── safety_rules.md         # Non-diagnostic guardrails & escalation phrasing
│   └── cognitive_checkin.md    # Gentle check-in scripts (synthetic-safe)
├── care_assistant/             # Single modular Python package (minimal stubs in P0)
│   ├── core/                   # Settings/flags, event types, prompt loader, entrypoint
│   ├── voice/                  # Pipecat + Gemini Live adapter boundary
│   ├── triggers/               # TriggerAdapter Protocol + terminal fallback stub
│   ├── display/                # DisplayAdapter Protocol + terminal display stub
│   ├── memory/                 # MemoryStore Protocol + SQLite schema/repo stub
│   ├── analysis/               # PostSessionAnalyzer Protocol + no-op stub
│   └── tools/                  # Optional RAG/search tool extension hook
├── scripts/                    # Planned utilities (audio device list, synthetic seed)
├── tests/                      # Unit/contract tests (pytest)
└── data/                       # Runtime SQLite directory (gitignored, created at runtime)
```

---

## 4. Module Interfaces & Contracts

Any change to these signatures, event names, `.env` keys, or SQLite tables **must** be updated here and noted in `HANDOFF_LOG.md`.

### `care_assistant.core.events`
- `SessionEventType` (Enum): `START_SESSION`, `PAUSE_AUDIO`, `END_SESSION`
- `SessionState` (Enum): `IDLE`, `LISTENING`, `RESPONDING`, `PAUSED`, `ENDED`
- `SessionEvent` (dataclass): `event_type`, `source`, `timestamp`, `metadata`
- `TranscriptTurn` (dataclass): `session_id`, `role` (`"user" | "assistant" | "system"`), `text`, `timestamp`, `metadata`

### `care_assistant.core.config`
- `Settings` (dataclass): loaded from `.env` via `load_settings()` with `${VAR}` substitution and centralized top provider keys (`GEMINI_API_KEY`, `GOOGLE_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY`, `DEEPGRAM_API_KEY`, `ASSEMBLYAI_API_KEY`, `CARTESIA_API_KEY`, `ELEVENLABS_API_KEY`, `BRAVE_API_KEY`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `APP_URL`) — exposes `app_name`, `care_tier` (`coach | helper | caretaker`), live voice config (`voice_pipeline_mode`, `stt_provider`, `cascade_llm_provider`, `tts_provider` including `polly`, `turn_detection_mode`), `prompts_dir`, `sqlite_db_path`, feature flags, sensor/wakeword config, post-session hook config, `web_*` settings, `scheduler_*` bounds, `log_level`, `environment`.
- `FeatureFlags` (dataclass): `enable_memory`, `enable_triggers`, `enable_checkins`, `enable_web_search`, `enable_post_session_analysis`, `enable_display_adapter`, `enable_sensor_trigger`, `enable_wakeword`, `enable_assessments`, `enable_web_display`, `enable_scheduler`, `enable_web_dashboard`, `enable_sync`.

### `care_assistant.triggers.base`
- `TriggerAdapter` (`Protocol`):
  - `async start(emit: Callable[[SessionEvent], Awaitable[None]]) -> None`
  - `async stop() -> None`
- Phase 1 fallback: `TerminalTriggerAdapter` (keyboard commands / stdin).
- Phase 4 swap-in: Raspberry Pi GPIO / PIR / ultrasound adapter implementing the same protocol.

### `care_assistant.display.base`
- `DisplayAdapter` (`Protocol`):
  - `async show_status(state: SessionState, message: str = "") -> None`
  - `async show_transcript(turn: TranscriptTurn) -> None`
  - `async show_notice(message: str) -> None`
  - Optional: `async show_audio_level(level: float) -> None` (streams normalized 0.0–1.0 speech RMS waveform for mouth sync)
- Phase 1 fallback: `TerminalDisplayAdapter`.
- Phase 5A/4D kiosk: `WebDisplayAdapter` accepts `on_client_action: Callable[[dict[str, Any]], Awaitable[None]]`; the kiosk UI sends `start_session`, `pause_audio` (with optional `paused` bool), `end_session`, `choice_selected`, and `assessment_continue` actions to `POST /api/action`.

### `care_assistant.core.orchestrator`
- `SessionOrchestrator.handle_client_action(action: dict[str, Any]) -> None`: translates kiosk touch actions into `SessionEvent`s with `source="display:touch"` (`start_session`, `pause_audio`, `end_session`), resolves pending screen choices (`choice_selected`), and releases paused CVLT recall capture on `assessment_continue` (`set_assessment_hold(False)` + `release_assessment_turn()`).
- `SessionOrchestrator.wait_for_choice(timeout_s: float | None = None) -> dict[str, Any] | None`: pending choice resolver for interactive kiosk prompts.

### `care_assistant.voice.base`
- `VoiceSessionAdapter` (`Protocol`):
  - `async start(session_id: str, system_prompt: str, tools: Sequence[Any] = ()) -> None`
  - `async set_paused(paused: bool) -> None`
  - `async stop() -> None`
- Phase 1 implementation: `PipecatGeminiLiveAdapter` — Pipecat `LocalAudioTransport` + `GeminiLiveLLMService` (single-stream speech-to-speech, tunable `SILENCE_TIMEOUT_MS` / `ALLOW_BARGE_IN`, side-channel transcript callbacks).
- Phase 4E optional implementation: `PipecatCascadedAdapter` (`VOICE_PIPELINE_MODE=cascaded`) — `transport.input()` → pause gate → STT → user aggregator (Silero VAD + silence/Smart Turn) → LLM → TTS → output observer → `transport.output()` → assistant aggregator, reusing `TranscriptAndAudioTracker`, `HalfDuplexAudioGate`, `wait_for_speech_end()`, and `LiveToolSpec` registration.
- Optional `speak_timed_sequence(words, gap_s=1.0)` on adapters for standardized exact-gap list delivery (`PipecatCascadedAdapter` bypasses the LLM and speaks directly via TTS; `MockVoiceSessionAdapter` records the sequence; `PipecatGeminiLiveAdapter` raises `NotImplementedError`).

### `care_assistant.memory.base`
- `MemoryStore` (`Protocol`):
  - `initialize() -> None`
  - `get_patient_fact(key: str) -> str | None` *(read-only during live chat)*
  - `list_patient_facts(category: str | None = None) -> list[dict[str, Any]]` *(read-only)*
  - `start_session(session_id: str, trigger_source: str, model_name: str, prompt_version: str = "") -> None`
  - `end_session(session_id: str, status: str = "completed") -> None`
  - `append_transcript(turn: TranscriptTurn) -> None`
  - `log_cognitive_checkin(session_id: str, category: str, question_label: str, response_text: str, notes: str = "") -> None`
  - `save_session_summary(summary: dict[str, Any]) -> None`

### `care_assistant.analysis.base`
- `PostSessionAnalyzer` (`Protocol`):
  - `async analyze(session_id: str, turns: Sequence[TranscriptTurn], checkins: Sequence[dict[str, Any]]) -> dict[str, Any]`
- Default when `ENABLE_POST_SESSION_ANALYSIS=false`: `NoOpPostSessionAnalyzer`.
- **Constraint:** Invoked strictly after `VoiceSessionAdapter.stop()` completes.

### `care_assistant.tools.base`
- Optional tool registry hook for future RAG/web search gated behind `ENABLE_WEB_SEARCH`.

---

## 5. Planned SQLite Schema Contract (Phase 2)

Single local file at `SQLITE_DB_PATH` (default: `data/assistant.db`). Enable `PRAGMA journal_mode=WAL;` and `PRAGMA foreign_keys=ON;` so a future caregiver dashboard can read safely during live sessions.

1. **`patient_facts`** *(read-only during live conversation)*
   - `fact_key TEXT PRIMARY KEY`
   - `category TEXT NOT NULL`
   - `fact_value TEXT NOT NULL`
   - `source TEXT NOT NULL DEFAULT 'synthetic_seed'`
   - `updated_at TEXT NOT NULL`
2. **`sessions`**
   - `session_id TEXT PRIMARY KEY`
   - `started_at TEXT NOT NULL`
   - `ended_at TEXT`
   - `trigger_source TEXT NOT NULL`
   - `model_name TEXT`
   - `prompt_version TEXT`
   - `status TEXT NOT NULL`
3. **`transcript_turns`**
   - `id INTEGER PRIMARY KEY AUTOINCREMENT`
   - `session_id TEXT NOT NULL REFERENCES sessions(session_id)`
   - `role TEXT NOT NULL`
   - `text TEXT NOT NULL`
   - `timestamp TEXT NOT NULL`
   - `metadata_json TEXT`
4. **`cognitive_checkins`**
   - `id INTEGER PRIMARY KEY AUTOINCREMENT`
   - `session_id TEXT NOT NULL REFERENCES sessions(session_id)`
   - `category TEXT NOT NULL`
   - `question_label TEXT NOT NULL`
   - `response_text TEXT NOT NULL`
   - `notes TEXT`
   - `recorded_at TEXT NOT NULL`
5. **`session_summaries`** *(written only by optional post-session analyzer)*
   - `session_id TEXT PRIMARY KEY REFERENCES sessions(session_id)`
   - `summary_text TEXT NOT NULL`
   - `highlights_json TEXT`
   - `indicators_json TEXT`
   - `analyzer_model TEXT`
   - `created_at TEXT NOT NULL`
6. **`memory_candidates`** *(schema v2 — append-only live queue for caregiver review; protects `patient_facts` and supports delusions/unverified beliefs safely)*
   - `id`, `session_id`, `proposed_key`, `category`, `proposed_value`, `confidence` (`unverified | low | needs_context`), `speaker_context`, `status` (`pending | approved | rejected | contextualized`), `caregiver_note`, `created_at`, `reviewed_at`
7. **`assessment_runs`** *(schema v3 — stateful, phase-gated delivery log; rubric held back from live model; survives session ends for long delays)*
   - `run_id`, `session_id`, `protocol_id`, `protocol_version`, `status` (`in_progress | paused_for_delay | completed | aborted | scored`), `started_at`, `ended_at`, `exchange_transcript_json`, `adherence_notes`, `current_phase_index`, `phase_log_json`, `resume_after`
8. **`assessment_scores`** *(schema v2 — longitudinal rubric scores written strictly post-session)*
   - `id`, `run_id`, `protocol_id`, `protocol_version`, `scored_at`, `analyzer_model`, `metrics_json`, `rationale_json`, `summary_text`
9. **Additional tables (Phases 4C, 5B, v6–v7 Memory Assistant Upgrade):**
   - `schedule_rules`, `scheduled_jobs`, `interaction_preferences` *(implemented in schema v4)*
   - `sync_outbox` *(schema v5 — append-only push queue: `id`, `entity_type`, `entity_id`, `payload_json`, `created_at`, `acked_at`)*
   - `sync_state` *(schema v5 — key/value cursor: `device_id`, `last_pulled_cursor`, `last_synced_at`)*
   - `gallery_items`, `caregiver_review_items` *(schema v6 — expanded in v7 with `item_type` (`fact_candidate | event_claim | observation_concern | follow_up`), `follow_up_question`, `custom_options_json`, `caregiver_response_label`)*
   - `app_settings` *(schema v7 — persistent UI/product preferences including `care_tier`: `coach | helper | caretaker`, and `account_profile` JSON)*
   - `scheduled_checkins` *(schema v7 — daily calendar timeline items, caregiver questions/instructions injected into live context, and routine-auto adjustment metadata)*
   - `care_checklists` *(schema v7 — Helper-tier interactive checklists such as "Leaving the House")*
   - Server-side hub DB tables: `caregiver_users`, `devices`, `caregiver_device_access`, plus mirrored synced entity tables scoped by `device_id`.

---

## 6. Phased Task Checklists

### Phase 0 — Foundation (Complete)
- [x] Confirm architecture, placement, prompt format, and env configuration approach
- [x] Initialize `PLAN.md`, `HANDOFF_LOG.md`, and `README.md`
- [x] Initialize `pyproject.toml`, `.env.example`, and Python/SQLite `.gitignore` rules
- [x] Create plain Markdown external prompt files (`prompts/persona.md`, `prompts/safety_rules.md`, `prompts/cognitive_checkin.md`)
- [x] Create minimal modular package stubs and Protocol contracts under `care_assistant/`
- [x] Create placeholder `scripts/` and `tests/` guides + initial interface test

### Phase 1 — Standalone Core Voice Loop (Code Complete — Live Hardware Test Pending)
- [x] Implement `care_assistant.core.config.load_settings()` with validation and clear missing-key errors
- [x] Implement `care_assistant.core.prompts.load_system_prompt()` assembling Markdown files based on feature flags
- [x] Add `scripts/list_audio_devices.py` to inspect PyAudio/PortAudio device indices on Arch Linux and Pi 4B
- [x] Implement `TerminalTriggerAdapter` (`start_session`, `pause_audio`, `end_session` via stdin commands)
- [x] Implement `TerminalDisplayAdapter` (clean status line + speaker-labeled transcripts)
- [x] Implement Pipecat `LocalAudioTransport` + `GeminiLiveLLMService` wrapper with tunable `SILENCE_TIMEOUT_MS` and `ALLOW_BARGE_IN`
- [x] Wire `care_assistant.core.entrypoint` so core voice loop runs standalone with `ENABLE_MEMORY=false` (plus `--check` and `--dry-run`)
- [x] Add unit tests for config loading, prompt assembly, and event lifecycle (`tests/test_phase1.py`)
- [x] Add live frame observer (`care_assistant/voice/observer.py`) for terminal transcriptions, mic RMS check, output audio chunk diagnostics, and `scripts/list_audio_devices.py --play-test`
- [x] Live audio smoke test succeeded on Arch Linux after adding `LLMContextAggregatorPair`
- [x] Add half-duplex buffered speech replay (`ALLOW_BARGE_IN=false`), `NOISE_GATE_RMS`, `ECHO_TAIL_MS`, and `VAD_START_SENSITIVITY=LOW` / `VAD_END_SENSITIVITY=LOW`

### Phase 2 — Local SQLite Memory & Async Live Tools (Code Complete — Live Tool Test Pending)
- [x] Implement `SQLiteMemoryStore` (WAL mode, schema init, idempotent `schema_meta` versioning)
- [x] Add `scripts/seed_synthetic_data.py` with clearly marked synthetic patient facts only
- [x] Register async Gemini Live tool calls: `get_patient_fact` (read-only), `list_patient_facts` (read-only), and (when `ENABLE_CHECKINS=true`) `log_cognitive_checkin`
- [x] Log side-channel user/assistant transcripts from Gemini Live into `transcript_turns`
- [x] Add tests confirming `patient_facts` cannot be mutated via live tools (`tests/test_phase2.py`)
- [ ] Manual smoke test of live Gemini Live tool calls with `ENABLE_MEMORY=true` on Arch Linux

### Phase 3 — Optional Post-Session Reasoning Hook (Code Complete)
- [x] Implement post-session analyzer adapters (`care_assistant/analysis/post_session.py`: offline `LocalTranscriptSummaryAnalyzer`, `GeminiPostSessionAnalyzer` reusing `GEMINI_API_KEY`/`GOOGLE_API_KEY`, and lazy-imported `AnthropicPostSessionAnalyzer` for Claude Haiku 5.5 via `POST_SESSION_*`)
- [x] Trigger analyzer asynchronously strictly after `end_session` teardown and forward stored check-ins
- [x] Validate non-diagnostic output guardrails (`enforce_non_diagnostic_guardrails`) and persist to `session_summaries`
- [x] Add unit tests verifying non-diagnostic redactions, factory selection, and live-loop isolation (`tests/test_phase3.py`)
- [ ] Optional future enhancement (with Phase 5): add a separate append-only `memory_candidates` table so live chat can propose new facts/preferences for caregiver approval without overwriting verified `patient_facts`

### Phase 4 — Raspberry Pi 4B Portability & Hardware Triggers (Code Complete — Pi Hardware Pending)
- [ ] Validate `uv sync --extra voice --extra rpi` on Raspberry Pi OS (`aarch64`)
- [x] Document ALSA/PortAudio setup and GPIO wiring notes in `README.md` (no secrets)
- [x] Implement `SensorTriggerAdapter` (PIR / ultrasonic via lazy `gpiozero` + injectable `SensorBackend`) and `CompositeTriggerAdapter` behind `TriggerAdapter`
- [x] Verify Arch Linux dev fallback works cleanly with zero GPIO packages installed (`tests/test_phase4.py`)

### Phase 4A — Optional Offline Wakeword Mechanism (Code Complete — Live Test Pending)
Design goal: hands-free `START_SESSION` without streaming idle room audio to the cloud and without breaking Arch Linux -> Raspberry Pi 4B portability.

- **Architecture:** `WakeWordTriggerAdapter` (`care_assistant/triggers/wakeword.py`) conforms to `TriggerAdapter` and is gated behind optional `.env` flags (`ENABLE_WAKEWORD=false`, `WAKEWORD_PROVIDER`, `WAKEWORD_MODEL`, `WAKEWORD_THRESHOLD`, `WAKEWORD_COOLDOWN_S`) plus optional `pyproject.toml` extra (`wakeword`).
- **Mic Ownership Rule (Critical for Pi 4B / ALSA):** Pause and close the wakeword audio stream *before* `PipecatGeminiLiveAdapter.start()` opens `LocalAudioTransport`, and resume listening *after* `PipecatGeminiLiveAdapter.stop()` releases the device.
- **Recommended Engine:** Offline local `openWakeWord` (zero cloud traffic while idle, custom phrase trainable once product name is chosen). Provider-agnostic `WakeWordEngine` Protocol allows swapping engines cleanly.
- **Fallback Coexistence:** Always runs alongside `TerminalTriggerAdapter` (and optional sensor triggers) via `CompositeTriggerAdapter`.

Task checklist:
- [x] Add optional `wakeword` dependency extra to `pyproject.toml` and `ENABLE_WAKEWORD` / `WAKEWORD_*` keys to `.env.example`
- [x] Define `WakeWordEngine` / `AudioFrameSource` Protocols and `WakeWordTriggerAdapter` with explicit `pause()` / `resume()` mic-release hooks
- [x] Update `SessionOrchestrator` to pause trigger mic capture before voice `start()` and resume after `stop()` (plus resume if `start()` fails)
- [ ] Benchmark CPU usage & false-trigger rate on Arch Linux and Raspberry Pi 4B (`aarch64`) using synthetic room noise
- [x] Add unit tests verifying mic release order (`pause` before voice `start`, `resume` after voice `stop`) and cooldown debouncing (`tests/test_phase4.py`)

### Phase 4B — Phase-Gated CVLT-Style Assessments, Deterministic Scorer & Exercises (In Progress)
- [x] Design phase-gated protocol schema (`mode`, `phase_type`, `word_lists`, `display_policy`, `next_delay_seconds`, `recognition_items`)
- [x] Upgrade `SQLiteMemoryStore` to schema v3 with idempotent migration adding `current_phase_index`, `phase_log_json`, and `resume_after` to `assessment_runs` (supporting `paused_for_delay` across sessions)
- [x] Add `advance_assessment_phase` live tool so Gemini Live sees **only one phase at a time** (prevents List B leakage, premature hints, or skipped trials) and supports `get_pending_assessment_runs` / resuming delayed runs
- [x] Implement deterministic Python CVLT-style scorer (`care_assistant/assessments/cvlt_scorer.py`): Trial 1–5 counts, learning slope, primacy/middle/recency, semantic clustering, List B proactive/retroactive interference, short/long-delay free & cued recall, retention %, intrusions, perseverations, and recognition hits/false positives/discriminability
- [x] Add `assessments/cvlt_style_v1.json` (16 custom synthetic categorized words, full CVLT-style structure — no copyrighted stimuli) and a conversational `mode: "exercise"` protocol (`assessments/story_retell_exercise_v1.json`)
- [x] Add unit tests covering phase gating, cross-session delay persistence, deterministic CVLT scoring, and backward compatibility with `word_recall_example.json`
- [ ] Future enhancement: optional exact-timed word audio playback via Pipecat `transport.output()` for strict 1.0 s inter-word cadence

### Phase 4C — Local Cron Scheduler, Adaptive Timing & Anti-Annoyance Proactive Gate (Code Complete)
- [x] Schema v4 tables in `SQLiteMemoryStore`: `schedule_rules`, `scheduled_jobs`, `interaction_preferences` (plus CRUD helpers)
- [x] `ProactivePolicyGate` (`care_assistant/scheduler/policy.py`): enforces quiet hours (including overnight windows), global cooldown, daily proactive cap, job priority (`assessment_resume` > `reminder` > `cvlt_check` > `memory_exercise` > `daily_checkin` > `greeting`), and exponential backoff on decline/no-answer
- [x] `AdaptiveSchedulePlanner` (`care_assistant/scheduler/adaptive.py`): post-session/daily planner scoring hour buckets from past outcomes within caregiver bounds and storing human-readable rationale in `interaction_preferences`
- [x] Optional `on_delay_scheduled` hook on `build_assessment_tools` automatically enqueues `assessment_resume` jobs when a CVLT-style run enters `paused_for_delay`
- [x] Unit tests (`tests/test_phase4c_scheduler.py`)
- [x] Wired `ProactivePolicyGate` (via `ENABLE_SCHEDULER=false`) and `WebDisplayAdapter` (via `ENABLE_WEB_DISPLAY=false`) into `core/config.py`, `.env.example`, `core/orchestrator.py`, and `core/entrypoint.py`
- [ ] Hook `SensorTriggerAdapter` motion events directly to `ProactivePolicyGate.evaluate_presence()` + proactive prompt addendum injection on live hardware

### Phase 4D — Touch-to-Activate on Patient Kiosk Screen (Code Complete — Browser Preview Pending)
Goal: allow the patient (or caregiver) to start/pause/end a voice session directly from the kiosk screen in addition to wakeword, sensor, and terminal triggers.

Implementation checklist:
- [x] Add a large, calm **"Tap to Talk"** button on the `idle` view in `care_assistant/display/web.py` sending `POST /api/action` with `{"type": "start_session"}` (mirror in React kiosk component when Phase 5B builds it)
- [x] Add subtle **"Pause / Resume"** and **"End"** buttons during `active` scenes (hidden during `assessment_neutral` and call scenes)
- [x] Wire `WebDisplayAdapter(on_client_action=...)` in `core/entrypoint.py` to translate actions into `SessionEvent`:
  - `start_session` → `SessionEvent(START_SESSION, source="display:touch")` (bypasses proactive cooldowns, same priority as wakeword)
  - `pause_audio` → `SessionEvent(PAUSE_AUDIO, source="display:touch")` (optional `paused` bool; otherwise toggles)
  - `end_session` → `SessionEvent(END_SESSION, source="display:touch")`
  - `choice_selected` → resolves orchestrator pending choice resolver (`wait_for_choice`) for `present_screen_choices` in Phase 5D
- [x] Ensure `WakeWordTriggerAdapter` mic-ownership handoff (`pause()` before voice `start()`, `resume()` after `stop()`) runs identically for touch-initiated sessions
- [x] Add unit test verifying `POST /api/action {"type": "start_session"}` emits `START_SESSION` with `source="display:touch"` (`tests/test_phase4d_touch_kiosk.py`)

---

### Phase 4E — Optional Cascaded STT → LLM → TTS Pipeline (Code Complete — Live Provider Benchmark Pending)
Goal: support an **optional** streaming cascaded pipeline (`VOICE_PIPELINE_MODE=cascaded`) behind the existing `VoiceSessionAdapter` Protocol while keeping `gemini_live` as the default.

Why add it as an option:
- **Standardized CVLT word pacing:** Can feed each word directly to TTS with an exact `1.0 s` pause between words (no conversational drift or skipped words).
- **Swappable models & voices:** Any LLM (Gemini Flash, Claude Haiku, local Ollama) + dedicated STT transcripts + choice of TTS voice.
- **Trade-off vs. Gemini Live:** Slightly higher latency and loses direct tone/prosody understanding from raw audio.

#### Latency Estimate (Streaming End-to-End)
| Stage | Typical Latency (TTFA) | Notes |
| --- | --- | --- |
| VAD + Turn Detection / Endpointing | `300–800 ms` (or `1200–1800 ms` patient-friendly) | Configurable; older speakers benefit from longer pause tolerance |
| Streaming STT (Deepgram Nova / AssemblyAI) | `150–350 ms` | Local `faster-whisper` on Pi 4B CPU is typically `1–3 s+` (too slow for snappy chat) |
| LLM Time-To-First-Sentence (Flash / Haiku / mini) | `250–600 ms` | Streams tokens immediately |
| Streaming TTS TTFB (Cartesia / ElevenLabs Flash / Deepgram Aura / local Piper-Kokoro) | `100–300 ms` | Speaks sentence 1 while sentence 2 is still generating |
| **Total Time-To-First-Audio (TTFA)** | **`~0.8–1.8 s`** | vs. **`~0.4–0.9 s`** typical for native Gemini Live |

#### Streaming Speech Behavior
- **Yes — talks as the response streams.** In Pipecat, `LLMService` streams tokens directly into the `TTSService` (buffered by phrase/sentence boundary) so audio playback begins immediately on sentence 1 while the rest of the response is still generating.

#### VAD & Turn Detection (Local vs. Cloud)
- **VAD ("is someone speaking?"):** Runs **locally** with zero API cost via **Silero VAD** (`pipecat-ai[silero]`, lightweight CPU footprint even on Raspberry Pi 4B). **You do NOT need Deepgram just for VAD.**
- **Turn Detection ("are they finished their thought, or pausing mid-sentence?"):**
  - *Simple local:* VAD + silence timer (e.g., `SILENCE_TIMEOUT_MS=1800`).
  - *Better local:* Pipecat **Smart Turn** open-source local model (prosody/semantic endpointing).
  - *Cloud convenience:* **Deepgram** (STT + built-in endpointing/utterance detection on one WebSocket) — optional, NOT mandatory.

#### Implementation Checklist
- [x] Add `.env` keys (all optional, default keeps `unified`):
  - `VOICE_PIPELINE_MODE="unified"` (`unified | segmented`)
  - `GROQ_API_KEY=""` (shared fallback for `STT_PROVIDER=groq` and `CASCADE_LLM_PROVIDER=groq`)
  - `STT_PROVIDER=""` (`deepgram | assemblyai | faster_whisper | groq`) + `STT_API_KEY=""` + `STT_MODEL=""` *(Groq default: `whisper-large-v3-turbo`)*
  - `CASCADE_LLM_PROVIDER=""` (`gemini | anthropic | openai_compat | groq`) + `CASCADE_LLM_MODEL=""` + `CASCADE_LLM_API_KEY=""` + `CASCADE_LLM_REASONING_EFFORT="low"` + optional `CASCADE_LLM_BASE_URL=""` *(Groq default: `openai/gpt-oss-20b`, configurable to `openai/gpt-oss-120b`)*
  - `TTS_PROVIDER=""` (`cartesia | deepgram | elevenlabs | piper | kokoro`) + `TTS_API_KEY=""` + `TTS_VOICE=""` + `PIPER_MODEL_DIR=""` *(Piper default: `en_US-ryan-medium`, 22,050 Hz, `TextAggregationMode.SENTENCE`, resident `.onnx` cache + single synthesis lock)*
  - `ENABLE_FILLER_AUDIO=false` + `FILLER_PHRASES="Got it.|One sec.|Let me check."` *(optional pre-rendered filler WAVs on `UserStoppedSpeaking`)*
  - `TURN_DETECTION_MODE="silence"` (`silence | smart_turn`) + `VAD_STOP_SECS=0.25`
- [x] Add optional `pyproject.toml` extras (`cascaded`, `cascaded-anthropic`, `cascaded-openai`, `cascaded-local`, `segmented-groq`) so core stays light on Pi 4B
- [x] Implement `care_assistant/voice/pipecat_cascaded.py` (`PipecatCascadedAdapter`) conforming to `VoiceSessionAdapter`:
  - `transport.input()` → `pause_gate` → `[VADProcessor (single Silero pass, stop_secs=0.25)]` → `STT` → `user_aggregator` → `LLM` → `TTS` → `[filler_processor]` → `output_observer` → `transport.output()` → `assistant_aggregator`
  - Reuse `TranscriptAndAudioTracker`, `HalfDuplexAudioGate`, `wait_for_speech_end()`, and existing `LiveToolSpec` registration
  - Verified wired: `transport.input() → pause_gate → [VADProcessor] → STT → user_aggregator → LLM → TTS → [filler_processor] → output_observer → transport.output() → assistant_aggregator`
- [x] Add `care_assistant/voice/piper_runtime.py`: resident `.onnx` `PiperVoiceRegistry`, single `espeak-ng` serialization lock, CPU-only `build_piper_tts_service`, and round-robin `FillerAudioBank`
- [x] Add `speak_timed_sequence(words: Sequence[str], gap_s: float = 1.0)` optional helper on `VoiceSessionAdapter` for standardized CVLT list reading (bypasses LLM during word presentation)
- [x] Route `VOICE_PIPELINE_MODE` in `core/entrypoint.py` and print active pipeline mode in `--check`
- [x] **Tool-call reliability (Groq / cascaded):** the system prompt now carries a generated `## Available tools` section built from the *live* tool specs for the session (`core/prompts.py::build_tool_catalog` / `append_tool_catalog`, wired in `SessionOrchestrator._start_session`), with an explicit "use the exact names, never invent one" instruction. `prompts/persona.md` no longer hard-codes a tool list (it drifted: `search_images`/`get_local_weather`/`lookup_web_topic` are only registered with `ENABLE_WEB_SEARCH=true`, and `show_checklist`/`end_conversation`/memory tools were never listed), which is what let gpt-oss emit a non-existent `show_images` call — Groq rejects any name not in `request.tools`, aborting the turn. `TranscriptAndAudioTracker.report_error` now appends an actionable hint on tool-validation failures. Every live tool is verified end-to-end in `tests/test_phase4e_cascaded.py` (schema advertises all names, `register_function` registers a callback for each, the catalog lists exactly them, and each callback returns a result).
- [ ] Benchmark TTFA & CPU usage on Arch Linux and Raspberry Pi 4B (`aarch64`)

---

### Phase 5 — Localhost/LAN Kiosk Screen, Optional HTTPS Sync Hub & Remote Caregiver Dashboard
- [x] **Phase 5A:** Lightweight localhost/LAN HTTP + SSE kiosk bridge (`care_assistant/display/web.py`, `WebDisplayAdapter`) + `CompositeDisplayAdapter`:
  - `IDLE`: high-contrast clock, date, optional weather slot, and flatter breathing sleeping jelly mascot (tap the mascot directly to talk)
  - Active session: smoothly damped gravity-affected solid whole-body companion orb mascot (zero erratic perimeter skin wobble) with soft floor squash/bounce, continuous morphing eyes (pill/round/crescent/curved arcs) with wide pseudo-3D look-around and double-blinks, speech-waveform-synced mouth (`audio_level` SSE envelope), strict mutual exclusion between `responding` (talking) and `processing` (thinking dots/ring), energy sparks, and tap-to-squish (synthesized hmm sounds removed; custom audio planned later)
  - Unified continuous pose rig & variants (`src/lib/mascotRig.ts`) with a single persistent canvas across `idle ↔ active` for seamless zero-cut transitions between any two states
  - Decoupled color theme layer (`auto`, `ocean`, `sage`, `amber`, `lavender`, `coral`, `slate`) so any animation can render in any palette without modifying motion math
  - Contextual tool-call cues (`get_tool_status_cue` in `core/entrypoint.py`) show phrases like `"Let me look that up for you…"` or `"Let me check the weather for you…"` while tools run
  - Cohesive dark-glass buttons for `choices`, `Pause`/`Resume`, `End`, and call scenes; preview state/variant/color/tool-cue buttons are tucked inside a collapsible `Test preview` drawer (hidden on the real kiosk)
  - Responsive layout scales the mascot up to dominate smaller portrait screens
  - `assessment_neutral`: distraction-free screen during recall phases (never displays target words)
  - Reserved `incoming_call` / `in_call` scenes for Phase 6+
  - **Sync Rule:** Keep `src/components/TabletScreen.tsx` + `src/components/JellyMascot.tsx` + `src/lib/mascotRig.ts` and `care_assistant/display/web.py`'s `_default_kiosk_html` visually and functionally synced (`dist/` is served directly when built).
  - **Streaming dialog & transcript spacing:** Assistant/user turns stream onto the tablet & kiosk screens as chunks arrive (`TranscriptTurn.metadata["streaming"]`), scrollbars are hidden with auto-scroll pinning, and every new conversation starts a fresh dialog (`WebBridgeState`, `WebDisplayAdapter`, `App.tsx`, `TabletScreen.tsx`, `_default_kiosk_html`). `_join_text_delta` in `voice/observer.py` restores spaces dropped by word-sized Gemini Live output-transcription chunks (`"I’macalm..."` → `"I’m a calm..."`) while keeping token-level LLM streams verbatim (`insert_spaces=False` from the cascaded processors).
  - **One line per turn, never one line per word:** every streamed turn carries a `turn_id` minted by `TranscriptAndAudioTracker` (`metadata["turn_id"]`), and the user's speech is buffered the same way as the assistant's (`record_user_transcript` emits growing `streaming` turns, `flush_user_turn` finalizes them when the assistant starts responding, the aggregator reports the final user message, or the session stops). Displays (`_merges_into_previous_turn` in `display/web.py`, `App.tsx` `onTranscript`) merge chunks by `turn_id` into the single last row of that turn, so a 5-word utterance is one line that grows in place. `clean_whisper_transcript` now strips a trailing ghost "thank you" from *any* message (a bare "Thank you." is dropped entirely so it never reaches the model or the transcript). Ending a conversation (`IDLE`/`ENDED`) clears the dialog on the bridge, adapter, kiosk HTML and React tablet, and the `status` SSE event carries `recent_turns` so clients always render the server's dialog. Scrollbars are suppressed globally (`src/index.css`, `_default_kiosk_html`) rather than only on a couple of panels. Every new chat builds a fresh Gemini Live service, `LLMContext` and `TranscriptAndAudioTracker` (`voice.start` → `_build_context_aggregators`), so the LLM context never grows across chats.
- [x] **Phase 5B — Sync Outbox & Remote Hub (device + hub backend complete; remote dashboard/TLS deploy pending):**
  - [x] Schema v5 in `SQLiteMemoryStore`: `sync_outbox`, `sync_state` (plus `enqueue_sync_event`, `list_pending_sync_events`, `ack_sync_events`, `get_sync_state`, `update_sync_state`, `apply_remote_sync_pull`)
  - [x] `.env` keys: `ENABLE_SYNC=false`, `SYNC_SERVER_URL=""`, `SYNC_DEVICE_ID=""`, `SYNC_DEVICE_TOKEN=""`, `SYNC_INTERVAL_S=60`
  - [x] `care_assistant/sync/worker.py`: async background worker (strictly outside live loop) pushing outbox batches over HTTPS with retry/backoff and pulling approved `patient_facts`, `memory_candidates` caregiver notes, and `schedule_rules`
  - [x] Separate minimal stdlib hub server (`hub/store.py`, `hub/server.py`, `hub/README.md`): caregiver auth (`scrypt` + HMAC-signed expiring tokens), `devices`, `caregiver_device_access` RBAC, `POST /api/sync/push`, `GET /api/sync/pull`, `POST /api/devices/<id>/updates`, TLS proxy notes
  - [ ] Deploy TLS reverse proxy and wire remote React caregiver dashboard (`src/` already contains local bridge dashboard prototype) to the hub API + fleet overview/scheduler editor
- [x] **Phase 5C — Optional Web / Weather Widget:**
  - [x] Keyless weather & topic lookup provider in `care_assistant/tools/web_lookup.py` gated by `ENABLE_WEB_SEARCH=false`
  - [x] `format_weather_summary()` + `on_weather_update` callback pushing into kiosk `idle` scene (`WebDisplayAdapter.set_weather`)
- [x] **Phase 5D — Interactive Screen Tools:**
  - [x] Live tools `present_screen_choices(prompt, options, wait_timeout_s)` and `clear_screen_scene` in `care_assistant/display/tools.py`
  - [x] Automatic kiosk scene switching via `on_phase_display` in `build_assessment_tools` (`assessment_neutral` for `neutral_only`, Yes/No `choices` card for `yes_no_card`, returning to `active` on pause/finish)
- [ ] Confirm voice engine runs normally whether kiosk browser or sync hub is connected or offline
- [x] CLI interim review tool (`scripts/review_data.py`) to inspect summaries, review/promote/contextualize candidates, and view longitudinal assessment scores before the web UI is built
- [x] **Memory Assistant v7–v8 SaaS & Tier Authority Upgrade:**
  - [x] Centralized top secrets block + `${VAR}` substitution in `.env.example` / `config.py` (Gemini, Anthropic, OpenAI, Groq, Deepgram, AssemblyAI, Cartesia, ElevenLabs, Brave, AWS/Polly)
  - [x] Dynamic review containers (`fact_candidate` vs `event_claim` w/o Reject vs `observation_concern` with AI `follow_up_question` & `custom_options`)
  - [x] CVLT manual **Continue** gate (`assessment_continue`), distraction-free **Live Transcript Only** tablet capture box, and expanded CVLT scoring (`serial_clustering_pairs`, `recall_consistency_pct`, `intrusions_total`, `phase_breakdown`)
  - [x] **Hard-coded assessment buttons + phase stepper + deterministic advance gate:** the tablet now renders a real **phase stepper** (per-phase chips, `Step N of M`), a locked `Next` button that unlocks only when the model stops talking, and `Done` once the speaker has actually answered (`assessment_next` / `assessment_continue`). The model can no longer advance a phase on its own while a phase is on screen: `advance_assessment_phase` is refused (`waiting_for_speaker`) until the Done button releases the gate (or the speaker explicitly says they are done). Payload gains `assessment_buttons`, `phase_index`, `phase_total`, `phase_steps`.
  - [x] **`--check-live` live key probe:** `care_assistant/core/key_probe.py` makes one real request per configured provider (Groq LLM, Deepgram TTS/STT, Brave images, Gemini, OpenAI, Anthropic, ElevenLabs, Cartesia, plus keyless Open-Meteo) and prints a PASS/FAIL table; exits 1 when a configured provider fails. `--check` only proves keys are *present*, which is why a revoked/mistyped key looked like "the model searched but found nothing".
  - [x] **Assessment UI: progress bar instead of step chips** (React tablet + kiosk HTML): one bar with `Step N of M`, no row of 11 chips. **Transcript refreshes on new activity** (`WebBridgeState.clear_turns()` on scene change / new assessment phase, plus a client-side load cutoff in `src/App.tsx`) — the conversation stays in the model's context but is no longer displayed.
  - [x] **Short-term memory instead of a growing transcript:** every assessment phase now starts a *fresh* LLM context — `PipecatCascadedAdapter.reset_conversation_context(note)` keeps only the system prompt plus one short recap note ("Assessment run … Completed phases so far: trial_1 (4 turns), trial_2 (3 turns) … Now on phase 3 of 11"). Mid-phase the context is trimmed to the newest 20 messages with the oldest turns condensed into a single log line (`trim_conversation_context`, fired from the transcript hook past 36 messages). This is the fix for `GroqLLMService#0 exception … Failed to parse tool call arguments as JSON` on long CVLT runs, where the model kept re-reading a huge verbatim conversation.
  - [x] **Assessment Done button is sticky:** `TabletScreen.tsx` remembers which phases have already been answered (`answeredPhases`), and the `assessmentStage` reset now keys off `phase_id` only — a re-emitted payload (timed word list, status refresh) used to flip the hard-coded button from `Done` back to `Next`.
  - [x] **Microphone mutes while media plays:** `WebDisplayAdapter.add_scene_listener()` notifies the orchestrator on every scene change, and the orchestrator calls `voice.set_media_playing()` for `video`/`media` scenes; the cascaded adapter's input gate (`_build_pause_gate`) also checks `_media_playing`, so the mic hears nothing while a video/music plays (turn detection can no longer fire on the TV). The tablet reports `media_playing` (and a "Mic muted while this plays — tap to talk" pill to override), and `set_paused(False)` clears the media mute.
  - [x] **Search results no longer cover the transcript:** the side panel shrinks (`max-h-[46vh] lg:max-h-[52vh]`) and the transcript moves into its own left column (`lg:w-[38%]`) while a card is open; search results can be opened *inside* the card (`View here` → sandboxed iframe, `Back to results`, `Open in new tab`).
  - [x] **No turn detection during an assessment phase:** `_build_assessment_hold_gate` now drops `UserStartedSpeakingFrame`/`UserStoppedSpeakingFrame` (and VAD variants) in addition to LLM context/run frames while held, so the speaker can talk for as long as they like and only the Done button ends the turn.
  - [x] **Word lists are spoken as one sentence** (`ASSESSMENT_WORD_PACING=list` by default, `list_pauses` for Deepgram `<#0.7#>` tags, `timed` for the legacy per-word mode): `build_word_list_text` joins the words with pauses instead of one TTS request per word, which is what slurred them together.
  - [x] **Frontend bundle staleness guard (`dist/` is git-ignored, so `git pull` never updates the browser UI):** `care_assistant/web/server.py` now computes `frontend_build_info()` (bundle id + build time + newest `src/` file) and (1) prints a loud `*** FRONTEND BUNDLE IS OUT OF DATE ***` warning at startup, (2) exposes `GET /api/build`, (3) injects a visible red banner into served `index.html` when the bundle is older than `src/`, and (4) quietly rebuilds with `npm run build` when `node_modules` is present (`WEB_AUTO_BUILD=0` disables). The tablet screen shows a tiny `web <build-id>` stamp bottom-left and a "stale bundle" warning.
  - [x] **CVLT word-list phases now speak the introduction before the words:** `read_phase_words_timed` reads `instruction_to_speaker` through the hardware-timed TTS first, then the word list, and the phase screen (stepper + locked buttons) is emitted immediately at phase start — a model that calls the tool right away can no longer skip the instructions and jump straight into the list.
  - [x] **Web/image search tools register when only `BRAVE_API_KEY` is set** (`web_lookup_tools_enabled`): previously `search_images` existed only with `ENABLE_WEB_SEARCH=true`, so a configured Brave key did nothing and the model claimed it had searched while Brave logged zero calls.
  - [x] **No more dead silence after a failed tool call / stalled turn:** failed tool results carry a `note` telling the model to explain and continue (`_with_tool_failure_guidance`), `ErrorFrame`/stall recovery invokes a new tracker `on_error` hook (cascaded speaks a short apology via `TTSSpeakFrame`, Gemini Live injects a one-sentence nudge), and a `PROCESSING` turn with zero output for `response_warn_s` now returns to `LISTENING` instead of hanging forever.
  - [x] Reorganized **Personalization** view (`Basic Facts`, `Medical Info`, `Personality`, `Routines`, `Family`, `Caregiver Guidance`) + direct fact removal (`DELETE /api/memory/facts`) for self-managed tiers
  - [x] **Daily Calendar, Timeline & Check-In Manager** with 14-day interaction chart, caregiver instructions/questions injected into live context, and routine auto-adjustment (`AdaptiveSchedulePlanner.auto_adjust_checkins`)
  - [x] **Focused Caretaker Workspace + Shared Drills & Checklists (Current Focus):**
    - Caretaker is the active workspace focus; `Coach` and `Helper` tier selectors in sidebar & setup modal are greyed out (`Paused`) while backend tier endpoints stay intact.
    - Brain Lab drills (`dual_n_back`, `n_back`, `number_span`, `stroop`, `trail_making`, `go_no_go`) and Interactive Routine Checklists (`care_checklists`, `show_checklist` tool) are surfaced directly inside Caretaker Overview, Calendar & Checklists, Tablet kiosk, and voice sessions while retaining strict Caretaker read-only `patient_facts` guardrails.

### Phase 6 — Caregiver–Patient Voice / Video Calling (Future Goal — Hooks Only)
- [x] Reserve `CallAdapter` Protocol, `CALL_SIGNAL_TYPES`, `CallSignalEnvelope`, and `NoOpCallAdapter` in `care_assistant/comms/base.py`
- [x] Reserve `call.offer`, `call.answer`, `call.ice`, `call.end`, `call.decline` message types in `CALL_SIGNAL_TYPES`
- [ ] Reserve `INCOMING_CALL` / `IN_CALL` scene route in React kiosk UI (answer/decline buttons + video element)
- [ ] Decide media transport later (self-hosted WebRTC + coturn vs. managed SDK like LiveKit/Daily) and validate Pi 4B camera + hardware AEC speakerphone

### Remaining Manual / Hardware Verification Backlog
- [ ] Phase 2: Live Gemini Live tool-call smoke test with `ENABLE_MEMORY=true` on Arch Linux
- [ ] Phase 3: Live `ENABLE_POST_SESSION_ANALYSIS=true` + `POST_SESSION_PROVIDER=gemini` smoke test
- [ ] Phase 4: Validate `uv sync --extra voice --extra rpi` and PIR/ultrasonic sensor on Raspberry Pi 4B (`aarch64`)
- [ ] Phase 4A: Benchmark `openWakeWord` CPU usage & false-trigger rate on Arch Linux and Pi 4B
- [ ] Phase 4B: Live voice test of `cvlt_style_v1` and `story_retell_exercise_v1` with Gemini Live (`ENABLE_ASSESSMENTS=true`)
- [ ] Phase 4C: Wire `SensorTriggerAdapter` motion events directly to `ProactivePolicyGate.evaluate_presence()` + proactive prompt addendum injection on live hardware
- [ ] Phase 4E: Live smoke test of `VOICE_PIPELINE_MODE=cascaded` with real STT/LLM/TTS provider keys and `speak_timed_sequence()` pacing; benchmark TTFA & CPU on Arch Linux and Pi 4B
- [ ] Phase 4D / 5A: Browser preview of `ENABLE_WEB_DISPLAY=true uv run care-assistant --dry-run` on Arch Linux and LAN Android tablet (verify Tap to Talk, Pause/Resume, End)
- [ ] Repo hygiene: fix or relax pre-existing `E501` line-length warnings in older files; decide whether to track `.python-version` / `uv.lock`

---

## 7. Multi-Agent GitHub Workflow

- **Single source of truth:** `main` branch.
- **Agent A (High-throughput builder — e.g., Arena):** Branch prefix `agent-a/<short-task>`. Best for bulk implementation, boilerplate, unit tests, and iterating through well-defined Phase 1–2 checklist items.
- **Agent B (Architect / debugger — e.g., AI Studio):** Branch prefix `agent-b/<short-task>`. Best for architecture updates, plan revisions, tricky Pipecat/audio integrations, dashboard design, and persistent bugs.
- **Protocol for every PR / push:**
  1. Read `PLAN.md` and the latest entries in `HANDOFF_LOG.md`.
  2. Stay strictly within the active phase/task scope.
  3. Run tests / lint before opening a PR (`uv run pytest`, `uv run ruff check .`).
  4. Append a timestamped entry to `HANDOFF_LOG.md`.
  5. Update checkboxes/contracts in `PLAN.md` if changed.

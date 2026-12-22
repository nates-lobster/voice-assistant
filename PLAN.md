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
| **Phase 4A** | Optional offline wakeword trigger (`WakeWordTriggerAdapter`) | Working on Arch Linux (demo mode confirmed) | Agent A / Agent B |
| **Phase 5** | Decoupled caregiver dashboard, localhost patient tablet screen & web lookup tools | Code Complete | Agent B (UI/Design) |

---

## 2. Hard Constraints (Off-Limits)

Do **not** violate any of these without explicit project-owner approval and an update to this file:

- **Single-Stream Speech-to-Speech Only:** Use **Pipecat + Gemini Live** directly (`16 kHz` input / `24 kHz` output PCM). **Do NOT** build a cascaded VAD -> STT -> LLM -> TTS pipeline.
- **No External Infrastructure:** Python 3.10+, `uv` (`pyproject.toml`), and built-in `sqlite3` (single local file under `data/`). **No** Docker, Redis, Postgres, Firebase, or cloud servers.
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
- `Settings` (dataclass): loaded from `.env` via `load_settings()` — exposes `app_name`, `gemini_api_key`, `gemini_live_model`, `gemini_live_voice`, `silence_timeout_ms`, `allow_barge_in`, `vad_start_sensitivity`, `vad_end_sensitivity`, `noise_gate_rms`, `echo_tail_ms`, `audio_input_sample_rate`, `audio_output_sample_rate`, `input_device_index`, `output_device_index`, `prompts_dir`, `sqlite_db_path`, feature flags, sensor trigger config (`sensor_*`), wakeword config (`wakeword_*`), post-session hook config, `log_level`, `environment`.
- `FeatureFlags` (dataclass): `enable_memory`, `enable_triggers`, `enable_checkins`, `enable_web_search`, `enable_post_session_analysis`, `enable_display_adapter`, `enable_sensor_trigger`, `enable_wakeword`.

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
- Phase 1 fallback: `TerminalDisplayAdapter`.

### `care_assistant.voice.base`
- `VoiceSessionAdapter` (`Protocol`):
  - `async start(session_id: str, system_prompt: str, tools: Sequence[Any] = ()) -> None`
  - `async set_paused(paused: bool) -> None`
  - `async stop() -> None`
- Phase 1 implementation: Pipecat `LocalAudioTransport` + `GeminiLiveLLMService` (single-stream speech-to-speech, tunable `SILENCE_TIMEOUT_MS` / `ALLOW_BARGE_IN`, side-channel transcript callbacks).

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
7. **`assessment_runs`** *(schema v2 — generic protocol-driven delivery log; rubric held back from live model)*
   - `run_id`, `session_id`, `protocol_id`, `protocol_version`, `status`, `started_at`, `ended_at`, `exchange_transcript_json`, `adherence_notes`
8. **`assessment_scores`** *(schema v2 — longitudinal rubric scores written strictly post-session)*
   - `id`, `run_id`, `protocol_id`, `protocol_version`, `scored_at`, `analyzer_model`, `metrics_json`, `rationale_json`, `summary_text`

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

### Phase 5 — Decoupled Caregiver Dashboard, Localhost Patient Screen & Web Hook (Code Complete)
- [x] Lightweight stdlib HTTP/SSE bridge (`care_assistant/web/server.py`, `scripts/run_web.py`) serving:
  - **Patient Client Screen** (`?view=tablet&kiosk=1` for an old Android tablet browser over LAN `http://<lan-ip>:8765`) implemented via `WebDisplayAdapter` + `CompositeDisplayAdapter` showing large calm status cues, clock, live captions, and optional visual prompts.
  - **Caregiver Dashboard** (`src/`) reading/reviewing directly via `SQLITE_DB_PATH` (WAL mode) with transparent offline preview data when run standalone: overview, session summaries, transcript viewer, `memory_candidates` review queue (Approve & Promote / Save Context Note / Reject), verified `patient_facts` manager, and longitudinal `assessment_scores` SVG trend chart.
- [x] Optional keyless web weather & concise topic summary tools behind `ENABLE_WEB_SEARCH` (`care_assistant/tools/web_lookup.py`)
- [x] Voice engine runs normally whether dashboard/tablet browser is connected or offline
- [x] CLI interim review tool (`scripts/review_data.py`) to inspect summaries, review/promote/contextualize candidates, and view longitudinal assessment scores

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

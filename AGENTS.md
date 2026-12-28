# AGENTS.md — Onboarding & Operating Protocol

Welcome. If you are a new coding agent joining this repository, follow these steps **before editing any file**.

## 1. Mandatory Startup Checklist

1. Read **`PLAN.md`** for current phase status, hard constraints, module contracts, SQLite schema, and task checklists.
2. Read the **latest entries in `HANDOFF_LOG.md`** (bottom of the file) for recent changes, open blockers, and recommended next steps.
3. Read **`.env.example`** before touching configuration, model names, audio settings, or feature flags.
4. Confirm you are working on your own branch (`agent-a/<task>` or `agent-b/<task>`), not pushing unreviewed changes straight to `main`.

## 2. Role Split

- **Agent A (High-throughput builder — e.g., Arena):** Best for bulk implementation, boilerplate, tests, scripts, and well-defined checklist items.
- **Agent B (Architect / debugger — e.g., AI Studio):** Best for system design, plan updates, tricky Pipecat/audio integrations, UI/dashboard design, and persistent bugs.

## 3. Non-Negotiable Constraints

- **Decoupled Naming:** Never hardcode a product/brand name in code, prompts, or filenames. Read `APP_NAME` from `.env` (default: `care-assistant`).
- **Core Stack:** Python 3.10+, `uv` (`pyproject.toml`), **Pipecat**, **Gemini Live** (single-stream speech-to-speech — **NO** cascaded VAD -> STT -> LLM -> TTS pipeline), and built-in `sqlite3` (single local file under `data/`). No Docker, Redis, Postgres, Firebase, or cloud servers.
- **Modular by Default:** The core voice loop must run standalone with optional feature flags turned off (`ENABLE_MEMORY=false`, `ENABLE_CHECKINS=false`, `ENABLE_WEB_SEARCH=false`, `ENABLE_POST_SESSION_ANALYSIS=false`).
- **Cross-Platform Portability:** Developed on Arch Linux (`x86_64`), deployed on Raspberry Pi 4B (`aarch64`). Hardware dependencies (GPIO/PIR/ultrasound, physical screens) stay behind Protocols in `care_assistant/triggers/` and `care_assistant/display/` with working terminal/keyboard fallbacks.
- **Safety & Data:** Strictly **non-diagnostic** (no medical advice, diagnosis, or clinical claims). **Synthetic/simulated patient data only.** Never commit `.env` or `data/`.
- **Post-Session Reasoning:** Any background LLM (e.g., Claude Haiku 5.5) belongs strictly behind `care_assistant.analysis.base.PostSessionAnalyzer` and runs *after* `end_session`. Never place it in the live voice loop.
- **Existing Web Template:** Leave starter files (`package.json`, `index.html`, `src/`, `vite.config.ts`, `tsconfig.json`) untouched unless explicitly assigned to Phase 5 (caregiver dashboard).

## 4. Verification Before Any PR / Handoff

Run from repository root:

```bash
# Core + dev tooling check
uv run pytest
uv run ruff check .

# Optional stdlib-only check if uv is unavailable
python3 -m unittest discover -s tests
```

Never claim live audio works unless actually tested with real audio hardware and a configured `.env` API key. State clearly what was tested vs. what needs manual hardware verification.

## 5. Mandatory Handoff Protocol

Before ending your session or opening a PR:

1. Update task checkboxes and status in **`PLAN.md`** (and update contracts if any interface, `.env` key, or SQLite column changed).
2. Append a timestamped entry to the **bottom** of **`HANDOFF_LOG.md`** using the template at the top of that file:
   - Agent / Branch / Files touched
   - What changed
   - Interface / `.env` / SQLite schema changes
   - Errors / blockers / open questions
   - Recommended next step
3. Tell the human user concisely if they should push/pull via GitHub or notify the other agent.

## 6. Quick Reference: Key Entry Points

- `care_assistant/core/config.py` — `.env` loader, `Settings`, `FeatureFlags`
- `care_assistant/core/prompts.py` — Markdown prompt loader (`prompts/*.md`)
- `care_assistant/core/events.py` — `SessionEvent`, `SessionEventType`, `SessionState`, `TranscriptTurn`
- `care_assistant/core/orchestrator.py` — Session lifecycle controller tying trigger, display, voice, optional memory, and optional post-session analyzer together
- `care_assistant/core/entrypoint.py` — CLI entrypoint (`--dry-run`, `--check`)
- `care_assistant/voice/pipecat_gemini.py` — Pipecat `LocalAudioTransport` + `GeminiLiveLLMService` wrapper (default mode)
- `care_assistant/voice/pipecat_cascaded.py` — Optional cascaded STT → LLM → TTS adapter (`VOICE_PIPELINE_MODE=cascaded`)
- `care_assistant/voice/observer.py` — Frame-agnostic live transcript buffering & audio diagnostics
- `care_assistant/triggers/terminal.py` — Keyboard/stdin fallback trigger (`start`, `pause`, `resume`, `end`, `quit`)
- `care_assistant/display/terminal.py` — Terminal status and speaker-labeled transcript display
- `care_assistant/memory/sqlite_store.py` — Single-file WAL SQLite repository (`MemoryStore`)
- `care_assistant/memory/tools.py` — Read-only `patient_facts` tools + optional `log_cognitive_checkin`
- `care_assistant/analysis/post_session.py` — Optional post-session analyzers (`local`, `anthropic`) with non-diagnostic guardrails
- `scripts/list_audio_devices.py` — PyAudio/PortAudio device index inspector for Arch Linux & Raspberry Pi 4B
- `scripts/seed_synthetic_data.py` — Idempotent synthetic-only SQLite seed script

# Care Assistant (Working Codename)

Modular, proactive, real-time voice assistant for Alzheimer's and dementia care (science fair engineering project).

> **Working codename notice:** All code, prompts, and filenames are decoupled from the product name. Set `APP_NAME` in `.env` to rename at any time.
>
> **Safety & data notice:** Strictly **non-diagnostic**. No medical advice, diagnosis, or clinical claims. Development and demos use **synthetic/simulated patient data only**.

## Status

**Phase 3 code is complete** (live Pipecat + Gemini Live voice loop working on Arch Linux with calm half-duplex buffering, SQLite WAL memory, read-only live fact tools, synthetic seeding, and post-session non-diagnostic analysis). See [`AGENTS.md`](AGENTS.md) for agent onboarding, [`PLAN.md`](PLAN.md) for the full phased roadmap, and [`HANDOFF_LOG.md`](HANDOFF_LOG.md) for the latest handoffs.

## Stack & Design Principles

- **Language & tooling:** Python 3.10+ managed with [`uv`](https://docs.astral.sh/uv/) (`pyproject.toml`)
- **Live voice pipeline:** Pipecat + Gemini Live (single-stream speech-to-speech; **no** cascaded VAD -> STT -> LLM -> TTS pipeline)
- **Persistence:** Local single-file SQLite (`sqlite3`, stored under gitignored `data/`)
- **Portability:** Developed on Arch Linux (`x86_64`), targeted at Raspberry Pi 4B (`aarch64`)
- **Hardware abstraction:** Triggers (sensors) and displays sit behind abstract Protocols with local terminal/keyboard fallbacks
- **Post-session reasoning:** Optional async hook (e.g., Claude Haiku 5.5) strictly outside the live voice loop

## Quickstart (Local Check & Dry Run)

```bash
cp .env.example .env
# Edit .env with your API key, model name, and audio device settings (never commit .env)

# Install minimal core + dev tooling
uv sync --extra dev

# Verify redacted config & Markdown prompts
uv run care-assistant --check

# Test interactive terminal lifecycle without mic or API key
uv run care-assistant --dry-run

# Run unit tests and linter
uv run pytest
uv run ruff check .
```

### Installing Voice Dependencies (Phase 1+)

System audio prerequisite (`PortAudio`):

- **Arch Linux:** `sudo pacman -S portaudio`
- **Raspberry Pi OS (`aarch64`):** `sudo apt-get install -y portaudio19-dev python3-pyaudio alsa-utils`

Then install the voice extra:

```bash
uv sync --extra voice --extra dev
```

*(Optional extras reserved for later phases: `--extra analysis`, `--extra rpi`.)*

## Multi-Agent Coordination

Two agents collaborate through GitHub (`main` is the single source of truth):

- **Agent A (Builder):** Feature branches `agent-a/...` for bulk implementation, boilerplate, and tests.
- **Agent B (Architect / Debugger):** Feature branches `agent-b/...` for system design, plan updates, tricky integrations, UI/dashboard design, and persistent bugs.

Always read `PLAN.md` and the latest entries in `HANDOFF_LOG.md` before making edits, and append a handoff entry with every push/PR.

## Workspace Note

The repository root currently also contains starter web template files (`package.json`, `index.html`, `src/`, `vite.config.ts`). They are left untouched during Python foundation work and may be repurposed or replaced when building the decoupled Phase 5 caregiver dashboard.

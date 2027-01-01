# Care Assistant (Working Codename)

Modular, proactive, real-time voice assistant for Alzheimer's and dementia care (science fair engineering project).

> **Working codename notice:** All code, prompts, and filenames are decoupled from the product name. Set `APP_NAME` in `.env` to rename at any time.
>
> **Safety & data notice:** Strictly **non-diagnostic**. No medical advice, diagnosis, or clinical claims. Development and demos use **synthetic/simulated patient data only**.

## Status

**Phases 4B–4E code are complete** (live Pipecat + Gemini Live voice loop working on Arch Linux, optional cascaded STT → LLM → TTS adapter, SQLite WAL memory, Gemini/Anthropic/local post-session analysis, phase-gated CVLT runner, scheduler, local web kiosk with touch controls, optional GPIO sensor trigger adapter, and optional offline wakeword trigger with strict ALSA mic handoff). See [`AGENTS.md`](AGENTS.md) for agent onboarding, [`PLAN.md`](PLAN.md) for the full phased roadmap, and [`HANDOFF_LOG.md`](HANDOFF_LOG.md) for the latest handoffs.

## Stack & Design Principles

- **Language & tooling:** Python 3.10+ managed with [`uv`](https://docs.astral.sh/uv/) (`pyproject.toml`)
- **Live voice pipeline:** Pipecat + Gemini Live by default (single-stream speech-to-speech), with an optional `VOICE_PIPELINE_MODE=cascaded` STT → LLM → TTS adapter for exact-timed CVLT word delivery and swappable providers
- **Persistence:** Local single-file SQLite (`sqlite3`, stored under gitignored `data/`)
- **Portability:** Developed on Arch Linux (`x86_64`), targeted at Raspberry Pi 4B (`aarch64`)
- **Hardware abstraction:** Triggers (sensors & wakeword) and displays sit behind abstract Protocols with local terminal/keyboard fallbacks
- **Post-session reasoning:** Optional async hook (Gemini, Claude Haiku 5.5, or offline local) strictly outside the live voice loop

## Quickstart (Local Check & Dry Run)

```bash
cp .env.example .env
# Edit .env with your API key, model name, and audio device settings (never commit .env)

# Install minimal core + dev tooling
uv sync --extra dev

# Verify redacted config & Markdown prompts
uv run care-assistant --check

# Also make one REAL request per configured provider (Groq/Deepgram/Brave/Gemini/...)
uv run care-assistant --check-live

# Test interactive terminal lifecycle without mic or API key
uv run care-assistant --dry-run

# Run unit tests and linter
uv run pytest
uv run ruff check .
```

### Installing Voice Dependencies (Phase 1+)

System audio prerequisite (`PortAudio`):

- **Arch Linux:** `sudo pacman -S portaudio`
- **Raspberry Pi OS (`aarch64`):** `sudo apt-get install -y portaudio19-dev python3-pyaudio alsa-utils python3-gpiozero`

Then install the extras you need:

```bash
# Voice loop only (Arch Linux / Pi 4B)
uv sync --extra voice --extra dev

# With optional Raspberry Pi GPIO sensors (Phase 4) and/or offline wakeword (Phase 4A)
uv sync --extra voice --extra rpi --extra wakeword

# Optional segmented voice pipeline (Phase 4E)
uv sync --extra segmented-groq
# Or swap provider extras: --extra cascaded / cascaded-anthropic / cascaded-openai / cascaded-local
```

Set `VOICE_PIPELINE_MODE=segmented` and configure `STT_PROVIDER`, `CASCADE_LLM_PROVIDER`, `TTS_PROVIDER` (plus keys/models/voice) in `.env`. Leave `VOICE_PIPELINE_MODE=unified` (default) for the standard single-stream Gemini Live loop.

### Raspberry Pi 4B & Sensor Trigger Notes (Phase 4)

- Run `uv run python scripts/list_audio_devices.py` to inspect ALSA/PortAudio device indices, then set `INPUT_DEVICE_INDEX` / `OUTPUT_DEVICE_INDEX` in `.env` (leave blank for OS default).
- Set `ENABLE_SENSOR_TRIGGER=true` and `SENSOR_TYPE=pir` (default BCM `SENSOR_GPIO_PIN=17`) or `SENSOR_TYPE=ultrasonic` (`SENSOR_GPIO_PIN=23`, `SENSOR_ECHO_PIN=24` — use a voltage divider on 5V HC-SR04 echo pins before connecting to a 3.3V Pi GPIO pin).
- Set `ENABLE_WAKEWORD=true` to enable local offline `openWakeWord` detection (`WAKEWORD_MODEL="hey_jarvis"` default; built-ins include `alexa`, `hey_jarvis`, `hey_mycroft`, `hey_rhasspy`, `weather`, and `timers`, or pass a path to a custom `.onnx` model file). Because `tflite-runtime` only ships wheels up to Python 3.11, run `uv python pin 3.11 && rm -rf .venv && uv sync --extra voice --extra wakeword --extra dev` when switching from Python 3.12+/3.14. The terminal keyboard trigger stays active alongside sensors and wakeword, and the wakeword mic stream closes cleanly before every live voice session.

*(Optional extra for Anthropic/Gemini post-session analysis: `--extra analysis`.)*

## Multi-Agent Coordination

Two agents collaborate through GitHub (`main` is the single source of truth):

- **Agent A (Builder):** Feature branches `agent-a/...` for bulk implementation, boilerplate, and tests.
- **Agent B (Architect / Debugger):** Feature branches `agent-b/...` for system design, plan updates, tricky integrations, UI/dashboard design, and persistent bugs.

Always read `PLAN.md` and the latest entries in `HANDOFF_LOG.md` before making edits, and append a handoff entry with every push/PR.

## Workspace Note

The repository root currently also contains starter web template files (`package.json`, `index.html`, `src/`, `vite.config.ts`). They are left untouched during Python foundation work and may be repurposed or replaced when building the decoupled Phase 5 caregiver dashboard.

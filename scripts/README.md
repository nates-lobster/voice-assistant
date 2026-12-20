# Scripts

Planned local utility scripts (no secrets or real patient data):

- **Phase 1 — `list_audio_devices.py`:** Lists PyAudio/PortAudio input and output device indices for configuring `INPUT_DEVICE_INDEX` and `OUTPUT_DEVICE_INDEX` in `.env` on Arch Linux (`x86_64`) and Raspberry Pi 4B (`aarch64`).
- **Phase 2 — `seed_synthetic_data.py`:** Seeds `data/assistant.db` with clearly labeled **synthetic/simulated** patient facts for testing and science fair demos.

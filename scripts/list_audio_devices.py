"""List local PyAudio/PortAudio device indices for `.env` configuration.

Usage:
    uv run python scripts/list_audio_devices.py
"""

from __future__ import annotations

import sys


def main() -> int:
    try:
        import pyaudio
    except ImportError:
        print(
            "PyAudio is not installed. Install PortAudio on your OS and run "
            "`uv sync --extra voice` first.",
            file=sys.stderr,
        )
        return 1

    audio = pyaudio.PyAudio()
    try:
        count = audio.get_device_count()
        print(f"Found {count} audio device(s):\n")
        for index in range(count):
            info = audio.get_device_info_by_index(index)
            name = info.get("name", "Unknown")
            max_in = int(info.get("maxInputChannels", 0))
            max_out = int(info.get("maxOutputChannels", 0))
            rate = info.get("defaultSampleRate", "?")
            print(f"  [{index:>2}] {name}  (in={max_in}, out={max_out}, default_rate={rate} Hz)")
        print("\nSet INPUT_DEVICE_INDEX and OUTPUT_DEVICE_INDEX in your local `.env`.")
    finally:
        audio.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

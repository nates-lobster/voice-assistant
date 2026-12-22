"""List local PyAudio/PortAudio device indices and test speaker output.

Usage:
    uv run python scripts/list_audio_devices.py
    uv run python scripts/list_audio_devices.py --play-test
    uv run python scripts/list_audio_devices.py --play-test --output-device 1 --rate 24000
"""

from __future__ import annotations

import argparse
import math
import struct
import sys


def _supports_rate(audio, index: int, *, rate: int, is_input: bool) -> bool:  # type: ignore[no-untyped-def]
    try:
        import pyaudio

        kwargs = {
            "rate": rate,
            "input_device": index if is_input else None,
            "input_channels": 1 if is_input else None,
            "input_format": pyaudio.paInt16 if is_input else None,
            "output_device": None if is_input else index,
            "output_channels": None if is_input else 1,
            "output_format": None if is_input else pyaudio.paInt16,
        }
        return bool(audio.is_format_supported(**kwargs))
    except Exception:
        return False


def _play_test_tone(audio, *, output_device: int | None, rate: int) -> None:  # type: ignore[no-untyped-def]
    import pyaudio

    duration_s = 0.5
    freq_hz = 440.0
    total_frames = int(rate * duration_s)
    samples = bytearray()
    for i in range(total_frames):
        # Soft fade in/out envelope to avoid clicks.
        env = min(1.0, i / 800.0, (total_frames - i) / 800.0)
        value = int(8000 * env * math.sin(2.0 * math.pi * freq_hz * i / rate))
        samples.extend(struct.pack("<h", value))

    stream = audio.open(
        format=pyaudio.paInt16,
        channels=1,
        rate=rate,
        output=True,
        output_device_index=output_device,
    )
    try:
        stream.write(bytes(samples))
    finally:
        stream.stop_stream()
        stream.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect PyAudio/PortAudio devices and optionally play a 0.5s test tone."
    )
    parser.add_argument("--play-test", action="store_true", help="Play a gentle 440 Hz tone.")
    parser.add_argument(
        "--output-device",
        type=int,
        default=None,
        help="Optional output device index for --play-test (default: OS default).",
    )
    parser.add_argument(
        "--rate",
        type=int,
        default=24000,
        help="Output sample rate for --play-test (default: 24000 Hz, matching Gemini Live).",
    )
    args = parser.parse_args(argv)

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
        default_in = None
        default_out = None
        try:
            default_in = int(audio.get_default_input_device_info()["index"])
        except Exception:
            pass
        try:
            default_out = int(audio.get_default_output_device_info()["index"])
        except Exception:
            pass

        count = audio.get_device_count()
        print(f"Found {count} audio device(s) (default in={default_in}, default out={default_out}):\n")
        for index in range(count):
            info = audio.get_device_info_by_index(index)
            name = info.get("name", "Unknown")
            max_in = int(info.get("maxInputChannels", 0))
            max_out = int(info.get("maxOutputChannels", 0))
            rate = info.get("defaultSampleRate", "?")
            tags: list[str] = []
            if index == default_in:
                tags.append("DEFAULT_IN")
            if index == default_out:
                tags.append("DEFAULT_OUT")
            if max_in > 0:
                tags.append("16k_in=OK" if _supports_rate(audio, index, rate=16000, is_input=True) else "16k_in=NO")
            if max_out > 0:
                tags.append("24k_out=OK" if _supports_rate(audio, index, rate=24000, is_input=False) else "24k_out=NO")
            tag_str = f"  [{', '.join(tags)}]" if tags else ""
            print(f"  [{index:>2}] {name}  (in={max_in}, out={max_out}, default={rate} Hz){tag_str}")

        if args.play_test:
            print(f"\nPlaying 0.5s test tone on device={args.output_device} at {args.rate} Hz...")
            _play_test_tone(audio, output_device=args.output_device, rate=args.rate)
            print("Test tone complete.")
        else:
            print("\nTip: pass --play-test to verify speaker output at 24000 Hz.")
            print("Set INPUT_DEVICE_INDEX and OUTPUT_DEVICE_INDEX in your local `.env`.")
    finally:
        audio.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

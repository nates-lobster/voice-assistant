"""Optional offline wakeword trigger adapter (Phase 4A) with strict mic ownership handoff.

Mic ownership rule (critical for ALSA / Raspberry Pi 4B):
- `pause()` stops the polling loop, waits for exit, and CLOSES the audio input stream
  *before* `PipecatGeminiLiveAdapter.start()` opens `LocalAudioTransport`.
- `resume()` resets engine state, re-opens the audio stream, and resumes listening
  *after* `PipecatGeminiLiveAdapter.stop()` releases the microphone.

All third-party imports (`openwakeword`, `numpy`, `pyaudio`) are deferred until runtime
so core/voice-only environments and unit tests work with zero extra packages installed.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

from care_assistant.core.events import SessionEvent, SessionEventType
from care_assistant.triggers.base import EventEmitter

logger = logging.getLogger(__name__)


class WakeWordDependencyError(RuntimeError):
    """Raised when optional wakeword or audio capture dependencies are missing."""


class WakeWordEngine(Protocol):
    """Provider-agnostic offline wakeword scoring interface."""

    @property
    def model_name(self) -> str:
        """Identifier of the loaded wakeword phrase/model."""
        ...

    def detect(self, pcm16_frame: bytes) -> float:
        """Score a mono 16 kHz PCM16 frame and return confidence in [0.0, 1.0]."""
        ...

    def reset(self) -> None:
        """Clear rolling audio buffers after a pause or trigger event."""
        ...


class AudioFrameSource(Protocol):
    """Closeable PCM16 microphone reader so ALSA devices are released cleanly during live calls."""

    def open(self) -> None:
        """Open the microphone capture stream."""
        ...

    def read(self, num_samples: int) -> bytes:
        """Read `num_samples` mono 16-bit PCM samples (little-endian)."""
        ...

    def close(self) -> None:
        """Stop and fully close the underlying audio capture device/stream."""
        ...


class PyAudioFrameSource:
    """Lazy PyAudio input stream wrapper (16 kHz mono PCM16)."""

    def __init__(
        self,
        *,
        sample_rate: int = 16000,
        chunk_samples: int = 1280,
        input_device_index: int | None = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.chunk_samples = chunk_samples
        self.input_device_index = input_device_index
        self._pa: Any | None = None
        self._stream: Any | None = None

    def open(self) -> None:
        if self._stream is not None:
            return
        try:
            import pyaudio
        except ImportError as exc:
            raise WakeWordDependencyError(
                "Missing 'pyaudio' for local wakeword capture. "
                "Install PortAudio and run `uv sync --extra voice`."
            ) from exc

        pa = pyaudio.PyAudio()
        try:
            stream = pa.open(
                format=pyaudio.paInt16,
                channels=1,
                rate=self.sample_rate,
                input=True,
                input_device_index=self.input_device_index,
                frames_per_buffer=self.chunk_samples,
            )
        except Exception:
            pa.terminate()
            raise
        self._pa = pa
        self._stream = stream
        logger.debug(
            "Opened wakeword mic stream (%d Hz, device=%s)",
            self.sample_rate,
            self.input_device_index,
        )

    def read(self, num_samples: int) -> bytes:
        stream = self._stream
        if stream is None:
            return b""
        return bytes(stream.read(num_samples, exception_on_overflow=False))

    def close(self) -> None:
        stream = self._stream
        pa = self._pa
        self._stream = None
        self._pa = None
        if stream is not None:
            try:
                stream.stop_stream()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
        if pa is not None:
            try:
                pa.terminate()
            except Exception:
                pass
        logger.debug("Closed wakeword mic stream")


class OpenWakeWordEngine:
    """Lazy `openWakeWord` engine (local CPU inference, zero cloud traffic while idle).

    Prefers `inference_framework="onnx"` so it works cleanly across Python 3.10+
    without requiring legacy `tflite-runtime` wheels. Accepts either a built-in
    model name (e.g. `hey_jarvis`, `alexa`, `hey_mycroft`) or a path to a custom
    `.onnx` wakeword model file.
    """

    def __init__(self, *, model_name: str = "hey_jarvis") -> None:
        self._model_name = model_name.strip() or "hey_jarvis"
        self._model: Any | None = None
        self._np: Any | None = None

    @property
    def model_name(self) -> str:
        return self._model_name

    def _ensure_loaded(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            from pathlib import Path

            import numpy as np
            import openwakeword
            from openwakeword.model import Model
        except ImportError as exc:
            raise WakeWordDependencyError(
                "Missing optional dependency 'openwakeword'. "
                "Install it with `uv sync --extra wakeword` (recommended on Python 3.11)."
            ) from exc

        self._np = np
        model_path = Path(self._model_name)
        if not model_path.exists() and hasattr(openwakeword, "utils"):
            download_models = getattr(openwakeword.utils, "download_models", None)
            if callable(download_models):
                try:
                    download_models(model_names=[self._model_name])
                except Exception as exc:
                    logger.warning(
                        "Could not auto-download wakeword model '%s': %s. "
                        "Run `uv run python -c \"import openwakeword.utils; openwakeword.utils.download_models()\"`.",
                        self._model_name,
                        exc,
                    )

        try:
            self._model = Model(
                wakeword_models=[self._model_name],
                inference_framework="onnx",
            )
        except TypeError:
            try:
                self._model = Model(wakeword_models=[self._model_name])
            except TypeError:
                self._model = Model()
        except Exception as exc:
            raise WakeWordDependencyError(
                f"Failed to load wakeword model '{self._model_name}': {exc}. "
                "Try running `uv run python -c \"import openwakeword.utils; "
                "openwakeword.utils.download_models()\"`."
            ) from exc
        logger.info("Loaded openWakeWord model '%s' (onnx)", self._model_name)
        return self._model

    def detect(self, pcm16_frame: bytes) -> float:
        if not pcm16_frame:
            return 0.0
        model = self._ensure_loaded()
        samples = self._np.frombuffer(pcm16_frame, dtype=self._np.int16)
        prediction = model.predict(samples)
        if not isinstance(prediction, dict) or not prediction:
            return 0.0
        if self._model_name in prediction:
            return float(prediction[self._model_name])
        return float(max(prediction.values()))

    def reset(self) -> None:
        model = self._model
        if model is not None and hasattr(model, "reset"):
            model.reset()


class WakeWordTriggerAdapter:
    """Listens locally for a wake phrase and emits `START_SESSION`.

    Exposes explicit `pause()` and `resume()` coroutines so `SessionOrchestrator`
    releases the microphone before starting Gemini Live and re-acquires it after
    teardown. Conforms to `TriggerAdapter`.
    """

    def __init__(
        self,
        *,
        engine: WakeWordEngine | None = None,
        audio_source: AudioFrameSource | None = None,
        provider: str = "openwakeword",
        model_name: str = "hey_jarvis",
        threshold: float = 0.5,
        cooldown_s: float = 4.0,
        sample_rate: int = 16000,
        chunk_samples: int = 1280,
        input_device_index: int | None = None,
        release_delay_ms: int = 200,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        normalized_provider = provider.strip().lower() or "openwakeword"
        if engine is None:
            if normalized_provider != "openwakeword":
                raise ValueError(
                    f"Unsupported WAKEWORD_PROVIDER: {provider!r} (expected 'openwakeword')."
                )
            engine = OpenWakeWordEngine(model_name=model_name)

        if audio_source is None:
            audio_source = PyAudioFrameSource(
                sample_rate=sample_rate,
                chunk_samples=chunk_samples,
                input_device_index=input_device_index,
            )

        self.provider = normalized_provider
        self.engine = engine
        self.audio_source = audio_source
        self.threshold = threshold
        self.cooldown_s = max(0.0, cooldown_s)
        self.chunk_samples = max(160, chunk_samples)
        self.release_delay_s = max(0.0, release_delay_ms / 1000.0)
        self._clock = clock

        self._emit: EventEmitter | None = None
        self._task: asyncio.Task[None] | None = None
        self._running = False
        self._paused = False
        self._mic_open = False
        self._last_trigger_at: float | None = None

    @property
    def is_mic_open(self) -> bool:
        return self._mic_open

    @property
    def source_name(self) -> str:
        return f"wakeword:{self.engine.model_name}"

    async def start(self, emit: EventEmitter) -> None:
        if self._running:
            return
        self._emit = emit
        self._running = True
        self._paused = False
        await self._open_and_spawn_loop()

    async def pause(self) -> None:
        """Stop listening and fully release the microphone device before live voice starts."""
        if not self._running or self._paused:
            return
        self._paused = True
        await self._stop_loop_and_close_mic()
        if self.release_delay_s > 0:
            await asyncio.sleep(self.release_delay_s)

    async def resume(self) -> None:
        """Re-open the microphone and resume wakeword detection after live voice stops."""
        if not self._running or not self._paused:
            return
        if self.release_delay_s > 0:
            await asyncio.sleep(self.release_delay_s)

        retry_delays = (0.0, 0.3, 0.6)
        last_exc: Exception | None = None
        for attempt, delay in enumerate(retry_delays, start=1):
            if not self._running:
                return
            if delay > 0:
                await asyncio.sleep(delay)
            try:
                self.engine.reset()
                await self._open_and_spawn_loop()
                self._paused = False
                logger.info("Wakeword '%s' resumed listening.", self.engine.model_name)
                return
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Wakeword mic reopen attempt %d/%d failed: %s",
                    attempt,
                    len(retry_delays),
                    exc,
                )

        assert last_exc is not None
        raise last_exc

    async def stop(self) -> None:
        self._running = False
        self._paused = False
        await self._stop_loop_and_close_mic()
        self._emit = None

    async def _open_and_spawn_loop(self) -> None:
        self.audio_source.open()
        self._mic_open = True
        self._task = asyncio.create_task(self._listen_loop())

    async def _stop_loop_and_close_mic(self) -> None:
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        if self._mic_open:
            self._mic_open = False
            self.audio_source.close()

    async def _listen_loop(self) -> None:
        while self._running and not self._paused:
            try:
                frame = await asyncio.to_thread(self.audio_source.read, self.chunk_samples)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Wakeword audio read error: %s", exc)
                await asyncio.sleep(0.1)
                continue

            if not frame:
                await asyncio.sleep(0.02)
                continue

            try:
                score = await asyncio.to_thread(self.engine.detect, frame)
            except WakeWordDependencyError as exc:
                logger.error("Wakeword disabled due to setup error: %s", exc)
                break
            except Exception as exc:
                logger.warning("Wakeword inference error: %s", exc)
                await asyncio.sleep(1.0)
                continue

            if score >= self.threshold:
                now = self._clock()
                if self._last_trigger_at is not None and (now - self._last_trigger_at) < self.cooldown_s:
                    continue
                self._last_trigger_at = now
                self.engine.reset()
                emit = self._emit
                if emit is not None:
                    await emit(
                        SessionEvent(
                            event_type=SessionEventType.START_SESSION,
                            source=self.source_name,
                            metadata={
                                "provider": self.provider,
                                "model": self.engine.model_name,
                                "score": round(float(score), 4),
                            },
                        )
                    )

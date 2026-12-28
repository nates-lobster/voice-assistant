"""Resident local Piper TTS runtime, thread-safe lock, and filler audio bank.

Keeps the heavy Piper `.onnx` model (e.g. `en_US-ryan-medium`, ~63 MB, 22,050 Hz)
loaded once in memory across sessions, serializes all synthesis calls with a
single lock because the underlying `espeak-ng` phonemizer is not thread-safe,
and optionally pre-renders short filler WAV clips to mask STT -> LLM -> TTS
latency on CPU-only Raspberry Pi 4B hardware.

All `piper-tts` and `pipecat-ai` imports are deferred so unit tests and
non-voice environments run cleanly with stdlib only.
"""

from __future__ import annotations

import asyncio
import functools
import io
import logging
import re
import threading
import wave
from collections.abc import AsyncGenerator, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from weakref import WeakKeyDictionary

logger = logging.getLogger(__name__)

DEFAULT_PIPER_VOICE = "en_US-ryan-medium"
DEFAULT_PIPER_SAMPLE_RATE = 22050
DEFAULT_FILLER_PHRASES: tuple[str, ...] = (
    "Got it.",
    "One sec.",
    "Let me check.",
)


@dataclass(frozen=True)
class FillerClip:
    """Pre-rendered raw PCM16 audio clip ready to push as an output frame."""

    phrase: str
    pcm_bytes: bytes
    sample_rate: int = DEFAULT_PIPER_SAMPLE_RATE
    num_channels: int = 1
    wav_path: Path | None = None


def _slugify_phrase(phrase: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", phrase.strip().lower()).strip("_")
    return cleaned or "filler"


def _resolve_onnx_model_path(voice: str, model_dir: Path | None) -> Path | None:
    """Resolve an existing local `.onnx` file path for a voice name or path."""
    candidate = Path(voice)
    if candidate.suffix == ".onnx" and candidate.is_file():
        return candidate
    if model_dir is not None:
        direct = model_dir / f"{voice}.onnx"
        if direct.is_file():
            return direct
    return None


def _default_load_piper_voice(model_path: Path, *, use_cuda: bool = False) -> Any:
    from piper.voice import PiperVoice  # type: ignore[import-not-found]

    config_path = model_path.with_suffix(".onnx.json")
    if config_path.is_file():
        return PiperVoice.load(str(model_path), config_path=str(config_path), use_cuda=use_cuda)
    return PiperVoice.load(str(model_path), use_cuda=use_cuda)


def _extract_voice_sample_rate(voice_obj: Any, fallback: int = DEFAULT_PIPER_SAMPLE_RATE) -> int:
    config = getattr(voice_obj, "config", None)
    sample_rate = getattr(config, "sample_rate", None)
    if isinstance(sample_rate, int) and sample_rate > 0:
        return sample_rate
    return fallback


def _default_synthesize_pcm(voice_obj: Any, text: str) -> tuple[bytes, int]:
    """Synthesize text with a loaded `PiperVoice` instance into PCM16 bytes."""
    sample_rate = _extract_voice_sample_rate(voice_obj)

    if hasattr(voice_obj, "synthesize_wav"):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate)
            voice_obj.synthesize_wav(text, wav_file)
        buf.seek(0)
        with wave.open(buf, "rb") as wav_read:
            return wav_read.readframes(wav_read.getnframes()), wav_read.getframerate()

    if hasattr(voice_obj, "synthesize"):
        result = voice_obj.synthesize(text)
        chunks: list[bytes] = []
        if isinstance(result, (bytes, bytearray)):
            return bytes(result), sample_rate
        for item in result:
            audio_bytes = getattr(item, "audio_int16_bytes", None)
            if isinstance(audio_bytes, (bytes, bytearray)):
                chunks.append(bytes(audio_bytes))
            elif isinstance(item, (bytes, bytearray)):
                chunks.append(bytes(item))
        if chunks:
            return b"".join(chunks), sample_rate

    raise RuntimeError("Loaded Piper voice does not expose synthesize_wav or synthesize.")


def _write_wav_file(path: Path, pcm_bytes: bytes, sample_rate: int, num_channels: int = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(num_channels)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_bytes)


class PiperVoiceRegistry:
    """Process-wide resident cache and serialization lock for local Piper models."""

    def __init__(
        self,
        *,
        loader: Callable[..., Any] | None = None,
        synthesizer: Callable[[Any, str], tuple[bytes, int]] | None = None,
    ) -> None:
        self._loader = loader or _default_load_piper_voice
        self._synthesizer = synthesizer or _default_synthesize_pcm
        self._load_lock = threading.Lock()
        self._synth_lock = threading.Lock()
        self._async_locks: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
            WeakKeyDictionary()
        )
        self._voices: dict[tuple[str, str], Any] = {}
        self.load_count = 0

    @property
    def synth_lock(self) -> threading.Lock:
        """Single lock serializing all `espeak-ng` / Piper synthesis calls."""
        return self._synth_lock

    def _get_async_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        lock = self._async_locks.get(loop)
        if lock is None:
            lock = asyncio.Lock()
            self._async_locks[loop] = lock
        return lock

    def _cache_key(self, voice: str, model_dir: Path | None) -> tuple[str, str]:
        return (voice.strip(), str(model_dir.resolve()) if model_dir is not None else "")

    def get_cached_voice(self, voice: str, model_dir: Path | None = None) -> Any | None:
        return self._voices.get(self._cache_key(voice, model_dir))

    def load_voice(
        self,
        voice: str = DEFAULT_PIPER_VOICE,
        *,
        model_dir: Path | None = None,
        use_cuda: bool = False,
    ) -> Any | None:
        """Load the `.onnx` voice once and keep it resident in memory.

        Returns `None` when the local `.onnx` file is not present yet (e.g.
        before `PiperTTSService` downloads it on first run).
        """
        key = self._cache_key(voice, model_dir)
        with self._load_lock:
            existing = self._voices.get(key)
            if existing is not None:
                return existing
            model_path = _resolve_onnx_model_path(voice, model_dir)
            if model_path is None:
                return None
            loaded = self._loader(model_path, use_cuda=use_cuda)
            self._voices[key] = loaded
            self.load_count += 1
            logger.info("Loaded resident Piper voice '%s' from %s", voice, model_path)
            return loaded

    def remember_voice(self, voice: str, voice_obj: Any, *, model_dir: Path | None = None) -> None:
        """Register an already-loaded `PiperVoice` object for reuse across sessions."""
        if voice_obj is None:
            return
        key = self._cache_key(voice, model_dir)
        with self._load_lock:
            if key not in self._voices:
                self._voices[key] = voice_obj
                self.load_count += 1

    def synthesize_pcm(self, voice_obj: Any, text: str) -> tuple[bytes, int]:
        """Thread-safely synthesize `text` into PCM16 bytes under `synth_lock`."""
        with self._synth_lock:
            return self._synthesizer(voice_obj, text)

    async def serialize_async_generator(
        self,
        gen_factory: Callable[[], AsyncGenerator[Any, None]],
    ) -> AsyncGenerator[Any, None]:
        """Serialize an async synthesis generator against both async and thread callers."""
        async_lock = self._get_async_lock()
        async with async_lock:
            await asyncio.to_thread(self._synth_lock.acquire)
            try:
                async for item in gen_factory():
                    yield item
            finally:
                self._synth_lock.release()

    def clear(self) -> None:
        """Drop cached voices (intended for tests or explicit model reloads)."""
        with self._load_lock:
            self._voices.clear()
            self.load_count = 0


_DEFAULT_REGISTRY = PiperVoiceRegistry()


def get_default_piper_registry() -> PiperVoiceRegistry:
    """Return the process-wide resident Piper voice registry."""
    return _DEFAULT_REGISTRY


class FillerAudioBank:
    """Round-robin bank of pre-rendered short filler clips for latency masking."""

    def __init__(self, clips: Sequence[FillerClip] = ()) -> None:
        self._clips: tuple[FillerClip, ...] = tuple(clips)
        self._index = 0
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._clips)

    @property
    def is_ready(self) -> bool:
        return bool(self._clips)

    @property
    def clips(self) -> tuple[FillerClip, ...]:
        return self._clips

    def next_clip(self) -> FillerClip | None:
        """Return the next filler clip in round-robin order, or None if empty."""
        if not self._clips:
            return None
        with self._lock:
            clip = self._clips[self._index % len(self._clips)]
            self._index += 1
            return clip

    @classmethod
    def prerender(
        cls,
        phrases: Sequence[str] = DEFAULT_FILLER_PHRASES,
        *,
        voice_obj: Any,
        registry: PiperVoiceRegistry | None = None,
        output_dir: Path | None = None,
        synthesizer: Callable[[Any, str], tuple[bytes, int]] | None = None,
    ) -> FillerAudioBank:
        """Pre-render short filler phrases once at startup using the shared lock."""
        active_registry = registry or _DEFAULT_REGISTRY
        clips: list[FillerClip] = []
        for raw_phrase in phrases:
            phrase = raw_phrase.strip()
            if not phrase:
                continue
            if synthesizer is not None:
                with active_registry.synth_lock:
                    pcm_bytes, sample_rate = synthesizer(voice_obj, phrase)
            else:
                pcm_bytes, sample_rate = active_registry.synthesize_pcm(voice_obj, phrase)
            if not pcm_bytes:
                continue
            wav_path: Path | None = None
            if output_dir is not None:
                wav_path = output_dir / f"{_slugify_phrase(phrase)}.wav"
                _write_wav_file(wav_path, pcm_bytes, sample_rate)
            clips.append(
                FillerClip(
                    phrase=phrase,
                    pcm_bytes=pcm_bytes,
                    sample_rate=sample_rate,
                    wav_path=wav_path,
                )
            )
        logger.info("Pre-rendered %d Piper filler clip(s)", len(clips))
        return cls(clips)


def _apply_piper_voice_pacing(
    voice_obj: Any,
    *,
    length_scale: float | None = None,
    sentence_silence: float | None = None,
) -> None:
    """Apply optional pacing defaults directly on a loaded `PiperVoice.config`."""
    config = getattr(voice_obj, "config", None)
    if config is None:
        return
    if length_scale is not None and length_scale > 0 and hasattr(config, "length_scale"):
        try:
            config.length_scale = float(length_scale)
        except Exception:
            pass
    if (
        sentence_silence is not None
        and sentence_silence >= 0
        and hasattr(config, "sentence_silence")
    ):
        try:
            config.sentence_silence = float(sentence_silence)
        except Exception:
            pass


def attach_cached_voice_and_lock(
    tts_service: Any,
    *,
    voice: str,
    model_dir: Path | None,
    registry: PiperVoiceRegistry,
    length_scale: float | None = None,
    sentence_silence: float | None = None,
) -> Any:
    """Attach a cached `PiperVoice` (if present) and serialize `run_tts` with one lock."""
    cached_voice = registry.get_cached_voice(voice, model_dir)
    if cached_voice is None:
        cached_voice = registry.load_voice(voice, model_dir=model_dir, use_cuda=False)
    if cached_voice is not None:
        _apply_piper_voice_pacing(
            cached_voice,
            length_scale=length_scale,
            sentence_silence=sentence_silence,
        )
        for attr in ("_voice", "_piper_voice"):
            if hasattr(tts_service, attr):
                setattr(tts_service, attr, cached_voice)

    original_run_tts = getattr(tts_service, "run_tts", None)
    if callable(original_run_tts) and not getattr(tts_service, "_piper_lock_wrapped", False):

        @functools.wraps(original_run_tts)
        async def _locked_run_tts(*args: Any, **kwargs: Any) -> AsyncGenerator[Any, None]:
            async for frame in registry.serialize_async_generator(
                lambda: original_run_tts(*args, **kwargs)
            ):
                # Capture voice object if PiperTTSService lazily loaded it on first run.
                for attr in ("_voice", "_piper_voice"):
                    loaded = getattr(tts_service, attr, None)
                    if loaded is not None:
                        _apply_piper_voice_pacing(
                            loaded,
                            length_scale=length_scale,
                            sentence_silence=sentence_silence,
                        )
                        registry.remember_voice(voice, loaded, model_dir=model_dir)
                        break
                yield frame

        tts_service.run_tts = _locked_run_tts
        tts_service._piper_lock_wrapped = True
        tts_service._piper_registry = registry

    return tts_service


def _import_sentence_aggregation_mode() -> Any | None:
    try:
        from pipecat.services.tts_service import TextAggregationMode

        return getattr(TextAggregationMode, "SENTENCE", None)
    except ImportError:
        return None


def build_piper_tts_service(
    service_cls: type[Any],
    *,
    voice: str = "",
    sample_rate: int = DEFAULT_PIPER_SAMPLE_RATE,
    model_dir: str | Path | None = None,
    registry: PiperVoiceRegistry | None = None,
    length_scale: float | None = None,
    sentence_silence: float | None = None,
) -> Any:
    """Construct `PiperTTSService` tuned for CPU-only Pi 4B operation.

    - Defaults to `en_US-ryan-medium` (~63 MB ONNX, 22,050 Hz).
    - Keeps `TextAggregationMode.SENTENCE` (sentence-by-sentence synthesis).
    - Supports `length_scale` (>1.0 slows pace for calmer tone) and `sentence_silence`.
    - Runs CPU-only (`use_cuda=False`).
    - Reuses any resident `.onnx` model from `registry` and serializes `run_tts`.
    """
    resolved_voice = voice.strip() or DEFAULT_PIPER_VOICE
    resolved_dir = Path(model_dir) if model_dir else None
    active_registry = registry or _DEFAULT_REGISTRY

    base_kwargs: dict[str, Any] = {
        "sample_rate": sample_rate,
        "use_cuda": False,
    }
    if resolved_dir is not None:
        base_kwargs["download_dir"] = resolved_dir

    sentence_mode = _import_sentence_aggregation_mode()
    if sentence_mode is not None:
        base_kwargs["text_aggregation_mode"] = sentence_mode

    settings_cls = getattr(service_cls, "Settings", None)
    settings_obj: Any | None = None
    if settings_cls is not None:
        settings_candidates: list[dict[str, Any]] = []
        full_fields: dict[str, Any] = {"voice": resolved_voice}
        if length_scale is not None:
            full_fields["length_scale"] = float(length_scale)
        if sentence_silence is not None:
            full_fields["sentence_silence"] = float(sentence_silence)
        settings_candidates.append(full_fields)
        if "sentence_silence" in full_fields:
            settings_candidates.append(
                {k: v for k, v in full_fields.items() if k != "sentence_silence"}
            )
        if "length_scale" in full_fields:
            settings_candidates.append({"voice": resolved_voice})

        for fields in settings_candidates:
            try:
                settings_obj = settings_cls(**fields)
                break
            except Exception as exc:
                logger.debug(
                    "Piper Settings construction failed (keys=%s, err=%s); retrying.",
                    sorted(fields.keys()),
                    exc,
                )

    tts: Any | None = None
    used_kwargs: dict[str, Any] | None = None
    attempt_kwargs: list[dict[str, Any]] = []
    if settings_obj is not None:
        attempt_kwargs.append({**base_kwargs, "settings": settings_obj})
        # Some Pipecat versions don't expose `text_aggregation_mode` or `sample_rate` on Piper.
        trimmed = dict(base_kwargs)
        trimmed.pop("sample_rate", None)
        attempt_kwargs.append({**trimmed, "settings": settings_obj})
        minimal = {
            k: v for k, v in trimmed.items() if k in {"use_cuda", "download_dir"}
        }
        attempt_kwargs.append({**minimal, "settings": settings_obj})
        attempt_kwargs.append({"settings": settings_obj})

    legacy_full = {**base_kwargs, "voice_id": resolved_voice}
    attempt_kwargs.append(legacy_full)
    legacy_trimmed = {k: v for k, v in legacy_full.items() if k != "sample_rate"}
    attempt_kwargs.append(legacy_trimmed)
    attempt_kwargs.append({"voice_id": resolved_voice})

    last_type_error: TypeError | None = None
    for kwargs in attempt_kwargs:
        try:
            tts = service_cls(**kwargs)
            used_kwargs = kwargs
            break
        except TypeError as exc:
            last_type_error = exc
            continue

    if tts is None:
        raise last_type_error or RuntimeError("Failed to construct PiperTTSService")

    if sentence_mode is not None and used_kwargs is not None and "text_aggregation_mode" not in used_kwargs:
        logger.warning(
            "PiperTTSService did not accept text_aggregation_mode=SENTENCE; "
            "verify your Pipecat version defaults to sentence aggregation for consistent prosody."
        )

    return attach_cached_voice_and_lock(
        tts,
        voice=resolved_voice,
        model_dir=resolved_dir,
        registry=active_registry,
        length_scale=length_scale,
        sentence_silence=sentence_silence,
    )

"""Environment-driven settings loader and feature flag contracts."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

_PLACEHOLDER_KEYS = {"", "MY_GEMINI_API_KEY", "YOUR_API_KEY_HERE"}
_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}
_VOICE_PIPELINE_MODES = {"unified", "segmented"}
_STT_PROVIDERS = {"deepgram", "assemblyai", "faster_whisper", "groq"}
_CASCADE_LLM_PROVIDERS = {"gemini", "anthropic", "openai_compat", "groq"}
_TTS_PROVIDERS = {"cartesia", "deepgram", "elevenlabs", "piper", "kokoro"}
_TURN_DETECTION_MODES = {"silence", "smart_turn"}
_REASONING_EFFORT_VALUES = {"", "none", "default", "low", "medium", "high"}
_KEYLESS_STT_PROVIDERS = {"faster_whisper"}
_KEYLESS_TTS_PROVIDERS = {"piper", "kokoro"}
_PIPER_SYNTHESIS_MODES = {"turn", "sentence"}
_DEFAULT_FILLER_PHRASES = ("Got it.", "One sec.", "Let me check.")


class ConfigError(ValueError):
    """Raised when required environment settings are missing or invalid."""


@dataclass(frozen=True)
class FeatureFlags:
    """Toggle optional subsystems without breaking the standalone core loop."""

    enable_memory: bool = False
    enable_triggers: bool = True
    enable_checkins: bool = False
    enable_web_search: bool = False
    enable_post_session_analysis: bool = False
    enable_display_adapter: bool = True
    enable_sensor_trigger: bool = False
    enable_wakeword: bool = False
    enable_assessments: bool = False
    enable_web_display: bool = False
    enable_scheduler: bool = False
    enable_web_dashboard: bool = False
    enable_sync: bool = False


@dataclass(frozen=True)
class Settings:
    """Central runtime configuration loaded from `.env`."""

    app_name: str = "care-assistant"
    gemini_api_key: str = ""
    gemini_live_model: str = ""
    gemini_live_voice: str = ""
    voice_pipeline_mode: str = "unified"
    groq_api_key: str = ""
    stt_provider: str = ""
    stt_api_key: str = ""
    stt_model: str = ""
    cascade_llm_provider: str = ""
    cascade_llm_model: str = ""
    cascade_llm_api_key: str = ""
    cascade_llm_reasoning_effort: str = "low"
    cascade_llm_base_url: str = ""
    tts_provider: str = ""
    tts_api_key: str = ""
    tts_voice: str = ""
    piper_model_dir: str = ""
    piper_length_scale: float = 1.15
    piper_sentence_silence: float = 0.25
    piper_synthesis_mode: str = "turn"
    enable_filler_audio: bool = False
    filler_phrases: tuple[str, ...] = _DEFAULT_FILLER_PHRASES
    turn_detection_mode: str = "silence"
    vad_stop_secs: float = 0.25
    silence_timeout_ms: int = 1800
    allow_barge_in: bool = False
    vad_start_sensitivity: str = "LOW"
    vad_end_sensitivity: str = "LOW"
    noise_gate_rms: int = 0
    echo_tail_ms: int = 300
    audio_input_sample_rate: int = 16000
    audio_output_sample_rate: int = 24000
    input_device_index: int | None = None
    output_device_index: int | None = None
    prompts_dir: Path = Path("prompts")
    assessments_dir: Path = Path("assessments")
    sqlite_db_path: Path = Path("data/assistant.db")
    features: FeatureFlags = field(default_factory=FeatureFlags)
    demo_mode: bool = False
    demo_idle_timeout_s: float = 45.0
    sensor_type: str = ""
    sensor_gpio_pin: int = 17
    sensor_echo_pin: int | None = 24
    sensor_distance_threshold_m: float = 1.2
    sensor_cooldown_s: float = 15.0
    sensor_end_after_absence_s: float = 0.0
    wakeword_provider: str = "openwakeword"
    wakeword_model: str = "hey_jarvis"
    wakeword_threshold: float = 0.5
    wakeword_cooldown_s: float = 4.0
    wakeword_release_delay_ms: int = 200
    post_session_provider: str = ""
    post_session_model: str = ""
    post_session_api_key: str = ""
    web_display_host: str = "127.0.0.1"
    web_display_port: int = 8765
    web_host: str = "127.0.0.1"
    web_port: int = 8765
    web_static_dir: Path = Path("dist")
    brave_api_key: str = ""
    sync_server_url: str = ""
    sync_device_id: str = ""
    sync_device_token: str = ""
    sync_interval_s: int = 60
    scheduler_quiet_start: str = "21:00"
    scheduler_quiet_end: str = "08:00"
    scheduler_cooldown_minutes: int = 90
    scheduler_max_proactive_per_day: int = 3
    log_level: str = "INFO"
    environment: str = "dev"

    def validate_for_live_voice(self) -> None:
        """Raise ConfigError with actionable guidance before opening a live session."""
        errors: list[str] = []
        if self.voice_pipeline_mode not in _VOICE_PIPELINE_MODES:
            errors.append(
                f"Invalid VOICE_PIPELINE_MODE: {self.voice_pipeline_mode!r} "
                "(expected 'unified' or 'segmented')."
            )
        if self.voice_pipeline_mode == "segmented":
            errors.extend(self._validate_segmented_voice())
        elif self.gemini_api_key.strip() in _PLACEHOLDER_KEYS:
            errors.append(
                "Missing API key: set GOOGLE_API_KEY (or GEMINI_API_KEY) in your local .env file."
            )
        if self.silence_timeout_ms < 200:
            errors.append("SILENCE_TIMEOUT_MS must be >= 200 ms.")
        if self.audio_input_sample_rate <= 0 or self.audio_output_sample_rate <= 0:
            errors.append("Audio sample rates must be positive integers.")
        if not self.prompts_dir.exists():
            errors.append(f"PROMPTS_DIR does not exist: {self.prompts_dir}")
        if errors:
            raise ConfigError(" ".join(errors))

    def _validate_segmented_voice(self) -> list[str]:
        errors: list[str] = []
        if self.stt_provider not in _STT_PROVIDERS:
            errors.append(
                "VOICE_PIPELINE_MODE=segmented requires STT_PROVIDER "
                "(deepgram | assemblyai | faster_whisper | groq)."
            )
        elif self.stt_provider == "groq":
            resolved_stt = self.stt_api_key.strip() or self.groq_api_key.strip()
            if resolved_stt in _PLACEHOLDER_KEYS:
                errors.append(
                    "Missing STT_API_KEY (or GROQ_API_KEY) for STT_PROVIDER=groq."
                )
        elif (
            self.stt_provider not in _KEYLESS_STT_PROVIDERS
            and self.stt_api_key.strip() in _PLACEHOLDER_KEYS
        ):
            errors.append(f"Missing STT_API_KEY for STT_PROVIDER={self.stt_provider}.")

        if self.cascade_llm_provider not in _CASCADE_LLM_PROVIDERS:
            errors.append(
                "VOICE_PIPELINE_MODE=segmented requires CASCADE_LLM_PROVIDER "
                "(gemini | anthropic | openai_compat | groq)."
            )
        elif self.cascade_llm_provider == "gemini":
            resolved = self.cascade_llm_api_key.strip() or self.gemini_api_key.strip()
            if resolved in _PLACEHOLDER_KEYS:
                errors.append(
                    "Missing CASCADE_LLM_API_KEY (or GOOGLE_API_KEY/GEMINI_API_KEY) "
                    "for CASCADE_LLM_PROVIDER=gemini."
                )
        elif self.cascade_llm_provider == "groq":
            resolved = self.cascade_llm_api_key.strip() or self.groq_api_key.strip()
            if resolved in _PLACEHOLDER_KEYS:
                errors.append(
                    "Missing CASCADE_LLM_API_KEY (or GROQ_API_KEY) "
                    "for CASCADE_LLM_PROVIDER=groq."
                )
        elif self.cascade_llm_provider == "anthropic":
            if self.cascade_llm_api_key.strip() in _PLACEHOLDER_KEYS:
                errors.append("Missing CASCADE_LLM_API_KEY for CASCADE_LLM_PROVIDER=anthropic.")
        elif self.cascade_llm_provider == "openai_compat":
            if (
                self.cascade_llm_api_key.strip() in _PLACEHOLDER_KEYS
                and not self.cascade_llm_base_url.strip()
            ):
                errors.append(
                    "Missing CASCADE_LLM_API_KEY for CASCADE_LLM_PROVIDER=openai_compat "
                    "(or set CASCADE_LLM_BASE_URL for a local OpenAI-compatible server)."
                )

        if self.cascade_llm_reasoning_effort not in _REASONING_EFFORT_VALUES:
            errors.append(
                f"Invalid CASCADE_LLM_REASONING_EFFORT: {self.cascade_llm_reasoning_effort!r} "
                "(expected low, medium, high, none, default, or blank)."
            )

        if self.tts_provider not in _TTS_PROVIDERS:
            errors.append(
                "VOICE_PIPELINE_MODE=segmented requires TTS_PROVIDER "
                "(cartesia | deepgram | elevenlabs | piper | kokoro)."
            )
        elif (
            self.tts_provider not in _KEYLESS_TTS_PROVIDERS
            and self.tts_api_key.strip() in _PLACEHOLDER_KEYS
        ):
            errors.append(f"Missing TTS_API_KEY for TTS_PROVIDER={self.tts_provider}.")

        if self.turn_detection_mode not in _TURN_DETECTION_MODES:
            errors.append(
                f"Invalid TURN_DETECTION_MODE: {self.turn_detection_mode!r} "
                "(expected 'silence' or 'smart_turn')."
            )
        if self.vad_stop_secs <= 0:
            errors.append("VAD_STOP_SECS must be > 0.")
        if self.piper_length_scale <= 0:
            errors.append("PIPER_LENGTH_SCALE must be > 0.")
        if self.piper_sentence_silence < 0:
            errors.append("PIPER_SENTENCE_SILENCE must be >= 0.")
        if self.piper_synthesis_mode not in _PIPER_SYNTHESIS_MODES:
            errors.append(
                f"Invalid PIPER_SYNTHESIS_MODE: {self.piper_synthesis_mode!r} "
                "(expected 'turn' or 'sentence')."
            )
        return errors

    def redacted_summary(self) -> dict[str, object]:
        """Return safe diagnostics without exposing any API keys or secrets."""
        return {
            "app_name": self.app_name,
            "environment": self.environment,
            "log_level": self.log_level,
            "api_key_configured": self.gemini_api_key.strip() not in _PLACEHOLDER_KEYS,
            "gemini_live_model": self.gemini_live_model or "(pipecat default)",
            "gemini_live_voice": self.gemini_live_voice or "(default)",
            "voice_pipeline_mode": self.voice_pipeline_mode,
            "groq_api_key_configured": self.groq_api_key.strip() not in _PLACEHOLDER_KEYS,
            "brave_api_key_configured": self.brave_api_key.strip() not in _PLACEHOLDER_KEYS,
            "stt_provider": self.stt_provider or "(unset)",
            "stt_model": self.stt_model or "(provider default)",
            "cascade_llm_provider": self.cascade_llm_provider or "(unset)",
            "cascade_llm_model": self.cascade_llm_model or "(provider default)",
            "cascade_llm_reasoning_effort": self.cascade_llm_reasoning_effort or "(default)",
            "tts_provider": self.tts_provider or "(unset)",
            "tts_voice": self.tts_voice or "(provider default)",
            "piper_model_dir": self.piper_model_dir or "(default cache)",
            "piper_length_scale": self.piper_length_scale,
            "piper_sentence_silence": self.piper_sentence_silence,
            "piper_synthesis_mode": self.piper_synthesis_mode,
            "enable_filler_audio": self.enable_filler_audio,
            "turn_detection_mode": self.turn_detection_mode,
            "vad_stop_secs": self.vad_stop_secs,
            "cascade_keys_configured": {
                "stt": (
                    self.stt_api_key.strip() not in _PLACEHOLDER_KEYS
                    or (
                        self.stt_provider == "groq"
                        and self.groq_api_key.strip() not in _PLACEHOLDER_KEYS
                    )
                ),
                "cascade_llm": (
                    self.cascade_llm_api_key.strip() not in _PLACEHOLDER_KEYS
                    or (
                        self.cascade_llm_provider == "gemini"
                        and self.gemini_api_key.strip() not in _PLACEHOLDER_KEYS
                    )
                    or (
                        self.cascade_llm_provider == "groq"
                        and self.groq_api_key.strip() not in _PLACEHOLDER_KEYS
                    )
                ),
                "tts": self.tts_provider in _KEYLESS_TTS_PROVIDERS
                or self.tts_api_key.strip() not in _PLACEHOLDER_KEYS,
            },
            "silence_timeout_ms": self.silence_timeout_ms,
            "allow_barge_in": self.allow_barge_in,
            "vad_start_sensitivity": self.vad_start_sensitivity,
            "vad_end_sensitivity": self.vad_end_sensitivity,
            "noise_gate_rms": self.noise_gate_rms,
            "echo_tail_ms": self.echo_tail_ms,
            "audio_input_sample_rate": self.audio_input_sample_rate,
            "audio_output_sample_rate": self.audio_output_sample_rate,
            "input_device_index": self.input_device_index,
            "output_device_index": self.output_device_index,
            "prompts_dir": str(self.prompts_dir),
            "assessments_dir": str(self.assessments_dir),
            "sqlite_db_path": str(self.sqlite_db_path),
            "demo_mode": self.demo_mode,
            "demo_idle_timeout_s": self.demo_idle_timeout_s,
            "sensor_type": self.sensor_type or "(disabled)",
            "wakeword_model": self.wakeword_model if self.features.enable_wakeword else "(disabled)",
            "web_bridge": f"http://{self.web_host}:{self.web_port}"
            if self.features.enable_web_dashboard
            else "(disabled)",
            "features": {
                "enable_memory": self.features.enable_memory,
                "enable_triggers": self.features.enable_triggers,
                "enable_checkins": self.features.enable_checkins,
                "enable_web_search": self.features.enable_web_search,
                "enable_post_session_analysis": self.features.enable_post_session_analysis,
                "enable_display_adapter": self.features.enable_display_adapter,
                "enable_sensor_trigger": self.features.enable_sensor_trigger,
                "enable_wakeword": self.features.enable_wakeword,
                "enable_assessments": self.features.enable_assessments,
                "enable_web_display": self.features.enable_web_display,
                "enable_scheduler": self.features.enable_scheduler,
                "enable_web_dashboard": self.features.enable_web_dashboard,
                "enable_sync": self.features.enable_sync,
            },
            "web_display_url": f"http://{self.web_display_host}:{self.web_display_port}"
            if self.features.enable_web_display
            else "(disabled)",
            "sync_configured": bool(self.sync_server_url and self.sync_device_id and self.sync_device_token),
            "sync_interval_s": self.sync_interval_s,
            "scheduler_quiet_hours": (
                f"{self.scheduler_quiet_start}-{self.scheduler_quiet_end}"
                if self.features.enable_scheduler
                else "(disabled)"
            ),
        }


def _load_dotenv_file(env_path: Path) -> None:
    """Load `.env` into `os.environ` without overriding already-set variables."""
    if not env_path.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        _fallback_parse_dotenv(env_path)
        return
    load_dotenv(dotenv_path=env_path, override=False)


def _fallback_parse_dotenv(env_path: Path) -> None:
    """Minimal stdlib `.env` parser so config works even before `uv sync`."""
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _parse_bool(raw: str | None, *, default: bool, key: str) -> bool:
    if raw is None or raw.strip() == "":
        return default
    normalized = raw.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ConfigError(f"Invalid boolean for {key}: {raw!r} (expected true/false).")


def _parse_int(raw: str | None, *, default: int, key: str) -> int:
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"Invalid integer for {key}: {raw!r}.") from exc


def _parse_optional_int(raw: str | None, *, key: str) -> int | None:
    if raw is None or raw.strip() == "":
        return None
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"Invalid integer for {key}: {raw!r} (leave blank for OS default).") from exc


def _parse_float(raw: str | None, *, default: float, key: str) -> float:
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"Invalid float for {key}: {raw!r}.") from exc


def load_settings(
    env_file: Path | str | None = Path(".env"),
    environ: Mapping[str, str] | None = None,
) -> Settings:
    """Load and validate runtime settings from `.env` and process environment."""
    if env_file is not None and environ is None:
        _load_dotenv_file(Path(env_file))

    source: Mapping[str, str] = os.environ if environ is None else environ

    app_name = source.get("APP_NAME", "").strip() or "care-assistant"
    google_key = source.get("GOOGLE_API_KEY", "").strip()
    gemini_key = source.get("GEMINI_API_KEY", "").strip()
    resolved_api_key = google_key if google_key not in _PLACEHOLDER_KEYS else gemini_key

    silence_timeout_ms = _parse_int(
        source.get("SILENCE_TIMEOUT_MS"),
        default=1800,
        key="SILENCE_TIMEOUT_MS",
    )
    if silence_timeout_ms < 200:
        raise ConfigError("SILENCE_TIMEOUT_MS must be >= 200 ms.")

    audio_in = _parse_int(
        source.get("AUDIO_INPUT_SAMPLE_RATE"),
        default=16000,
        key="AUDIO_INPUT_SAMPLE_RATE",
    )
    audio_out = _parse_int(
        source.get("AUDIO_OUTPUT_SAMPLE_RATE"),
        default=24000,
        key="AUDIO_OUTPUT_SAMPLE_RATE",
    )
    if audio_in <= 0 or audio_out <= 0:
        raise ConfigError("AUDIO_INPUT_SAMPLE_RATE and AUDIO_OUTPUT_SAMPLE_RATE must be > 0.")

    features = FeatureFlags(
        enable_memory=_parse_bool(source.get("ENABLE_MEMORY"), default=False, key="ENABLE_MEMORY"),
        enable_triggers=_parse_bool(
            source.get("ENABLE_TRIGGERS"), default=True, key="ENABLE_TRIGGERS"
        ),
        enable_checkins=_parse_bool(
            source.get("ENABLE_CHECKINS"), default=False, key="ENABLE_CHECKINS"
        ),
        enable_web_search=_parse_bool(
            source.get("ENABLE_WEB_SEARCH"), default=False, key="ENABLE_WEB_SEARCH"
        ),
        enable_post_session_analysis=_parse_bool(
            source.get("ENABLE_POST_SESSION_ANALYSIS"),
            default=False,
            key="ENABLE_POST_SESSION_ANALYSIS",
        ),
        enable_display_adapter=_parse_bool(
            source.get("ENABLE_DISPLAY_ADAPTER"), default=True, key="ENABLE_DISPLAY_ADAPTER"
        ),
        enable_sensor_trigger=_parse_bool(
            source.get("ENABLE_SENSOR_TRIGGER"), default=False, key="ENABLE_SENSOR_TRIGGER"
        ),
        enable_wakeword=_parse_bool(
            source.get("ENABLE_WAKEWORD"), default=False, key="ENABLE_WAKEWORD"
        ),
        enable_assessments=_parse_bool(
            source.get("ENABLE_ASSESSMENTS"), default=False, key="ENABLE_ASSESSMENTS"
        ),
        enable_web_display=_parse_bool(
            source.get("ENABLE_WEB_DISPLAY"), default=False, key="ENABLE_WEB_DISPLAY"
        ),
        enable_scheduler=_parse_bool(
            source.get("ENABLE_SCHEDULER"), default=False, key="ENABLE_SCHEDULER"
        ),
        enable_web_dashboard=_parse_bool(
            source.get("ENABLE_WEB_DASHBOARD"), default=False, key="ENABLE_WEB_DASHBOARD"
        ),
        enable_sync=_parse_bool(
            source.get("ENABLE_SYNC"), default=False, key="ENABLE_SYNC"
        ),
    )

    vad_start = (source.get("VAD_START_SENSITIVITY", "").strip() or "LOW").upper()
    vad_end = (source.get("VAD_END_SENSITIVITY", "").strip() or "LOW").upper()
    if vad_start not in {"LOW", "HIGH"}:
        raise ConfigError(f"Invalid VAD_START_SENSITIVITY: {vad_start!r} (expected LOW or HIGH).")
    if vad_end not in {"LOW", "HIGH"}:
        raise ConfigError(f"Invalid VAD_END_SENSITIVITY: {vad_end!r} (expected LOW or HIGH).")

    noise_gate_rms = _parse_int(
        source.get("NOISE_GATE_RMS"),
        default=0,
        key="NOISE_GATE_RMS",
    )
    if noise_gate_rms < 0:
        raise ConfigError("NOISE_GATE_RMS must be >= 0.")

    echo_tail_ms = _parse_int(
        source.get("ECHO_TAIL_MS"),
        default=300,
        key="ECHO_TAIL_MS",
    )
    if echo_tail_ms < 0:
        raise ConfigError("ECHO_TAIL_MS must be >= 0.")

    sensor_type = source.get("SENSOR_TYPE", "").strip().lower()
    if sensor_type and sensor_type not in {"pir", "ultrasonic"}:
        raise ConfigError(
            f"Invalid SENSOR_TYPE: {sensor_type!r} (expected 'pir', 'ultrasonic', or blank)."
        )
    if features.enable_sensor_trigger and not sensor_type:
        raise ConfigError("ENABLE_SENSOR_TRIGGER=true requires SENSOR_TYPE=pir or ultrasonic.")

    sensor_distance_threshold_m = _parse_float(
        source.get("SENSOR_DISTANCE_THRESHOLD_M"),
        default=1.2,
        key="SENSOR_DISTANCE_THRESHOLD_M",
    )
    if sensor_distance_threshold_m <= 0:
        raise ConfigError("SENSOR_DISTANCE_THRESHOLD_M must be > 0.")

    sensor_cooldown_s = _parse_float(
        source.get("SENSOR_COOLDOWN_S"), default=15.0, key="SENSOR_COOLDOWN_S"
    )
    if sensor_cooldown_s < 0:
        raise ConfigError("SENSOR_COOLDOWN_S must be >= 0.")

    sensor_end_after_absence_s = _parse_float(
        source.get("SENSOR_END_AFTER_ABSENCE_S"),
        default=0.0,
        key="SENSOR_END_AFTER_ABSENCE_S",
    )
    if sensor_end_after_absence_s < 0:
        raise ConfigError("SENSOR_END_AFTER_ABSENCE_S must be >= 0.")

    wakeword_threshold = _parse_float(
        source.get("WAKEWORD_THRESHOLD"), default=0.5, key="WAKEWORD_THRESHOLD"
    )
    if not (0.0 < wakeword_threshold <= 1.0):
        raise ConfigError("WAKEWORD_THRESHOLD must be in (0.0, 1.0].")

    wakeword_cooldown_s = _parse_float(
        source.get("WAKEWORD_COOLDOWN_S"), default=4.0, key="WAKEWORD_COOLDOWN_S"
    )
    if wakeword_cooldown_s < 0:
        raise ConfigError("WAKEWORD_COOLDOWN_S must be >= 0.")

    wakeword_release_delay_ms = _parse_int(
        source.get("WAKEWORD_RELEASE_DELAY_MS"),
        default=200,
        key="WAKEWORD_RELEASE_DELAY_MS",
    )
    if wakeword_release_delay_ms < 0:
        raise ConfigError("WAKEWORD_RELEASE_DELAY_MS must be >= 0.")

    demo_idle_timeout_s = _parse_float(
        source.get("DEMO_IDLE_TIMEOUT_S"), default=45.0, key="DEMO_IDLE_TIMEOUT_S"
    )
    if demo_idle_timeout_s < 0:
        raise ConfigError("DEMO_IDLE_TIMEOUT_S must be >= 0.")

    voice_pipeline_mode = (
        source.get("VOICE_PIPELINE_MODE", "").strip().lower() or "unified"
    )
    if voice_pipeline_mode not in _VOICE_PIPELINE_MODES:
        raise ConfigError(
            f"Invalid VOICE_PIPELINE_MODE: {voice_pipeline_mode!r} "
            "(expected 'unified' or 'segmented')."
        )

    stt_provider = source.get("STT_PROVIDER", "").strip().lower()
    if stt_provider and stt_provider not in _STT_PROVIDERS:
        raise ConfigError(
            f"Invalid STT_PROVIDER: {stt_provider!r} "
            "(expected 'deepgram', 'assemblyai', 'faster_whisper', 'groq', or blank)."
        )

    cascade_llm_provider = source.get("CASCADE_LLM_PROVIDER", "").strip().lower()
    if cascade_llm_provider and cascade_llm_provider not in _CASCADE_LLM_PROVIDERS:
        raise ConfigError(
            f"Invalid CASCADE_LLM_PROVIDER: {cascade_llm_provider!r} "
            "(expected 'gemini', 'anthropic', 'openai_compat', 'groq', or blank)."
        )

    raw_reasoning_effort = source.get("CASCADE_LLM_REASONING_EFFORT")
    if raw_reasoning_effort is None:
        cascade_llm_reasoning_effort = "low"
    else:
        cascade_llm_reasoning_effort = raw_reasoning_effort.strip().lower()
    if cascade_llm_reasoning_effort not in _REASONING_EFFORT_VALUES:
        raise ConfigError(
            f"Invalid CASCADE_LLM_REASONING_EFFORT: {cascade_llm_reasoning_effort!r} "
            "(expected 'low', 'medium', 'high', 'none', 'default', or blank)."
        )

    tts_provider = source.get("TTS_PROVIDER", "").strip().lower()
    if tts_provider and tts_provider not in _TTS_PROVIDERS:
        raise ConfigError(
            f"Invalid TTS_PROVIDER: {tts_provider!r} "
            "(expected 'cartesia', 'deepgram', 'elevenlabs', 'piper', 'kokoro', or blank)."
        )

    turn_detection_mode = (
        source.get("TURN_DETECTION_MODE", "").strip().lower() or "silence"
    )
    if turn_detection_mode not in _TURN_DETECTION_MODES:
        raise ConfigError(
            f"Invalid TURN_DETECTION_MODE: {turn_detection_mode!r} "
            "(expected 'silence' or 'smart_turn')."
        )

    vad_stop_secs = _parse_float(
        source.get("VAD_STOP_SECS"),
        default=0.25,
        key="VAD_STOP_SECS",
    )
    if vad_stop_secs <= 0:
        raise ConfigError("VAD_STOP_SECS must be > 0.")

    piper_length_scale = _parse_float(
        source.get("PIPER_LENGTH_SCALE"),
        default=1.15,
        key="PIPER_LENGTH_SCALE",
    )
    if piper_length_scale <= 0:
        raise ConfigError("PIPER_LENGTH_SCALE must be > 0.")

    piper_sentence_silence = _parse_float(
        source.get("PIPER_SENTENCE_SILENCE"),
        default=0.25,
        key="PIPER_SENTENCE_SILENCE",
    )
    if piper_sentence_silence < 0:
        raise ConfigError("PIPER_SENTENCE_SILENCE must be >= 0.")

    piper_synthesis_mode = (
        source.get("PIPER_SYNTHESIS_MODE", "").strip().lower() or "turn"
    )
    if piper_synthesis_mode not in _PIPER_SYNTHESIS_MODES:
        raise ConfigError(
            f"Invalid PIPER_SYNTHESIS_MODE: {piper_synthesis_mode!r} "
            "(expected 'turn' or 'sentence')."
        )

    raw_filler_phrases = source.get("FILLER_PHRASES", "").strip()
    if raw_filler_phrases:
        parsed_fillers = tuple(
            phrase.strip() for phrase in raw_filler_phrases.split("|") if phrase.strip()
        )
        filler_phrases = parsed_fillers or _DEFAULT_FILLER_PHRASES
    else:
        filler_phrases = _DEFAULT_FILLER_PHRASES

    if voice_pipeline_mode == "segmented":
        missing_providers = [
            name
            for name, value in (
                ("STT_PROVIDER", stt_provider),
                ("CASCADE_LLM_PROVIDER", cascade_llm_provider),
                ("TTS_PROVIDER", tts_provider),
            )
            if not value
        ]
        if missing_providers:
            raise ConfigError(
                "VOICE_PIPELINE_MODE=segmented requires "
                + ", ".join(missing_providers)
                + "."
            )

    web_port = _parse_int(source.get("WEB_PORT"), default=8765, key="WEB_PORT")
    if not (0 <= web_port <= 65535):
        raise ConfigError(f"Invalid WEB_PORT: {web_port} (expected 0-65535).")

    sync_interval_s = _parse_int(
        source.get("SYNC_INTERVAL_S"), default=60, key="SYNC_INTERVAL_S"
    )
    if sync_interval_s < 5:
        raise ConfigError("SYNC_INTERVAL_S must be >= 5.")

    sync_server_url = source.get("SYNC_SERVER_URL", "").strip().rstrip("/")
    sync_device_id = source.get("SYNC_DEVICE_ID", "").strip()
    sync_device_token = source.get("SYNC_DEVICE_TOKEN", "").strip()
    if features.enable_sync and (not sync_server_url or not sync_device_id or not sync_device_token):
        raise ConfigError(
            "ENABLE_SYNC=true requires SYNC_SERVER_URL, SYNC_DEVICE_ID, and SYNC_DEVICE_TOKEN."
        )

    return Settings(
        app_name=app_name,
        gemini_api_key=resolved_api_key,
        gemini_live_model=source.get("GEMINI_LIVE_MODEL", "").strip(),
        gemini_live_voice=source.get("GEMINI_LIVE_VOICE", "").strip(),
        voice_pipeline_mode=voice_pipeline_mode,
        groq_api_key=source.get("GROQ_API_KEY", "").strip(),
        stt_provider=stt_provider,
        stt_api_key=source.get("STT_API_KEY", "").strip(),
        stt_model=source.get("STT_MODEL", "").strip(),
        cascade_llm_provider=cascade_llm_provider,
        cascade_llm_model=source.get("CASCADE_LLM_MODEL", "").strip(),
        cascade_llm_api_key=source.get("CASCADE_LLM_API_KEY", "").strip(),
        cascade_llm_reasoning_effort=cascade_llm_reasoning_effort,
        cascade_llm_base_url=source.get("CASCADE_LLM_BASE_URL", "").strip(),
        tts_provider=tts_provider,
        tts_api_key=source.get("TTS_API_KEY", "").strip(),
        tts_voice=source.get("TTS_VOICE", "").strip(),
        piper_model_dir=source.get("PIPER_MODEL_DIR", "").strip(),
        piper_length_scale=piper_length_scale,
        piper_sentence_silence=piper_sentence_silence,
        piper_synthesis_mode=piper_synthesis_mode,
        enable_filler_audio=_parse_bool(
            source.get("ENABLE_FILLER_AUDIO"),
            default=False,
            key="ENABLE_FILLER_AUDIO",
        ),
        filler_phrases=filler_phrases,
        turn_detection_mode=turn_detection_mode,
        vad_stop_secs=vad_stop_secs,
        silence_timeout_ms=silence_timeout_ms,
        allow_barge_in=_parse_bool(
            source.get("ALLOW_BARGE_IN"), default=False, key="ALLOW_BARGE_IN"
        ),
        vad_start_sensitivity=vad_start,
        vad_end_sensitivity=vad_end,
        noise_gate_rms=noise_gate_rms,
        echo_tail_ms=echo_tail_ms,
        audio_input_sample_rate=audio_in,
        audio_output_sample_rate=audio_out,
        input_device_index=_parse_optional_int(
            source.get("INPUT_DEVICE_INDEX"), key="INPUT_DEVICE_INDEX"
        ),
        output_device_index=_parse_optional_int(
            source.get("OUTPUT_DEVICE_INDEX"), key="OUTPUT_DEVICE_INDEX"
        ),
        prompts_dir=Path(source.get("PROMPTS_DIR", "").strip() or "prompts"),
        assessments_dir=Path(source.get("ASSESSMENTS_DIR", "").strip() or "assessments"),
        sqlite_db_path=Path(source.get("SQLITE_DB_PATH", "").strip() or "data/assistant.db"),
        features=features,
        demo_mode=_parse_bool(source.get("DEMO_MODE"), default=False, key="DEMO_MODE"),
        demo_idle_timeout_s=demo_idle_timeout_s,
        sensor_type=sensor_type,
        sensor_gpio_pin=_parse_int(
            source.get("SENSOR_GPIO_PIN"), default=17, key="SENSOR_GPIO_PIN"
        ),
        sensor_echo_pin=_parse_optional_int(
            source.get("SENSOR_ECHO_PIN"), key="SENSOR_ECHO_PIN"
        )
        if source.get("SENSOR_ECHO_PIN") not in {None, ""}
        else 24,
        sensor_distance_threshold_m=sensor_distance_threshold_m,
        sensor_cooldown_s=sensor_cooldown_s,
        sensor_end_after_absence_s=sensor_end_after_absence_s,
        wakeword_provider=source.get("WAKEWORD_PROVIDER", "").strip().lower() or "openwakeword",
        wakeword_model=source.get("WAKEWORD_MODEL", "").strip() or "hey_jarvis",
        wakeword_threshold=wakeword_threshold,
        wakeword_cooldown_s=wakeword_cooldown_s,
        wakeword_release_delay_ms=wakeword_release_delay_ms,
        post_session_provider=source.get("POST_SESSION_PROVIDER", "").strip(),
        post_session_model=source.get("POST_SESSION_MODEL", "").strip(),
        post_session_api_key=source.get("POST_SESSION_API_KEY", "").strip(),
        web_display_host=source.get("WEB_DISPLAY_HOST", "").strip() or "127.0.0.1",
        web_display_port=_parse_int(
            source.get("WEB_DISPLAY_PORT"), default=8765, key="WEB_DISPLAY_PORT"
        ),
        web_host=source.get("WEB_HOST", "").strip() or "127.0.0.1",
        web_port=web_port,
        web_static_dir=Path(source.get("WEB_STATIC_DIR", "").strip() or "dist"),
        brave_api_key=source.get("BRAVE_API_KEY", "").strip(),
        sync_server_url=sync_server_url,
        sync_device_id=sync_device_id,
        sync_device_token=sync_device_token,
        sync_interval_s=sync_interval_s,
        scheduler_quiet_start=source.get("SCHEDULER_QUIET_START", "").strip() or "21:00",
        scheduler_quiet_end=source.get("SCHEDULER_QUIET_END", "").strip() or "08:00",
        scheduler_cooldown_minutes=_parse_int(
            source.get("SCHEDULER_COOLDOWN_MINUTES"),
            default=90,
            key="SCHEDULER_COOLDOWN_MINUTES",
        ),
        scheduler_max_proactive_per_day=_parse_int(
            source.get("SCHEDULER_MAX_PROACTIVE_PER_DAY"),
            default=3,
            key="SCHEDULER_MAX_PROACTIVE_PER_DAY",
        ),
        log_level=(source.get("LOG_LEVEL", "").strip() or "INFO").upper(),
        environment=source.get("ENVIRONMENT", "").strip() or "dev",
    )

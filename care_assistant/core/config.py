"""Environment-driven settings loader and feature flag contracts."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

_PLACEHOLDER_KEYS = {"", "MY_GEMINI_API_KEY", "YOUR_API_KEY_HERE"}
_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}
_CARE_TIERS = {"coach", "helper", "caretaker"}
_VOICE_PIPELINE_MODES = {"unified", "segmented"}
_STT_PROVIDERS = {"deepgram", "assemblyai", "faster_whisper", "groq"}
_CASCADE_LLM_PROVIDERS = {"gemini", "anthropic", "openai_compat", "groq"}
_TTS_PROVIDERS = {"cartesia", "deepgram", "elevenlabs", "piper", "kokoro", "polly"}
_TURN_DETECTION_MODES = {"silence", "smart_turn"}
_REASONING_EFFORT_VALUES = {"", "none", "default", "low", "medium", "high"}
_KEYLESS_STT_PROVIDERS = {"faster_whisper"}
_KEYLESS_TTS_PROVIDERS = {"piper", "kokoro"}
_PIPER_SYNTHESIS_MODES = {"turn", "sentence"}
_ASSESSMENT_WORD_PACING_MODES = {"timed", "list", "list_pauses"}
_DEFAULT_FILLER_PHRASES = ("Got it.", "One sec.", "Let me check.")
_ENV_REF_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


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
    care_tier: str = "caretaker"
    # Central provider secrets
    gemini_api_key: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    groq_api_key: str = ""
    deepgram_api_key: str = ""
    assemblyai_api_key: str = ""
    cartesia_api_key: str = ""
    elevenlabs_api_key: str = ""
    brave_api_key: str = ""
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_region: str = "us-east-1"

    gemini_live_model: str = ""
    gemini_live_voice: str = ""
    voice_pipeline_mode: str = "unified"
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
    # How CVLT-style word lists are spoken: "list" (one synthesis, comma pauses),
    # "list_pauses" (one synthesis with provider pause tags), or "timed" (per word).
    assessment_word_pacing: str = "list"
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

    def resolve_stt_api_key(self) -> str:
        explicit = self.stt_api_key.strip()
        if explicit not in _PLACEHOLDER_KEYS:
            return explicit
        return {
            "groq": self.groq_api_key.strip(),
            "deepgram": self.deepgram_api_key.strip(),
            "assemblyai": self.assemblyai_api_key.strip(),
        }.get(self.stt_provider, "")

    def resolve_cascade_llm_api_key(self) -> str:
        explicit = self.cascade_llm_api_key.strip()
        if explicit not in _PLACEHOLDER_KEYS:
            return explicit
        return {
            "gemini": self.gemini_api_key.strip(),
            "groq": self.groq_api_key.strip(),
            "anthropic": self.anthropic_api_key.strip(),
            "openai_compat": self.openai_api_key.strip(),
        }.get(self.cascade_llm_provider, "")

    def resolve_tts_api_key(self) -> str:
        explicit = self.tts_api_key.strip()
        if explicit not in _PLACEHOLDER_KEYS:
            return explicit
        return {
            "cartesia": self.cartesia_api_key.strip(),
            "deepgram": self.deepgram_api_key.strip(),
            "elevenlabs": self.elevenlabs_api_key.strip(),
            "polly": self.aws_access_key_id.strip(),
        }.get(self.tts_provider, "")

    def resolve_post_session_api_key(self) -> str:
        explicit = self.post_session_api_key.strip()
        if explicit not in _PLACEHOLDER_KEYS:
            return explicit
        provider = self.post_session_provider.strip().lower()
        return {
            "gemini": self.gemini_api_key.strip(),
            "anthropic": self.anthropic_api_key.strip(),
            "openai": self.openai_api_key.strip(),
            "groq": self.groq_api_key.strip(),
        }.get(provider, "")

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
        elif self.stt_provider not in _KEYLESS_STT_PROVIDERS:
            if self.resolve_stt_api_key() in _PLACEHOLDER_KEYS:
                if self.stt_provider == "groq":
                    errors.append("Missing STT_API_KEY (or GROQ_API_KEY) for STT_PROVIDER=groq.")
                else:
                    errors.append(f"Missing STT_API_KEY for STT_PROVIDER={self.stt_provider}.")

        if self.cascade_llm_provider not in _CASCADE_LLM_PROVIDERS:
            errors.append(
                "VOICE_PIPELINE_MODE=segmented requires CASCADE_LLM_PROVIDER "
                "(gemini | anthropic | openai_compat | groq)."
            )
        elif self.cascade_llm_provider == "gemini":
            if self.resolve_cascade_llm_api_key() in _PLACEHOLDER_KEYS:
                errors.append(
                    "Missing CASCADE_LLM_API_KEY (or GOOGLE_API_KEY/GEMINI_API_KEY) "
                    "for CASCADE_LLM_PROVIDER=gemini."
                )
        elif self.cascade_llm_provider == "groq":
            if self.resolve_cascade_llm_api_key() in _PLACEHOLDER_KEYS:
                errors.append(
                    "Missing CASCADE_LLM_API_KEY (or GROQ_API_KEY) "
                    "for CASCADE_LLM_PROVIDER=groq."
                )
        elif self.cascade_llm_provider == "anthropic":
            if self.resolve_cascade_llm_api_key() in _PLACEHOLDER_KEYS:
                errors.append(
                    "Missing CASCADE_LLM_API_KEY (or ANTHROPIC_API_KEY) for CASCADE_LLM_PROVIDER=anthropic."
                )
        elif self.cascade_llm_provider == "openai_compat":
            if (
                self.resolve_cascade_llm_api_key() in _PLACEHOLDER_KEYS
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
                "(cartesia | deepgram | elevenlabs | piper | kokoro | polly)."
            )
        elif self.tts_provider == "polly":
            has_aws = (
                self.aws_access_key_id.strip() not in _PLACEHOLDER_KEYS
                and self.aws_secret_access_key.strip() not in _PLACEHOLDER_KEYS
            )
            if not has_aws and self.tts_api_key.strip() in _PLACEHOLDER_KEYS:
                errors.append(
                    "Missing AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY (or TTS_API_KEY) for TTS_PROVIDER=polly."
                )
        elif (
            self.tts_provider not in _KEYLESS_TTS_PROVIDERS
            and self.resolve_tts_api_key() in _PLACEHOLDER_KEYS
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
        if self.assessment_word_pacing not in _ASSESSMENT_WORD_PACING_MODES:
            errors.append(
                f"Invalid ASSESSMENT_WORD_PACING: {self.assessment_word_pacing!r} "
                "(expected 'list', 'list_pauses' or 'timed')."
            )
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
            "care_tier": self.care_tier,
            "environment": self.environment,
            "log_level": self.log_level,
            "api_key_configured": self.gemini_api_key.strip() not in _PLACEHOLDER_KEYS,
            "gemini_live_model": self.gemini_live_model or "(pipecat default)",
            "gemini_live_voice": self.gemini_live_voice or "(default)",
            "voice_pipeline_mode": self.voice_pipeline_mode,
            "provider_keys_configured": {
                "gemini": self.gemini_api_key.strip() not in _PLACEHOLDER_KEYS,
                "anthropic": self.anthropic_api_key.strip() not in _PLACEHOLDER_KEYS,
                "openai": self.openai_api_key.strip() not in _PLACEHOLDER_KEYS,
                "groq": self.groq_api_key.strip() not in _PLACEHOLDER_KEYS,
                "deepgram": self.deepgram_api_key.strip() not in _PLACEHOLDER_KEYS,
                "assemblyai": self.assemblyai_api_key.strip() not in _PLACEHOLDER_KEYS,
                "cartesia": self.cartesia_api_key.strip() not in _PLACEHOLDER_KEYS,
                "elevenlabs": self.elevenlabs_api_key.strip() not in _PLACEHOLDER_KEYS,
                "brave": self.brave_api_key.strip() not in _PLACEHOLDER_KEYS,
                "aws": (
                    self.aws_access_key_id.strip() not in _PLACEHOLDER_KEYS
                    and self.aws_secret_access_key.strip() not in _PLACEHOLDER_KEYS
                ),
            },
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
            "assessment_word_pacing": self.assessment_word_pacing,
            "enable_filler_audio": self.enable_filler_audio,
            "turn_detection_mode": self.turn_detection_mode,
            "vad_stop_secs": self.vad_stop_secs,
            "cascade_keys_configured": {
                "stt": self.stt_provider in _KEYLESS_STT_PROVIDERS
                or self.resolve_stt_api_key() not in _PLACEHOLDER_KEYS,
                "cascade_llm": self.resolve_cascade_llm_api_key() not in _PLACEHOLDER_KEYS,
                "tts": self.tts_provider in _KEYLESS_TTS_PROVIDERS
                or self.resolve_tts_api_key() not in _PLACEHOLDER_KEYS,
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


def _expand_env_vars(raw: str, source: Mapping[str, str], *, _depth: int = 0) -> str:
    """Expand `${VAR_NAME}` references cleanly using `source` without cyclic loops."""
    if "${" not in raw or _depth >= 4:
        return raw

    def _replace(match: re.Match[str]) -> str:
        ref_key = match.group(1)
        ref_val = source.get(ref_key, "")
        if ref_val and "${" in ref_val and ref_key != raw:
            return _expand_env_vars(ref_val, source, _depth=_depth + 1)
        return ref_val

    return _ENV_REF_PATTERN.sub(_replace, raw)


def _get_str(source: Mapping[str, str], key: str, default: str = "") -> str:
    raw = source.get(key)
    if raw is None:
        return default
    expanded = _expand_env_vars(raw, source).strip()
    return expanded if expanded else default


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

    app_name = _get_str(source, "APP_NAME", "care-assistant")
    care_tier = _get_str(source, "CARE_TIER", "caretaker").lower()
    if care_tier not in _CARE_TIERS:
        raise ConfigError(
            f"Invalid CARE_TIER: {care_tier!r} (expected 'coach', 'helper', or 'caretaker')."
        )

    google_key = _get_str(source, "GOOGLE_API_KEY", "")
    gemini_key = _get_str(source, "GEMINI_API_KEY", "")
    resolved_gemini_key = google_key if google_key not in _PLACEHOLDER_KEYS else gemini_key

    anthropic_key = _get_str(source, "ANTHROPIC_API_KEY", "")
    openai_key = _get_str(source, "OPENAI_API_KEY", "")
    groq_key = _get_str(source, "GROQ_API_KEY", "")
    deepgram_key = _get_str(source, "DEEPGRAM_API_KEY", "")
    assemblyai_key = _get_str(source, "ASSEMBLYAI_API_KEY", "")
    cartesia_key = _get_str(source, "CARTESIA_API_KEY", "")
    elevenlabs_key = _get_str(source, "ELEVENLABS_API_KEY", "")
    brave_key = _get_str(source, "BRAVE_API_KEY", "")
    aws_access_key_id = _get_str(source, "AWS_ACCESS_KEY_ID", "")
    aws_secret_access_key = _get_str(source, "AWS_SECRET_ACCESS_KEY", "")
    aws_region = _get_str(source, "AWS_REGION", "us-east-1")

    silence_timeout_ms = _parse_int(
        _get_str(source, "SILENCE_TIMEOUT_MS", ""),
        default=1800,
        key="SILENCE_TIMEOUT_MS",
    )
    if silence_timeout_ms < 200:
        raise ConfigError("SILENCE_TIMEOUT_MS must be >= 200 ms.")

    audio_in = _parse_int(
        _get_str(source, "AUDIO_INPUT_SAMPLE_RATE", ""),
        default=16000,
        key="AUDIO_INPUT_SAMPLE_RATE",
    )
    audio_out = _parse_int(
        _get_str(source, "AUDIO_OUTPUT_SAMPLE_RATE", ""),
        default=24000,
        key="AUDIO_OUTPUT_SAMPLE_RATE",
    )
    if audio_in <= 0 or audio_out <= 0:
        raise ConfigError("AUDIO_INPUT_SAMPLE_RATE and AUDIO_OUTPUT_SAMPLE_RATE must be > 0.")

    features = FeatureFlags(
        enable_memory=_parse_bool(_get_str(source, "ENABLE_MEMORY", ""), default=False, key="ENABLE_MEMORY"),
        enable_triggers=_parse_bool(
            _get_str(source, "ENABLE_TRIGGERS", ""), default=True, key="ENABLE_TRIGGERS"
        ),
        enable_checkins=_parse_bool(
            _get_str(source, "ENABLE_CHECKINS", ""), default=False, key="ENABLE_CHECKINS"
        ),
        enable_web_search=_parse_bool(
            _get_str(source, "ENABLE_WEB_SEARCH", ""), default=False, key="ENABLE_WEB_SEARCH"
        ),
        enable_post_session_analysis=_parse_bool(
            _get_str(source, "ENABLE_POST_SESSION_ANALYSIS", ""),
            default=False,
            key="ENABLE_POST_SESSION_ANALYSIS",
        ),
        enable_display_adapter=_parse_bool(
            _get_str(source, "ENABLE_DISPLAY_ADAPTER", ""), default=True, key="ENABLE_DISPLAY_ADAPTER"
        ),
        enable_sensor_trigger=_parse_bool(
            _get_str(source, "ENABLE_SENSOR_TRIGGER", ""), default=False, key="ENABLE_SENSOR_TRIGGER"
        ),
        enable_wakeword=_parse_bool(
            _get_str(source, "ENABLE_WAKEWORD", ""), default=False, key="ENABLE_WAKEWORD"
        ),
        enable_assessments=_parse_bool(
            _get_str(source, "ENABLE_ASSESSMENTS", ""), default=False, key="ENABLE_ASSESSMENTS"
        ),
        enable_web_display=_parse_bool(
            _get_str(source, "ENABLE_WEB_DISPLAY", ""), default=False, key="ENABLE_WEB_DISPLAY"
        ),
        enable_scheduler=_parse_bool(
            _get_str(source, "ENABLE_SCHEDULER", ""), default=False, key="ENABLE_SCHEDULER"
        ),
        enable_web_dashboard=_parse_bool(
            _get_str(source, "ENABLE_WEB_DASHBOARD", ""), default=False, key="ENABLE_WEB_DASHBOARD"
        ),
        enable_sync=_parse_bool(
            _get_str(source, "ENABLE_SYNC", ""), default=False, key="ENABLE_SYNC"
        ),
    )

    vad_start = _get_str(source, "VAD_START_SENSITIVITY", "LOW").upper()
    vad_end = _get_str(source, "VAD_END_SENSITIVITY", "LOW").upper()
    if vad_start not in {"LOW", "HIGH"}:
        raise ConfigError(f"Invalid VAD_START_SENSITIVITY: {vad_start!r} (expected LOW or HIGH).")
    if vad_end not in {"LOW", "HIGH"}:
        raise ConfigError(f"Invalid VAD_END_SENSITIVITY: {vad_end!r} (expected LOW or HIGH).")

    noise_gate_rms = _parse_int(
        _get_str(source, "NOISE_GATE_RMS", ""),
        default=0,
        key="NOISE_GATE_RMS",
    )
    if noise_gate_rms < 0:
        raise ConfigError("NOISE_GATE_RMS must be >= 0.")

    echo_tail_ms = _parse_int(
        _get_str(source, "ECHO_TAIL_MS", ""),
        default=300,
        key="ECHO_TAIL_MS",
    )
    if echo_tail_ms < 0:
        raise ConfigError("ECHO_TAIL_MS must be >= 0.")

    sensor_type = _get_str(source, "SENSOR_TYPE", "").lower()
    if sensor_type and sensor_type not in {"pir", "ultrasonic"}:
        raise ConfigError(
            f"Invalid SENSOR_TYPE: {sensor_type!r} (expected 'pir', 'ultrasonic', or blank)."
        )
    if features.enable_sensor_trigger and not sensor_type:
        raise ConfigError("ENABLE_SENSOR_TRIGGER=true requires SENSOR_TYPE=pir or ultrasonic.")

    sensor_distance_threshold_m = _parse_float(
        _get_str(source, "SENSOR_DISTANCE_THRESHOLD_M", ""),
        default=1.2,
        key="SENSOR_DISTANCE_THRESHOLD_M",
    )
    if sensor_distance_threshold_m <= 0:
        raise ConfigError("SENSOR_DISTANCE_THRESHOLD_M must be > 0.")

    sensor_cooldown_s = _parse_float(
        _get_str(source, "SENSOR_COOLDOWN_S", ""), default=15.0, key="SENSOR_COOLDOWN_S"
    )
    if sensor_cooldown_s < 0:
        raise ConfigError("SENSOR_COOLDOWN_S must be >= 0.")

    sensor_end_after_absence_s = _parse_float(
        _get_str(source, "SENSOR_END_AFTER_ABSENCE_S", ""),
        default=0.0,
        key="SENSOR_END_AFTER_ABSENCE_S",
    )
    if sensor_end_after_absence_s < 0:
        raise ConfigError("SENSOR_END_AFTER_ABSENCE_S must be >= 0.")

    wakeword_threshold = _parse_float(
        _get_str(source, "WAKEWORD_THRESHOLD", ""), default=0.5, key="WAKEWORD_THRESHOLD"
    )
    if not (0.0 < wakeword_threshold <= 1.0):
        raise ConfigError("WAKEWORD_THRESHOLD must be in (0.0, 1.0].")

    wakeword_cooldown_s = _parse_float(
        _get_str(source, "WAKEWORD_COOLDOWN_S", ""), default=4.0, key="WAKEWORD_COOLDOWN_S"
    )
    if wakeword_cooldown_s < 0:
        raise ConfigError("WAKEWORD_COOLDOWN_S must be >= 0.")

    wakeword_release_delay_ms = _parse_int(
        _get_str(source, "WAKEWORD_RELEASE_DELAY_MS", ""),
        default=200,
        key="WAKEWORD_RELEASE_DELAY_MS",
    )
    if wakeword_release_delay_ms < 0:
        raise ConfigError("WAKEWORD_RELEASE_DELAY_MS must be >= 0.")

    demo_idle_timeout_s = _parse_float(
        _get_str(source, "DEMO_IDLE_TIMEOUT_S", ""), default=45.0, key="DEMO_IDLE_TIMEOUT_S"
    )
    if demo_idle_timeout_s < 0:
        raise ConfigError("DEMO_IDLE_TIMEOUT_S must be >= 0.")

    voice_pipeline_mode = _get_str(source, "VOICE_PIPELINE_MODE", "unified").lower()
    if voice_pipeline_mode not in _VOICE_PIPELINE_MODES:
        raise ConfigError(
            f"Invalid VOICE_PIPELINE_MODE: {voice_pipeline_mode!r} "
            "(expected 'unified' or 'segmented')."
        )

    stt_provider = _get_str(source, "STT_PROVIDER", "").lower()
    if stt_provider and stt_provider not in _STT_PROVIDERS:
        raise ConfigError(
            f"Invalid STT_PROVIDER: {stt_provider!r} "
            "(expected 'deepgram', 'assemblyai', 'faster_whisper', 'groq', or blank)."
        )

    cascade_llm_provider = _get_str(source, "CASCADE_LLM_PROVIDER", "").lower()
    if cascade_llm_provider and cascade_llm_provider not in _CASCADE_LLM_PROVIDERS:
        raise ConfigError(
            f"Invalid CASCADE_LLM_PROVIDER: {cascade_llm_provider!r} "
            "(expected 'gemini', 'anthropic', 'openai_compat', 'groq', or blank)."
        )

    raw_reasoning_effort = source.get("CASCADE_LLM_REASONING_EFFORT")
    if raw_reasoning_effort is None:
        cascade_llm_reasoning_effort = "low"
    else:
        cascade_llm_reasoning_effort = _expand_env_vars(raw_reasoning_effort, source).strip().lower()
    if cascade_llm_reasoning_effort not in _REASONING_EFFORT_VALUES:
        raise ConfigError(
            f"Invalid CASCADE_LLM_REASONING_EFFORT: {cascade_llm_reasoning_effort!r} "
            "(expected 'low', 'medium', 'high', 'none', 'default', or blank)."
        )

    tts_provider = _get_str(source, "TTS_PROVIDER", "").lower()
    if tts_provider and tts_provider not in _TTS_PROVIDERS:
        raise ConfigError(
            f"Invalid TTS_PROVIDER: {tts_provider!r} "
            "(expected 'cartesia', 'deepgram', 'elevenlabs', 'piper', 'kokoro', 'polly', or blank)."
        )

    turn_detection_mode = _get_str(source, "TURN_DETECTION_MODE", "silence").lower()
    if turn_detection_mode not in _TURN_DETECTION_MODES:
        raise ConfigError(
            f"Invalid TURN_DETECTION_MODE: {turn_detection_mode!r} "
            "(expected 'silence' or 'smart_turn')."
        )

    vad_stop_secs = _parse_float(
        _get_str(source, "VAD_STOP_SECS", ""),
        default=0.25,
        key="VAD_STOP_SECS",
    )
    if vad_stop_secs <= 0:
        raise ConfigError("VAD_STOP_SECS must be > 0.")

    piper_length_scale = _parse_float(
        _get_str(source, "PIPER_LENGTH_SCALE", ""),
        default=1.15,
        key="PIPER_LENGTH_SCALE",
    )
    if piper_length_scale <= 0:
        raise ConfigError("PIPER_LENGTH_SCALE must be > 0.")

    piper_sentence_silence = _parse_float(
        _get_str(source, "PIPER_SENTENCE_SILENCE", ""),
        default=0.25,
        key="PIPER_SENTENCE_SILENCE",
    )
    if piper_sentence_silence < 0:
        raise ConfigError("PIPER_SENTENCE_SILENCE must be >= 0.")

    piper_synthesis_mode = _get_str(source, "PIPER_SYNTHESIS_MODE", "turn").lower()
    assessment_word_pacing = _get_str(source, "ASSESSMENT_WORD_PACING", "list").lower()
    if piper_synthesis_mode not in _PIPER_SYNTHESIS_MODES:
        raise ConfigError(
            f"Invalid PIPER_SYNTHESIS_MODE: {piper_synthesis_mode!r} "
            "(expected 'turn' or 'sentence')."
        )

    raw_filler_phrases = _get_str(source, "FILLER_PHRASES", "")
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

    web_port = _parse_int(_get_str(source, "WEB_PORT", ""), default=8765, key="WEB_PORT")
    if not (0 <= web_port <= 65535):
        raise ConfigError(f"Invalid WEB_PORT: {web_port} (expected 0-65535).")

    sync_interval_s = _parse_int(
        _get_str(source, "SYNC_INTERVAL_S", ""), default=60, key="SYNC_INTERVAL_S"
    )
    if sync_interval_s < 5:
        raise ConfigError("SYNC_INTERVAL_S must be >= 5.")

    sync_server_url = _get_str(source, "SYNC_SERVER_URL", "").rstrip("/")
    sync_device_id = _get_str(source, "SYNC_DEVICE_ID", "")
    sync_device_token = _get_str(source, "SYNC_DEVICE_TOKEN", "")
    if features.enable_sync and (not sync_server_url or not sync_device_id or not sync_device_token):
        raise ConfigError(
            "ENABLE_SYNC=true requires SYNC_SERVER_URL, SYNC_DEVICE_ID, and SYNC_DEVICE_TOKEN."
        )

    return Settings(
        app_name=app_name,
        care_tier=care_tier,
        gemini_api_key=resolved_gemini_key,
        anthropic_api_key=anthropic_key,
        openai_api_key=openai_key,
        groq_api_key=groq_key,
        deepgram_api_key=deepgram_key,
        assemblyai_api_key=assemblyai_key,
        cartesia_api_key=cartesia_key,
        elevenlabs_api_key=elevenlabs_key,
        brave_api_key=brave_key,
        aws_access_key_id=aws_access_key_id,
        aws_secret_access_key=aws_secret_access_key,
        aws_region=aws_region,
        gemini_live_model=_get_str(source, "GEMINI_LIVE_MODEL", ""),
        gemini_live_voice=_get_str(source, "GEMINI_LIVE_VOICE", ""),
        voice_pipeline_mode=voice_pipeline_mode,
        stt_provider=stt_provider,
        stt_api_key=_get_str(source, "STT_API_KEY", ""),
        stt_model=_get_str(source, "STT_MODEL", ""),
        cascade_llm_provider=cascade_llm_provider,
        cascade_llm_model=_get_str(source, "CASCADE_LLM_MODEL", ""),
        cascade_llm_api_key=_get_str(source, "CASCADE_LLM_API_KEY", ""),
        cascade_llm_reasoning_effort=cascade_llm_reasoning_effort,
        cascade_llm_base_url=_get_str(source, "CASCADE_LLM_BASE_URL", ""),
        tts_provider=tts_provider,
        tts_api_key=_get_str(source, "TTS_API_KEY", ""),
        tts_voice=_get_str(source, "TTS_VOICE", ""),
        piper_model_dir=_get_str(source, "PIPER_MODEL_DIR", ""),
        piper_length_scale=piper_length_scale,
        piper_sentence_silence=piper_sentence_silence,
        piper_synthesis_mode=piper_synthesis_mode,
        assessment_word_pacing=assessment_word_pacing,
        enable_filler_audio=_parse_bool(
            _get_str(source, "ENABLE_FILLER_AUDIO", ""),
            default=False,
            key="ENABLE_FILLER_AUDIO",
        ),
        filler_phrases=filler_phrases,
        turn_detection_mode=turn_detection_mode,
        vad_stop_secs=vad_stop_secs,
        silence_timeout_ms=silence_timeout_ms,
        allow_barge_in=_parse_bool(
            _get_str(source, "ALLOW_BARGE_IN", ""), default=False, key="ALLOW_BARGE_IN"
        ),
        vad_start_sensitivity=vad_start,
        vad_end_sensitivity=vad_end,
        noise_gate_rms=noise_gate_rms,
        echo_tail_ms=echo_tail_ms,
        audio_input_sample_rate=audio_in,
        audio_output_sample_rate=audio_out,
        input_device_index=_parse_optional_int(
            _get_str(source, "INPUT_DEVICE_INDEX", ""), key="INPUT_DEVICE_INDEX"
        ),
        output_device_index=_parse_optional_int(
            _get_str(source, "OUTPUT_DEVICE_INDEX", ""), key="OUTPUT_DEVICE_INDEX"
        ),
        prompts_dir=Path(_get_str(source, "PROMPTS_DIR", "prompts")),
        assessments_dir=Path(_get_str(source, "ASSESSMENTS_DIR", "assessments")),
        sqlite_db_path=Path(_get_str(source, "SQLITE_DB_PATH", "data/assistant.db")),
        features=features,
        demo_mode=_parse_bool(_get_str(source, "DEMO_MODE", ""), default=False, key="DEMO_MODE"),
        demo_idle_timeout_s=demo_idle_timeout_s,
        sensor_type=sensor_type,
        sensor_gpio_pin=_parse_int(
            _get_str(source, "SENSOR_GPIO_PIN", ""), default=17, key="SENSOR_GPIO_PIN"
        ),
        sensor_echo_pin=_parse_optional_int(
            _get_str(source, "SENSOR_ECHO_PIN", ""), key="SENSOR_ECHO_PIN"
        )
        if _get_str(source, "SENSOR_ECHO_PIN", "") != ""
        else 24,
        sensor_distance_threshold_m=sensor_distance_threshold_m,
        sensor_cooldown_s=sensor_cooldown_s,
        sensor_end_after_absence_s=sensor_end_after_absence_s,
        wakeword_provider=_get_str(source, "WAKEWORD_PROVIDER", "openwakeword").lower(),
        wakeword_model=_get_str(source, "WAKEWORD_MODEL", "hey_jarvis"),
        wakeword_threshold=wakeword_threshold,
        wakeword_cooldown_s=wakeword_cooldown_s,
        wakeword_release_delay_ms=wakeword_release_delay_ms,
        post_session_provider=_get_str(source, "POST_SESSION_PROVIDER", ""),
        post_session_model=_get_str(source, "POST_SESSION_MODEL", ""),
        post_session_api_key=_get_str(source, "POST_SESSION_API_KEY", ""),
        web_display_host=_get_str(source, "WEB_DISPLAY_HOST", "127.0.0.1"),
        web_display_port=_parse_int(
            _get_str(source, "WEB_DISPLAY_PORT", ""), default=8765, key="WEB_DISPLAY_PORT"
        ),
        web_host=_get_str(source, "WEB_HOST", "127.0.0.1"),
        web_port=web_port,
        web_static_dir=Path(_get_str(source, "WEB_STATIC_DIR", "dist")),
        sync_server_url=sync_server_url,
        sync_device_id=sync_device_id,
        sync_device_token=sync_device_token,
        sync_interval_s=sync_interval_s,
        scheduler_quiet_start=_get_str(source, "SCHEDULER_QUIET_START", "21:00"),
        scheduler_quiet_end=_get_str(source, "SCHEDULER_QUIET_END", "08:00"),
        scheduler_cooldown_minutes=_parse_int(
            _get_str(source, "SCHEDULER_COOLDOWN_MINUTES", ""),
            default=90,
            key="SCHEDULER_COOLDOWN_MINUTES",
        ),
        scheduler_max_proactive_per_day=_parse_int(
            _get_str(source, "SCHEDULER_MAX_PROACTIVE_PER_DAY", ""),
            default=3,
            key="SCHEDULER_MAX_PROACTIVE_PER_DAY",
        ),
        log_level=_get_str(source, "LOG_LEVEL", "INFO").upper(),
        environment=_get_str(source, "ENVIRONMENT", "dev"),
    )

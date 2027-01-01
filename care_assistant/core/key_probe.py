"""Live key probes: actually call every configured provider and report pass/fail.

`care-assistant --check` only proves the keys are *present*. A key that is present but
revoked, mistyped, or missing a model/voice silently produces the worst kind of bug
("the model says it searched, but Brave recorded zero calls"). This module makes one
cheap real request per configured provider so the answer is unambiguous.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

_TIMEOUT_S = 12.0
_USER_AGENT = "care-assistant-key-probe/0.1"


@dataclass
class ProbeResult:
    """One provider probe outcome."""

    name: str
    status: str  # ok | fail | skipped | missing
    detail: str = ""
    http_status: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "detail": self.detail,
            "http_status": self.http_status,
        }


def _mask(secret: str) -> str:
    clean = (secret or "").strip()
    if not clean:
        return "(not set)"
    if len(clean) <= 8:
        return "*" * len(clean)
    return f"{clean[:4]}…{clean[-4:]}"


def _request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
) -> tuple[int, bytes]:
    req_headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    request = urllib.request.Request(url, headers=req_headers, data=data, method=method)
    with urllib.request.urlopen(request, timeout=_TIMEOUT_S) as response:
        return int(getattr(response, "status", 200) or 200), response.read(4096)


def _probe(
    name: str,
    key: str,
    *,
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    validate: Any = None,
    hint: str = "",
) -> ProbeResult:
    """Run one probe, turning every failure into a readable result."""
    if not (key or "").strip():
        return ProbeResult(name, "missing", f"no key configured ({hint})" if hint else "no key configured")
    try:
        status, body = _request(url, method=method, headers=headers, data=data)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(600).decode("utf-8", "replace").strip()
        except Exception:  # noqa: BLE001 - best effort only
            detail = ""
        return ProbeResult(
            name,
            "fail",
            f"HTTP {exc.code}: {detail[:300]}" if detail else f"HTTP {exc.code}",
            http_status=int(exc.code),
        )
    except Exception as exc:  # noqa: BLE001 - network/DNS/TLS all end up here
        return ProbeResult(name, "fail", f"{type(exc).__name__}: {exc}")
    if validate is not None:
        problem = validate(status, body)
        if problem:
            return ProbeResult(name, "fail", problem, http_status=status)
    return ProbeResult(name, "ok", f"HTTP {status}", http_status=status)


def _json_body(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload).encode("utf-8")


def probe_keys(settings: Any) -> list[ProbeResult]:
    """Probe every provider that has credentials configured."""
    results: list[ProbeResult] = []

    groq_key = settings.resolve_cascade_llm_api_key() if settings.cascade_llm_provider == "groq" else settings.groq_api_key
    groq_model = settings.cascade_llm_model or "openai/gpt-oss-20b"
    results.append(
        _probe(
            f"groq:llm ({groq_model})",
            groq_key,
            url="https://api.groq.com/openai/v1/chat/completions",
            method="POST",
            headers={
                "Authorization": f"Bearer {groq_key.strip()}",
                "Content-Type": "application/json",
            },
            data=_json_body(
                {
                    "model": groq_model,
                    "messages": [{"role": "user", "content": "Reply with the single word OK."}],
                    "max_tokens": 32,
                }
            ),
            validate=lambda status, body: None
            if status == 200 and b"choices" in body
            else f"unexpected response: {body[:200]!r}",
            hint="set GROQ_API_KEY",
        )
    )

    deepgram_key = settings.deepgram_api_key
    tts_model = settings.tts_voice or "aura-2-odysseus-en"
    results.append(
        _probe(
            f"deepgram:tts ({tts_model})",
            deepgram_key,
            url=f"https://api.deepgram.com/v1/speak?model={tts_model}",
            method="POST",
            headers={
                "Authorization": f"Token {deepgram_key.strip()}",
                "Content-Type": "application/json",
            },
            data=_json_body({"text": "Key check."}),
            validate=lambda status, body: None
            if status == 200 and len(body) > 100
            else f"unexpected TTS response ({len(body)} bytes): {body[:200]!r}",
            hint="set DEEPGRAM_API_KEY",
        )
    )
    results.append(
        _probe(
            "deepgram:stt",
            settings.stt_api_key or deepgram_key,
            url="https://api.deepgram.com/v1/projects",
            headers={"Authorization": f"Token {(settings.stt_api_key or deepgram_key).strip()}"},
            hint="set DEEPGRAM_API_KEY",
        )
    )

    results.append(
        _probe(
            "brave:images",
            settings.brave_api_key,
            url="https://api.search.brave.com/res/v1/images/search?q=wombat&count=1",
            headers={"X-Subscription-Token": settings.brave_api_key.strip(), "Accept": "application/json"},
            validate=lambda status, body: None
            if status == 200 and b"results" in body
            else f"unexpected Brave response: {body[:200]!r}",
            hint="set BRAVE_API_KEY",
        )
    )

    gemini_key = settings.gemini_api_key
    results.append(
        _probe(
            "gemini",
            gemini_key,
            url=f"https://generativelanguage.googleapis.com/v1beta/models?key={gemini_key.strip()}",
            validate=lambda status, body: None
            if status == 200 and b"models" in body
            else f"unexpected Gemini response: {body[:200]!r}",
            hint="set GOOGLE_API_KEY or GEMINI_API_KEY",
        )
    )

    openai_key = settings.openai_api_key
    results.append(
        _probe(
            "openai",
            openai_key,
            url="https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {openai_key.strip()}"},
            hint="set OPENAI_API_KEY",
        )
    )

    anthropic_key = settings.anthropic_api_key
    results.append(
        _probe(
            "anthropic",
            anthropic_key,
            url="https://api.anthropic.com/v1/models",
            headers={
                "x-api-key": anthropic_key.strip(),
                "anthropic-version": "2023-06-01",
            },
            hint="set ANTHROPIC_API_KEY",
        )
    )

    elevenlabs_key = settings.elevenlabs_api_key
    results.append(
        _probe(
            "elevenlabs",
            elevenlabs_key,
            url="https://api.elevenlabs.io/v1/voices",
            headers={"xi-api-key": elevenlabs_key.strip()},
            hint="set ELEVENLABS_API_KEY",
        )
    )

    cartesia_key = settings.cartesia_api_key
    results.append(
        _probe(
            "cartesia",
            cartesia_key,
            url="https://api.cartesia.ai/voices",
            headers={"X-API-Key": cartesia_key.strip()},
            hint="set CARTESIA_API_KEY",
        )
    )

    # Keyless weather (Open-Meteo) is always probed: it is the one web tool that needs
    # no key, so a failure here means the machine has no outbound network.
    try:
        status, body = _request(
            "https://api.open-meteo.com/v1/forecast?latitude=42.31&longitude=-83.04&current_weather=true"
        )
        ok = status == 200 and b"current_weather" in body
        results.append(
            ProbeResult("open-meteo:weather", "ok" if ok else "fail", f"HTTP {status}", http_status=status)
        )
    except Exception as exc:  # noqa: BLE001
        results.append(ProbeResult("open-meteo:weather", "fail", f"{type(exc).__name__}: {exc}"))

    return results


def format_probe_report(results: list[ProbeResult]) -> str:
    """Render a compact pass/fail table for the terminal."""
    width = max((len(r.name) for r in results), default=8)
    lines = ["", "Live key probe (real requests):"]
    for result in results:
        mark = {"ok": "PASS", "fail": "FAIL", "missing": "----", "skipped": "----"}.get(result.status, "????")
        detail = result.detail.replace("\n", " ").strip()
        lines.append(f"  [{mark}] {result.name:<{width}}  {detail}")
    failed = [r for r in results if r.status == "fail"]
    configured = [r for r in results if r.status in {"ok", "fail"}]
    lines.append("")
    if failed:
        lines.append(f"  {len(failed)} of {len(configured)} configured provider(s) FAILED.")
    else:
        lines.append(f"  All {len(configured)} configured provider(s) responded.")
    missing = [r.name for r in results if r.status == "missing"]
    if missing:
        lines.append(f"  Not configured (skipped): {', '.join(missing)}")
    return "\n".join(lines) + "\n"
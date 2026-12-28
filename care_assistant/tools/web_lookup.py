"""Optional keyless web lookup tools (weather & concise topic summaries) gated by ENABLE_WEB_SEARCH."""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Awaitable, Callable
from typing import Any

from care_assistant.memory.tools import LiveToolSpec


def _http_get_json(url: str, *, timeout_s: float = 5.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "care-assistant-local/0.1"})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_weather(location: str) -> dict[str, Any]:
    clean = location.strip()
    if not clean:
        return {"found": False, "error": "Location is required."}
    geo_url = (
        "https://geocoding-api.open-meteo.com/v1/search?"
        + urllib.parse.urlencode({"name": clean, "count": 1, "language": "en", "format": "json"})
    )
    geo = _http_get_json(geo_url)
    results = geo.get("results") or []
    if not results:
        return {"found": False, "location": clean, "error": "City not found."}
    place = results[0]
    lat = place["latitude"]
    lon = place["longitude"]
    label = ", ".join(p for p in [place.get("name"), place.get("admin1"), place.get("country")] if p)

    wx_url = (
        "https://api.open-meteo.com/v1/forecast?"
        + urllib.parse.urlencode(
            {
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "temperature_unit": "fahrenheit",
                "wind_speed_unit": "mph",
                "forecast_days": 1,
                "timezone": "auto",
            }
        )
    )
    wx = _http_get_json(wx_url)
    current = wx.get("current") or {}
    daily = wx.get("daily") or {}
    return {
        "found": True,
        "location": label,
        "temperature_f": current.get("temperature_2m"),
        "feels_like_f": current.get("apparent_temperature"),
        "humidity_pct": current.get("relative_humidity_2m"),
        "wind_mph": current.get("wind_speed_10m"),
        "high_f": (daily.get("temperature_2m_max") or [None])[0],
        "low_f": (daily.get("temperature_2m_min") or [None])[0],
        "precip_chance_pct": (daily.get("precipitation_probability_max") or [None])[0],
    }


def _fetch_topic_summary(topic: str) -> dict[str, Any]:
    clean = topic.strip()
    if not clean:
        return {"found": False, "error": "Topic is required."}
    slug = urllib.parse.quote(clean.replace(" ", "_"), safe="")
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}"
    data = _http_get_json(url)
    extract = str(data.get("extract", "")).strip()
    if not extract:
        return {"found": False, "topic": clean, "error": "No concise summary available."}
    return {
        "found": True,
        "title": str(data.get("title", clean)),
        "summary": extract[:600],
        "source": "wikipedia",
        "note": "Share simply in warm conversational language. Never provide medical advice.",
    }


def format_weather_summary(data: dict[str, Any]) -> str:
    """Format a compact one-line weather summary for the kiosk idle screen."""
    if not data.get("found"):
        return ""
    loc = str(data.get("location", "")).split(",")[0].strip()
    temp = data.get("temperature_f")
    high = data.get("high_f")
    low = data.get("low_f")
    parts: list[str] = []
    if loc:
        parts.append(loc)
    if temp is not None:
        parts.append(f"{round(float(temp))}°F")
    if high is not None and low is not None:
        parts.append(f"H:{round(float(high))}° L:{round(float(low))}°")
    return " · ".join(parts)


def build_web_lookup_tools(
    *,
    on_weather_update: Callable[[str], Awaitable[None]] | None = None,
) -> tuple[LiveToolSpec, ...]:
    """Return optional keyless weather and general-knowledge lookup tools."""

    async def _get_local_weather(args: dict[str, Any]) -> dict[str, Any]:
        location = str(args.get("location", "")).strip()
        try:
            result = await asyncio.to_thread(_fetch_weather, location)
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
            return {"found": False, "location": location, "error": f"Weather lookup unavailable: {exc}"}
        if on_weather_update is not None and result.get("found"):
            summary = format_weather_summary(result)
            if summary:
                await on_weather_update(summary)
        return result

    async def _lookup_web_topic(args: dict[str, Any]) -> dict[str, Any]:
        topic = str(args.get("topic", "")).strip()
        try:
            return await asyncio.to_thread(_fetch_topic_summary, topic)
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
            return {"found": False, "topic": topic, "error": f"Topic lookup unavailable: {exc}"}

    return (
        LiveToolSpec(
            name="get_local_weather",
            description=(
                "Fetch current weather and today's high/low forecast for a city using a keyless "
                "public weather service."
            ),
            properties={
                "location": {
                    "type": "string",
                    "description": "City name, e.g. 'Portland, Oregon'.",
                }
            },
            required=("location",),
            handler=_get_local_weather,
        ),
        LiveToolSpec(
            name="lookup_web_topic",
            description=(
                "Look up a concise factual summary for a general topic (history, birds, gardening, "
                "recipes, places). Do NOT use for medical diagnosis or clinical advice."
            ),
            properties={
                "topic": {
                    "type": "string",
                    "description": "Short topic title, e.g. 'American robin' or 'hydrangea'.",
                }
            },
            required=("topic",),
            handler=_lookup_web_topic,
        ),
    )

"""Web lookup tools: keyless Open-Meteo weather + Brave Search (LLM Context, images, videos) with Wikipedia fallback."""

from __future__ import annotations

import asyncio
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Awaitable, Callable
from typing import Any

from care_assistant.memory.tools import LiveToolSpec

GalleryLookupFn = Callable[[str, str], list[dict[str, Any]]]

_BRAVE_LLM_CONTEXT_URL = "https://api.search.brave.com/res/v1/llm/context"
_BRAVE_IMAGES_URL = "https://api.search.brave.com/res/v1/images/search"
_BRAVE_VIDEOS_URL = "https://api.search.brave.com/res/v1/videos/search"
_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def _http_get_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout_s: float = 6.0,
) -> dict[str, Any]:
    req_headers = {"User-Agent": "care-assistant-local/0.1", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _brave_get_json(url: str, api_key: str, *, timeout_s: float = 6.0) -> dict[str, Any]:
    return _http_get_json(
        url,
        headers={"X-Subscription-Token": api_key.strip()},
        timeout_s=timeout_s,
    )


def extract_youtube_id(url: str) -> str | None:
    """Extract an 11-character YouTube video ID from common watch/share/shorts URLs."""
    raw = str(url or "").strip()
    if not raw:
        return None
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError:
        return None
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if host == "youtu.be":
        candidate = parsed.path.lstrip("/").split("/")[0]
        return candidate if _YOUTUBE_ID_RE.match(candidate) else None
    if host in {"youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com"}:
        if parsed.path == "/watch":
            qs = urllib.parse.parse_qs(parsed.query)
            candidate = (qs.get("v") or [""])[0]
            return candidate if _YOUTUBE_ID_RE.match(candidate) else None
        for prefix in ("/embed/", "/shorts/", "/live/"):
            if parsed.path.startswith(prefix):
                candidate = parsed.path[len(prefix) :].split("/")[0]
                return candidate if _YOUTUBE_ID_RE.match(candidate) else None
    return None


def fetch_brave_llm_context(
    query: str,
    api_key: str,
    *,
    max_tokens: int = 1200,
) -> dict[str, Any]:
    """Search Brave LLM Context API for grounded, token-budgeted factual snippets."""
    clean = query.strip()
    if not clean:
        return {"found": False, "error": "Topic is required."}
    url = (
        _BRAVE_LLM_CONTEXT_URL
        + "?"
        + urllib.parse.urlencode(
            {
                "q": clean,
                "maximum_number_of_tokens": max(256, int(max_tokens)),
                "context_threshold_mode": "strict",
                "safesearch": "strict",
            }
        )
    )
    data = _brave_get_json(url, api_key)
    grounding = data.get("grounding") or {}
    generic = grounding.get("generic") or []
    snippets: list[str] = []
    sources: list[dict[str, str]] = []
    title = clean
    for entry in generic[:4]:
        if not isinstance(entry, dict):
            continue
        entry_title = str(entry.get("title", "")).strip()
        entry_url = str(entry.get("url", "")).strip()
        entry_snippets = entry.get("snippets") or []
        if entry_title and title == clean:
            title = entry_title
        if entry_url:
            host = urllib.parse.urlparse(entry_url).netloc.removeprefix("www.")
            sources.append(
                {
                    "title": entry_title or host or clean,
                    "url": entry_url,
                    "source": host or "Web",
                    "snippet": str(entry_snippets[0]).strip()[:260] if entry_snippets else "",
                }
            )
        for chunk in entry_snippets[:2]:
            text = str(chunk).strip()
            if text:
                snippets.append(text[:420])
    if not snippets:
        return {"found": False, "topic": clean, "error": "No grounded context found."}
    combined = " ".join(snippets)[:900]
    return {
        "found": True,
        "title": title,
        "summary": combined,
        "source": "Brave Search",
        "sources": sources,
        "note": (
            "Share the key facts warmly in 1 to 3 plain spoken sentences. "
            "No markdown, no emojis, and never give medical advice."
        ),
    }


def fetch_brave_images(
    query: str,
    api_key: str,
    *,
    count: int = 6,
) -> list[dict[str, Any]]:
    """Search Brave Images API with strict safe-search filtering."""
    clean = query.strip()
    if not clean:
        return []
    url = (
        _BRAVE_IMAGES_URL
        + "?"
        + urllib.parse.urlencode(
            {
                "q": clean,
                "count": max(1, min(12, int(count))),
                "safesearch": "strict",
            }
        )
    )
    data = _brave_get_json(url, api_key)
    results = data.get("results") or []
    items: list[dict[str, Any]] = []
    for idx, entry in enumerate(results):
        if not isinstance(entry, dict):
            continue
        thumb = entry.get("thumbnail") or {}
        props = entry.get("properties") or {}
        meta_url = entry.get("meta_url") or {}
        thumb_src = str(thumb.get("src", "")).strip()
        full_url = str(props.get("url", "")).strip() or thumb_src
        if not thumb_src and not full_url:
            continue
        items.append(
            {
                "id": f"brave-img-{idx}",
                "title": str(entry.get("title", clean)).strip() or clean,
                "image_url": thumb_src or full_url,
                "full_url": full_url,
                "page_url": str(entry.get("url", "")).strip(),
                "source": str(meta_url.get("hostname", "")).removeprefix("www.") or "Web",
            }
        )
    return items


def fetch_brave_videos(
    query: str,
    api_key: str,
    *,
    count: int = 6,
    prefer_youtube: bool = True,
) -> list[dict[str, Any]]:
    """Search Brave Videos API with strict safe-search and parse YouTube embeds."""
    clean = query.strip()
    if not clean:
        return []
    effective_query = f"{clean} site:youtube.com" if prefer_youtube and "site:" not in clean.lower() else clean
    url = (
        _BRAVE_VIDEOS_URL
        + "?"
        + urllib.parse.urlencode(
            {
                "q": effective_query,
                "count": max(1, min(12, int(count))),
                "safesearch": "strict",
            }
        )
    )
    data = _brave_get_json(url, api_key)
    results = data.get("results") or []
    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(results):
        if not isinstance(entry, dict):
            continue
        watch_url = str(entry.get("url", "")).strip()
        if not watch_url:
            continue
        yt_id = extract_youtube_id(watch_url)
        embed_url = f"https://www.youtube-nocookie.com/embed/{yt_id}" if yt_id else ""
        if prefer_youtube and not yt_id:
            continue
        item_id = f"yt-{yt_id}" if yt_id else f"brave-vid-{idx}"
        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)
        thumb = entry.get("thumbnail") or {}
        video_meta = entry.get("video") or {}
        items.append(
            {
                "id": item_id,
                "title": str(entry.get("title", clean)).strip() or clean,
                "category": "search",
                "duration": str(video_meta.get("duration", "") or "").strip(),
                "source": str(video_meta.get("publisher", "") or "YouTube").strip(),
                "creator": str(video_meta.get("creator", "") or "").strip(),
                "thumbnail_url": str(thumb.get("src", "") or "").strip(),
                "embed_url": embed_url,
                "watch_url": watch_url,
                "description": str(entry.get("description", "") or "").strip()[:220],
            }
        )
    return items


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


def format_spoken_weather_summary(data: dict[str, Any]) -> str:
    """Format a fully spelled-out weather sentence suitable for speech synthesis."""
    if not data.get("found"):
        return ""
    loc = str(data.get("location", "")).split(",")[0].strip() or "your area"
    temp = data.get("temperature_f")
    high = data.get("high_f")
    low = data.get("low_f")
    wind = data.get("wind_mph")
    precip = data.get("precip_chance_pct")

    sentences: list[str] = []
    if temp is not None:
        deg = round(float(temp))
        unit = "degree Fahrenheit" if abs(deg) == 1 else "degrees Fahrenheit"
        sentences.append(f"It is currently {deg} {unit} in {loc}.")
    if high is not None and low is not None:
        sentences.append(
            f"Today has a high of {round(float(high))} and a low of {round(float(low))} degrees Fahrenheit."
        )
    if wind is not None and float(wind) >= 1:
        sentences.append(f"Winds are around {round(float(wind))} miles per hour.")
    if precip is not None and float(precip) >= 10:
        sentences.append(f"There is a {round(float(precip))} percent chance of precipitation.")
    return " ".join(sentences)


def build_web_lookup_tools(
    *,
    brave_api_key: str = "",
    gallery_lookup: GalleryLookupFn | None = None,
    on_weather_update: Callable[[str], Awaitable[None]] | None = None,
    on_weather_card: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    on_topic_card: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    on_images_card: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> tuple[LiveToolSpec, ...]:
    """Return weather, grounded topic search (Brave LLM Context / Wikipedia), and safe image search."""
    resolved_brave_key = brave_api_key.strip()

    async def _get_local_weather(args: dict[str, Any]) -> dict[str, Any]:
        location = str(args.get("location", "")).strip()
        try:
            result = await asyncio.to_thread(_fetch_weather, location)
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
            return {"found": False, "location": location, "error": f"Weather lookup unavailable: {exc}"}
        if result.get("found"):
            summary = format_weather_summary(result)
            spoken = format_spoken_weather_summary(result)
            result["spoken_summary"] = spoken
            result["note"] = (
                "Always read temperatures and speeds using full words (for example 'degrees Fahrenheit' "
                "and 'miles per hour'). Do not use abbreviations or emojis."
            )
            if on_weather_update is not None and summary:
                await on_weather_update(summary)
            if on_weather_card is not None:
                await on_weather_card(
                    {
                        "weather": summary,
                        "weather_card": {
                            "location": result.get("location", location),
                            "temperature_f": result.get("temperature_f"),
                            "feels_like_f": result.get("feels_like_f"),
                            "high_f": result.get("high_f"),
                            "low_f": result.get("low_f"),
                            "humidity_pct": result.get("humidity_pct"),
                            "wind_mph": result.get("wind_mph"),
                            "precip_chance_pct": result.get("precip_chance_pct"),
                            "summary": summary,
                            "spoken_summary": spoken,
                        },
                    }
                )
        return result

    async def _lookup_web_topic(args: dict[str, Any]) -> dict[str, Any]:
        topic = str(args.get("topic", "")).strip()
        if not topic:
            return {"found": False, "error": "Topic is required."}
        result: dict[str, Any] | None = None
        if resolved_brave_key:
            try:
                brave_res = await asyncio.to_thread(fetch_brave_llm_context, topic, resolved_brave_key)
                if brave_res.get("found"):
                    result = brave_res
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
                result = None
        if result is None:
            try:
                result = await asyncio.to_thread(_fetch_topic_summary, topic)
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
                return {"found": False, "topic": topic, "error": f"Topic lookup unavailable: {exc}"}
        if result.get("found") and on_topic_card is not None:
            await on_topic_card(
                {
                    "web_card": {
                        "title": result.get("title", topic),
                        "source": result.get("source", "Reference"),
                        "summary": result.get("summary", ""),
                        "results": result.get("sources") or [],
                    }
                }
            )
        return result

    async def _search_images(args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query", "")).strip()
        if not query:
            return {"found": False, "error": "Image search query is required."}

        # Prefer caregiver-uploaded family/local images before hitting web search.
        if gallery_lookup is not None:
            local_matches = gallery_lookup("image", query)
            if local_matches:
                items = [
                    {
                        "id": str(item.get("id", "")),
                        "title": str(item.get("title", query)),
                        "image_url": f"/api/gallery/{item['id']}/media",
                        "full_url": f"/api/gallery/{item['id']}/media",
                        "source": "Caregiver Gallery",
                        "caption": str(item.get("description", "")).strip(),
                    }
                    for item in local_matches[:8]
                ]
                if on_images_card is not None:
                    await on_images_card(
                        {
                            "images": {
                                "query": query,
                                "source": "Caregiver Gallery",
                                "items": items,
                            }
                        }
                    )
                return {
                    "found": True,
                    "source": "gallery",
                    "count": len(items),
                    "titles": [i["title"] for i in items],
                    "note": (
                        f"Showing {len(items)} photo(s) from the caregiver gallery matching {query}. "
                        "Describe warmly that you pulled them from the family gallery."
                    ),
                }

        if not resolved_brave_key:
            return {
                "found": False,
                "error": "No matching caregiver gallery photos and BRAVE_API_KEY is not configured.",
            }
        try:
            items = await asyncio.to_thread(fetch_brave_images, query, resolved_brave_key, count=6)
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
            return {"found": False, "query": query, "error": f"Image search unavailable: {exc}"}
        if not items:
            return {"found": False, "query": query, "error": "No images found."}
        if on_images_card is not None:
            await on_images_card(
                {
                    "images": {
                        "query": query,
                        "source": "Brave Images",
                        "items": items,
                    }
                }
            )
        return {
            "found": True,
            "source": "brave",
            "count": len(items),
            "titles": [i["title"] for i in items[:4]],
            "note": f"Showing {len(items)} safe image result(s) for {query} on screen.",
        }

    return (
        LiveToolSpec(
            name="get_local_weather",
            description=(
                "Fetch current weather and today's high/low forecast for a city and display "
                "a clean weather card on screen."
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
                "Search the web for accurate, up-to-date answers and concise factual summaries "
                "(news, history, birds, gardening, recipes, places) and show a card on screen. "
                "Do NOT use for medical diagnosis or clinical advice."
            ),
            properties={
                "topic": {
                    "type": "string",
                    "description": "Short topic or question, e.g. 'American robin' or 'hydrangea care'.",
                }
            },
            required=("topic",),
            handler=_lookup_web_topic,
        ),
        LiveToolSpec(
            name="search_images",
            description=(
                "Show pictures on screen matching a request. Automatically checks caregiver-uploaded "
                "family gallery photos first, then falls back to safe web image search."
            ),
            properties={
                "query": {
                    "type": "string",
                    "description": "What pictures to show, e.g. 'golden retriever', 'blue hydrangeas', or 'grandkids'.",
                }
            },
            required=("query",),
            handler=_search_images,
        ),
    )

"""Offline-friendly smart-home style voice commands with caregiver gallery priority and optional Brave search."""

from __future__ import annotations

import asyncio
import urllib.error
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from care_assistant.memory.tools import LiveToolSpec
from care_assistant.tools.web_lookup import fetch_brave_videos

GalleryLookupFn = Callable[[str, str], list[dict[str, Any]]]
VideoSearchFn = Callable[[str], list[dict[str, Any]]]

MUSIC_LIBRARY: list[dict[str, Any]] = [
    {
        "id": "morning_piano",
        "title": "Morning Piano",
        "artist": "Calm Companion Audio",
        "mood": "piano",
        "description": "Soft, unhurried solo piano chords.",
        "duration_s": 240,
    },
    {
        "id": "soft_rain",
        "title": "Windowpane Rain",
        "artist": "Calm Companion Audio",
        "mood": "rain",
        "description": "Gentle steady rain with warm low tones.",
        "duration_s": 300,
    },
    {
        "id": "ocean_breeze",
        "title": "Quiet Tide",
        "artist": "Calm Companion Audio",
        "mood": "nature",
        "description": "Slow rolling waves and airy pads.",
        "duration_s": 270,
    },
    {
        "id": "warm_strings",
        "title": "Afternoon Strings",
        "artist": "Calm Companion Audio",
        "mood": "calm",
        "description": "Mellow acoustic chords for relaxing or reading.",
        "duration_s": 255,
    },
]

VIDEO_LIBRARY: list[dict[str, Any]] = [
    {
        "id": "forest_walk",
        "title": "Peaceful Forest Walk",
        "category": "nature",
        "duration": "30 minutes",
        "source": "YouTube",
        "embed_url": "https://www.youtube-nocookie.com/embed/xNN7iTA57jM",
        "watch_url": "https://www.youtube.com/watch?v=xNN7iTA57jM",
        "description": "Sunlight filtering through tall trees with soft birdsong.",
    },
    {
        "id": "ocean_waves",
        "title": "Relaxing Ocean Waves",
        "category": "nature",
        "duration": "20 minutes",
        "source": "YouTube",
        "embed_url": "https://www.youtube-nocookie.com/embed/bn9F19Hi1Lk",
        "watch_url": "https://www.youtube.com/watch?v=bn9F19Hi1Lk",
        "description": "Calm blue waves rolling onto a quiet sandy shore.",
    },
    {
        "id": "garden_birds",
        "title": "Backyard Songbirds",
        "category": "birds",
        "duration": "15 minutes",
        "source": "YouTube",
        "embed_url": "https://www.youtube-nocookie.com/embed/Qm846KdZN_c",
        "watch_url": "https://www.youtube.com/watch?v=Qm846KdZN_c",
        "description": "Colorful songbirds visiting a sunny garden feeder.",
    },
    {
        "id": "cozy_fireplace",
        "title": "Cozy Crackling Fireplace",
        "category": "cozy",
        "duration": "60 minutes",
        "source": "YouTube",
        "embed_url": "https://www.youtube-nocookie.com/embed/L_LUpnjgPso",
        "watch_url": "https://www.youtube.com/watch?v=L_LUpnjgPso",
        "description": "Warm glowing hearth for a quiet afternoon or evening.",
    },
]

_AMBIENT_KEYWORDS = (
    "piano",
    "rain",
    "ocean",
    "tide",
    "wave",
    "water",
    "sea",
    "calm",
    "relax",
    "sleep",
    "soft",
    "strings",
    "ambient",
    "quiet",
    "peaceful",
    "nature",
    "study",
    "reading",
)

_SAVED_QUERY_HINTS = ("my ", "saved", "uploaded", "gallery", "family", "favorite")

_JOKES: list[str] = [
    "Why did the scarecrow win an award? Because he was outstanding in his field.",
    "What do you call a fake noodle? An impasta.",
    "Why did the bicycle fall over? It was two tired.",
    "What do you call cheese that is not yours? Nacho cheese.",
    "Why do bees have sticky hair? Because they always use honeycombs.",
    "What did the ocean say to the beach? Nothing, it just waved.",
    "Why could the pony not sing a lullaby? She was a little horse.",
    "How does a penguin build its house? Igloos it together.",
    "What do you call a sleeping dinosaur? A dino-snore.",
    "Why did the tomato turn red? Because it saw the salad dressing.",
    "What kind of tree fits in your hand? A palm tree.",
    "Why did the golfer bring two pairs of pants? In case he got a hole in one.",
]


def _pick_track_index(query: str) -> int:
    q = query.strip().lower()
    if not q:
        return 0
    tokens = [tok for tok in q.replace("-", " ").split() if len(tok) >= 3]
    best_idx: int | None = None
    best_score = 0
    for idx, track in enumerate(MUSIC_LIBRARY):
        primary_hay = f"{track['id']} {track['title']} {track['mood']}".lower()
        desc_hay = track["description"].lower()
        score = 0
        if q in primary_hay:
            score += 10
        for tok in tokens:
            if tok in primary_hay:
                score += 4
            elif tok in desc_hay:
                score += 1
        if score == 0 and q in desc_hay:
            score = 1
        if score > best_score:
            best_score = score
            best_idx = idx
    if best_idx is not None:
        return best_idx
    if "relax" in q or "sleep" in q or "calm" in q or "soft" in q:
        return 0
    if "water" in q or "sea" in q or "wave" in q:
        return 2
    if "classical" in q or "string" in q or "guitar" in q:
        return 3
    return 0


def _pick_videos(topic: str) -> list[dict[str, Any]]:
    q = topic.strip().lower()
    if not q:
        return list(VIDEO_LIBRARY)
    primary = [
        v
        for v in VIDEO_LIBRARY
        if q in v["title"].lower() or q in v["category"].lower()
    ]
    secondary = [
        v
        for v in VIDEO_LIBRARY
        if v not in primary and q in v["description"].lower()
    ]
    matches = primary + secondary
    if not matches:
        return list(VIDEO_LIBRARY)
    remainder = [v for v in VIDEO_LIBRARY if v not in matches]
    return matches + remainder


def _gallery_to_track(item: dict[str, Any]) -> dict[str, Any]:
    gid = str(item.get("id", ""))
    return {
        "id": gid,
        "title": str(item.get("title", "Saved Song")).strip() or "Saved Song",
        "artist": "Caregiver Gallery",
        "mood": "gallery",
        "description": str(item.get("description", "")).strip(),
        "duration_s": 0,
        "audio_url": f"/api/gallery/{gid}/media",
    }


def _gallery_to_video(item: dict[str, Any]) -> dict[str, Any]:
    gid = str(item.get("id", ""))
    return {
        "id": gid,
        "title": str(item.get("title", "Saved Video")).strip() or "Saved Video",
        "category": "gallery",
        "duration": "",
        "source": "Caregiver Gallery",
        "local_url": f"/api/gallery/{gid}/media",
        "description": str(item.get("description", "")).strip(),
    }


def _gallery_to_image(item: dict[str, Any]) -> dict[str, Any]:
    gid = str(item.get("id", ""))
    url = f"/api/gallery/{gid}/media"
    return {
        "id": gid,
        "title": str(item.get("title", "Family Photo")).strip() or "Family Photo",
        "image_url": url,
        "full_url": url,
        "source": "Caregiver Gallery",
        "caption": str(item.get("description", "")).strip(),
    }


def build_home_command_tools(
    display: Any,
    *,
    schedule_go_home: Callable[[], None] | None = None,
    on_joke_callback: Callable[[], Awaitable[None]] | None = None,
    gallery_lookup: GalleryLookupFn | None = None,
    brave_api_key: str = "",
    video_searcher: VideoSearchFn | None = None,
    checklists_lookup: Callable[[], list[dict[str, Any]]] | None = None,
) -> tuple[LiveToolSpec, ...]:
    """Build Nest/Alexa-style command tools backed by caregiver gallery, offline media, and optional Brave search."""
    joke_state = {"index": 0}
    media_state: dict[str, Any] = {
        "track_index": 0,
        "playing": False,
        "tracks": list(MUSIC_LIBRARY),
    }
    resolved_brave_key = brave_api_key.strip()

    async def _show(scene: str, payload: dict[str, Any]) -> bool:
        show_fn = getattr(display, "show_scene", None)
        if not callable(show_fn):
            return False
        await show_fn(scene, payload)
        return True

    async def _search_videos(query: str) -> list[dict[str, Any]]:
        if video_searcher is not None:
            return await asyncio.to_thread(video_searcher, query)
        if not resolved_brave_key:
            return []
        try:
            return await asyncio.to_thread(fetch_brave_videos, query, resolved_brave_key, count=6)
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
            return []

    def _lookup_gallery(kind: str, query: str) -> list[dict[str, Any]]:
        if gallery_lookup is None:
            return []
        try:
            return gallery_lookup(kind, query)
        except Exception:
            return []

    async def _go_home(args: dict[str, Any]) -> dict[str, Any]:
        keep_listening = bool(args.get("keep_listening", False))
        if keep_listening or schedule_go_home is None:
            await _show("active", {})
            return {
                "done": True,
                "screen": "active",
                "note": "Cleared any open card and returned to the main companion screen.",
            }
        schedule_go_home()
        return {
            "done": True,
            "screen": "home",
            "note": (
                "Returning to the home clock screen right after you finish a brief warm reply. "
                "Say a short friendly confirmation."
            ),
        }

    async def _play_music(args: dict[str, Any]) -> dict[str, Any]:
        action = str(args.get("action", "play")).strip().lower() or "play"
        query = str(args.get("query", "")).strip()
        q_lower = query.lower()

        if action == "stop":
            media_state["playing"] = False
            await _show("active", {})
            return {"playing": False, "action": "stop", "note": "Stopped music and closed the player."}

        tracks: list[dict[str, Any]] = list(media_state["tracks"]) or list(MUSIC_LIBRARY)

        if action == "pause":
            media_state["playing"] = False
        elif action == "next":
            media_state["track_index"] = (media_state["track_index"] + 1) % len(tracks)
            media_state["playing"] = True
        elif action == "previous":
            media_state["track_index"] = (media_state["track_index"] - 1) % len(tracks)
            media_state["playing"] = True
        elif action == "resume":
            media_state["playing"] = True
        else:
            # 1) Check caregiver-uploaded music gallery first.
            is_saved_hint = any(hint in q_lower for hint in _SAVED_QUERY_HINTS)
            gallery_query = "" if is_saved_hint and not any(
                w for w in q_lower.split() if w not in {"my", "saved", "uploaded", "gallery", "music", "song", "songs", "play"}
            ) else query
            local_music = _lookup_gallery("music", gallery_query)
            if local_music:
                tracks = [_gallery_to_track(item) for item in local_music]
                media_state["tracks"] = tracks
                media_state["track_index"] = 0
                media_state["playing"] = True
            elif query and not any(kw in q_lower for kw in _AMBIENT_KEYWORDS) and (
                video_searcher is not None or resolved_brave_key
            ):
                # 2) Specific artist/song requested -> search Brave Videos for a playable YouTube music video.
                found_music = await _search_videos(f"{query} music")
                if found_music:
                    selected = found_music[0]
                    shown = await _show(
                        "video",
                        {
                            "video": {
                                "selected_id": selected["id"],
                                "selected": selected,
                                "items": found_music,
                            }
                        },
                    )
                    return {
                        "shown": shown,
                        "action": "play",
                        "source": "youtube_search",
                        "playing": True,
                        "track": selected["title"],
                        "note": (
                            f"Opened {selected['title']} in the player. "
                            "Let the speaker know it is ready on screen."
                        ),
                    }
                tracks = list(MUSIC_LIBRARY)
                media_state["tracks"] = tracks
                media_state["track_index"] = _pick_track_index(query)
                media_state["playing"] = True
            else:
                # 3) Built-in calm offline ambient library.
                tracks = list(MUSIC_LIBRARY)
                media_state["tracks"] = tracks
                media_state["track_index"] = _pick_track_index(query) if query else 0
                media_state["playing"] = True

        track = tracks[media_state["track_index"] % len(tracks)]
        shown = await _show(
            "media",
            {
                "media": {
                    "playing": media_state["playing"],
                    "track_index": media_state["track_index"] % len(tracks),
                    "track": track,
                    "tracks": tracks,
                }
            },
        )
        source_label = "gallery" if track.get("audio_url") else "ambient"
        return {
            "shown": shown,
            "action": action,
            "source": source_label,
            "playing": media_state["playing"],
            "track": track["title"],
            "mood": track.get("mood", "calm"),
            "note": (
                f"Now playing {track['title']} on the media player."
                if media_state["playing"]
                else f"Paused {track['title']}."
            ),
        }

    async def _show_videos(args: dict[str, Any]) -> dict[str, Any]:
        topic = str(args.get("topic", "")).strip()
        q_lower = topic.lower()

        # 1) Check caregiver-uploaded videos first.
        is_saved_hint = any(hint in q_lower for hint in _SAVED_QUERY_HINTS)
        gallery_query = "" if is_saved_hint else topic
        local_videos = _lookup_gallery("video", gallery_query)
        if local_videos:
            videos = [_gallery_to_video(item) for item in local_videos]
            selected = videos[0]
            shown = await _show(
                "video",
                {
                    "video": {
                        "selected_id": selected["id"],
                        "selected": selected,
                        "items": videos,
                    }
                },
            )
            return {
                "shown": shown,
                "source": "gallery",
                "selected_title": selected["title"],
                "count": len(videos),
                "available_titles": [v["title"] for v in videos],
                "note": (
                    f"Opened saved video {selected['title']} from the caregiver gallery."
                ),
            }

        # 2) Search Brave Videos when configured and a specific topic was requested.
        if topic and (video_searcher is not None or resolved_brave_key):
            searched = await _search_videos(topic)
            if searched:
                selected = searched[0]
                shown = await _show(
                    "video",
                    {
                        "video": {
                            "selected_id": selected["id"],
                            "selected": selected,
                            "items": searched,
                        }
                    },
                )
                return {
                    "shown": shown,
                    "source": "brave",
                    "selected_title": selected["title"],
                    "count": len(searched),
                    "available_titles": [v["title"] for v in searched[:5]],
                    "note": (
                        f"Opened video search results showing {selected['title']}. "
                        "Let the speaker know they can tap any video on screen to watch."
                    ),
                }

        # 3) Fallback to curated offline calm video picks.
        videos = _pick_videos(topic)
        selected = videos[0]
        shown = await _show(
            "video",
            {
                "video": {
                    "selected_id": selected["id"],
                    "selected": selected,
                    "items": videos,
                }
            },
        )
        return {
            "shown": shown,
            "source": "curated",
            "selected_title": selected["title"],
            "count": len(videos),
            "available_titles": [v["title"] for v in videos],
            "note": (
                f"Opened the video player showing {selected['title']} alongside {len(videos) - 1} more calm choices. "
                "Let the speaker know they can tap any video on screen to watch."
            ),
        }

    async def _show_gallery(args: dict[str, Any]) -> dict[str, Any]:
        kind = str(args.get("kind", "image")).strip().lower() or "image"
        query = str(args.get("query", "")).strip()
        if kind not in {"image", "video", "music"}:
            kind = "image"
        items = _lookup_gallery(kind, query)
        if not items:
            return {
                "found": False,
                "kind": kind,
                "note": f"No saved {kind} items were found in the caregiver gallery yet.",
            }
        if kind == "music":
            tracks = [_gallery_to_track(item) for item in items]
            media_state["tracks"] = tracks
            media_state["track_index"] = 0
            media_state["playing"] = True
            await _show(
                "media",
                {
                    "media": {
                        "playing": True,
                        "track_index": 0,
                        "track": tracks[0],
                        "tracks": tracks,
                    }
                },
            )
            return {"found": True, "kind": "music", "count": len(tracks), "selected_title": tracks[0]["title"]}
        if kind == "video":
            videos = [_gallery_to_video(item) for item in items]
            await _show(
                "video",
                {
                    "video": {
                        "selected_id": videos[0]["id"],
                        "selected": videos[0],
                        "items": videos,
                    }
                },
            )
            return {"found": True, "kind": "video", "count": len(videos), "selected_title": videos[0]["title"]}

        images = [_gallery_to_image(item) for item in items[:12]]
        await _show(
            "images",
            {
                "images": {
                    "query": query or "Family Gallery",
                    "source": "Caregiver Gallery",
                    "items": images,
                }
            },
        )
        return {
            "found": True,
            "kind": "image",
            "count": len(images),
            "titles": [img["title"] for img in images[:5]],
            "note": f"Opened {len(images)} saved photo(s) from the caregiver gallery on screen.",
        }

    async def _tell_joke(_args: dict[str, Any]) -> dict[str, Any]:
        if on_joke_callback is not None:
            await on_joke_callback()
        joke = _JOKES[joke_state["index"] % len(_JOKES)]
        joke_state["index"] = (joke_state["index"] + 1) % len(_JOKES)
        return {
            "joke": joke,
            "note": "Tell this joke naturally aloud with warm timing. Do not add emojis.",
        }

    async def _set_timer(args: dict[str, Any]) -> dict[str, Any]:
        label = str(args.get("label", "Timer")).strip() or "Timer"
        raw_seconds = args.get("seconds")
        raw_minutes = args.get("minutes")
        total_s = 0
        try:
            if raw_seconds is not None:
                total_s += int(round(float(raw_seconds)))
            if raw_minutes is not None:
                total_s += int(round(float(raw_minutes) * 60))
        except (TypeError, ValueError):
            total_s = 0
        if total_s <= 0:
            return {"set": False, "error": "Please specify a positive number of minutes or seconds."}
        total_s = min(total_s, 6 * 3600)
        ends_at = (datetime.now(timezone.utc) + timedelta(seconds=total_s)).isoformat()
        shown = await _show(
            "timer",
            {
                "timer": {
                    "label": label,
                    "duration_s": total_s,
                    "remaining_s": total_s,
                    "ends_at": ends_at,
                }
            },
        )
        mins, secs = divmod(total_s, 60)
        if mins and secs:
            spoken_dur = f"{mins} {'minute' if mins == 1 else 'minutes'} and {secs} {'second' if secs == 1 else 'seconds'}"
        elif mins:
            spoken_dur = f"{mins} {'minute' if mins == 1 else 'minutes'}"
        else:
            spoken_dur = f"{secs} {'second' if secs == 1 else 'seconds'}"
        return {
            "set": True,
            "shown": shown,
            "label": label,
            "duration_s": total_s,
            "spoken_duration": spoken_dur,
            "note": f"Confirm aloud that a {spoken_dur} timer named {label} is now on screen.",
        }

    async def _show_checklist(args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("title", "")).strip().lower()
        items: list[dict[str, Any]] = []
        if checklists_lookup is not None:
            try:
                items = [c for c in checklists_lookup() if c.get("enabled", True)]
            except Exception:
                items = []
        if not items:
            return {
                "shown": False,
                "note": "No saved checklists are configured yet. Caregivers can create checklists in the dashboard.",
            }
        chosen = items[0]
        if query:
            for item in items:
                hay = f"{item.get('title', '')} {item.get('trigger_hint', '')}".lower()
                if query in hay:
                    chosen = item
                    break
        shown = await _show("checklist", {"checklist": chosen})
        pending = [i["label"] for i in chosen.get("items", []) if not i.get("checked")]
        return {
            "shown": shown,
            "title": chosen.get("title", "Checklist"),
            "remaining_count": len(pending),
            "remaining_items": pending,
            "note": (
                f"Displayed checklist '{chosen.get('title', 'Checklist')}' on screen with "
                f"{len(pending)} item(s) left to check off."
            ),
        }

    return (
        LiveToolSpec(
            name="go_home",
            description=(
                "Return to the home screen whenever the user says 'go home', 'back to home', "
                "'close everything', or wants to rest the display."
            ),
            properties={
                "keep_listening": {
                    "type": "boolean",
                    "description": "True only to clear side cards while staying in chat; false returns to the sleeping home clock.",
                }
            },
            required=(),
            handler=_go_home,
        ),
        LiveToolSpec(
            name="play_music",
            description=(
                "Open and control music on screen. Checks caregiver-uploaded songs first, plays calm "
                "offline ambient tracks for relaxing moods, or searches for requested songs/artists."
            ),
            properties={
                "action": {
                    "type": "string",
                    "description": "One of: play, pause, resume, stop, next, previous.",
                },
                "query": {
                    "type": "string",
                    "description": "Optional mood, track title, or artist name (e.g. piano, rain, Sinatra, my saved music).",
                },
            },
            required=(),
            handler=_play_music,
        ),
        LiveToolSpec(
            name="show_videos",
            description=(
                "Display videos on screen. Checks caregiver-uploaded videos first, then searches "
                "safe web videos for the requested topic, falling back to calm curated videos."
            ),
            properties={
                "topic": {
                    "type": "string",
                    "description": "Optional keyword such as nature, forest, ocean, birds, fireplace, or a specific topic.",
                }
            },
            required=(),
            handler=_show_videos,
        ),
        LiveToolSpec(
            name="show_gallery",
            description=(
                "Open caregiver-uploaded family photos, saved videos, or saved songs directly from "
                "the local gallery without searching the web."
            ),
            properties={
                "kind": {
                    "type": "string",
                    "description": "One of: image, video, music.",
                },
                "query": {
                    "type": "string",
                    "description": "Optional title or tag keyword to filter saved items.",
                },
            },
            required=(),
            handler=_show_gallery,
        ),
        LiveToolSpec(
            name="tell_joke",
            description="Fetch a clean, lighthearted joke to share aloud without repeating recent jokes.",
            properties={},
            required=(),
            handler=_tell_joke,
        ),
        LiveToolSpec(
            name="set_timer",
            description="Set a visual countdown timer on screen (for example tea steeping, a walk, or a short break).",
            properties={
                "label": {
                    "type": "string",
                    "description": "Short friendly label like 'Tea steeping' or 'Break'.",
                },
                "minutes": {
                    "type": "number",
                    "description": "Duration in minutes.",
                },
                "seconds": {
                    "type": "number",
                    "description": "Additional duration in seconds.",
                },
            },
            required=(),
            handler=_set_timer,
        ),
        LiveToolSpec(
            name="show_checklist",
            description=(
                "Display an interactive daily or leaving-the-house checklist on the tablet screen "
                "(useful in Helper mode when stepping out or doing a routine)."
            ),
            properties={
                "title": {
                    "type": "string",
                    "description": "Optional checklist name or hint, such as 'Leaving the House' or 'Morning'.",
                }
            },
            required=(),
            handler=_show_checklist,
        ),
    )

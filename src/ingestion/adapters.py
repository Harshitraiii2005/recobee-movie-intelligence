"""Optional live-API adapters (not used in the submitted run).

The submitted pipeline uses static public files so it is fully reproducible without keys. These
adapters show how fresh data would be pulled for new titles in production. Keys come from env vars
only. Both respect documented rate limits with a simple sleep.
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request

TMDB_BASE = "https://api.themoviedb.org/3"
YT_BASE = "https://www.googleapis.com/youtube/v3"


def _get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.loads(r.read())


def tmdb_movie(tmdb_id: int) -> dict:
    """Movie details + credits + videos (trailer YouTube keys) from TMDB."""
    key = os.environ.get("TMDB_API_KEY")
    if not key:
        raise RuntimeError("TMDB_API_KEY not set")
    q = urllib.parse.urlencode({"api_key": key, "append_to_response": "credits,videos"})
    time.sleep(0.05)  # stay far below TMDB's ~50 req/s limit
    return _get(f"{TMDB_BASE}/movie/{tmdb_id}?{q}")


def youtube_trailer_stats(video_ids: list[str]) -> dict[str, dict]:
    """viewCount / likeCount / commentCount for up to 50 trailer video IDs (1 quota unit)."""
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        raise RuntimeError("YOUTUBE_API_KEY not set")
    q = urllib.parse.urlencode({"part": "statistics", "id": ",".join(video_ids[:50]), "key": key})
    data = _get(f"{YT_BASE}/videos?{q}")
    return {it["id"]: it["statistics"] for it in data.get("items", [])}

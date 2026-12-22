"""Official YouTube discovery only. No extraction, streaming or download."""
import os
import re
import requests


def discover(artist, title):
    key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not key:
        return {"status": "not_configured", "videos": []}
    response = requests.get(
        "https://www.googleapis.com/youtube/v3/search",
        params={"part": "snippet", "type": "video", "maxResults": 5, "q": f"{artist} {title}", "key": key},
        timeout=12, allow_redirects=False,
    )
    if response.status_code != 200:
        raise RuntimeError("YouTube search unavailable")
    videos = []
    for item in response.json().get("items", []):
        video_id = (item.get("id") or {}).get("videoId", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            continue
        snippet = item.get("snippet") or {}
        videos.append({"title": snippet.get("title", ""), "channel": snippet.get("channelTitle", ""),
                       "url": f"https://www.youtube.com/watch?v={video_id}"})
    return {"status": "ok", "videos": videos}

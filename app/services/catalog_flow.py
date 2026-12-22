"""Spotify-first discovery and authorized YouTube fallback, without paid API."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from app.services import spotify, youtube

def youtube_url(value):
    return bool(re.fullmatch(r"https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}", value or ""))

def spotify_url(value):
    return bool(re.fullmatch(r"https://open\.spotify\.com/track/[A-Za-z0-9]{22}", value or ""))

def exact_video(item, artist, title):
    n = spotify.normalize
    nt = spotify.normalize_title
    def clean(value):
        # Presentation labels only. Never discard live/remix/edit/version labels.
        text = n(value)
        text = re.sub(r"\s*[\[(]\s*(?:official audio|audio|official music video|official video|music video|official lyric video|lyric video|lyrics)\s*[\])]\s*$", "", text)
        return nt(text)
    def credit(value):
        return n(value).replace(" and ", " & ")
    channel = n(item.get("channel") or item.get("uploader"))
    if channel.endswith(" - topic"):
        channel = channel[:-8]
    text = str(item.get("title") or "")
    if credit(item.get("artist")) == credit(artist) and clean(item.get("track")) == clean(title):
        return True
    if credit(channel) == credit(artist) and clean(text) == clean(title):
        return True
    # Both conventional title orders; the full artist credit remains required.
    actual = credit(clean(text))
    for sep in (" - ", " – ", " — ", ": "):
        for name in (artist + sep + title, title + sep + artist):
            if actual == credit(clean(name)):
                return True
    return False


def _yt(args, timeout):
    return subprocess.run(
        [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist",
         "--socket-timeout", "8", "--retries", "0", "--extractor-retries", "0",
         *args], capture_output=True, text=True, encoding="utf-8",
        errors="replace", check=True, timeout=timeout)

def youtube_match(artist, title):
    # Official search when configured; otherwise public yt-dlp metadata search.
    try:
        result = youtube.discover(artist, title)
        print("[LOOKUP] YouTube API:", result.get("status"), "candidates:", len(result.get("videos", [])), flush=True)
        for item in result.get("videos", []):
            if youtube_url(item.get("url")) and exact_video(item, artist, title):
                return item["url"]
    except Exception as exc:
        print("[LOOKUP] YouTube API failed:", type(exc).__name__, flush=True)
    try:
        data = json.loads(_yt(["--flat-playlist", "--skip-download", "--dump-single-json",
                              "ytsearch10:" + artist + " " + title], 40).stdout)
        for item in data.get("entries", []):
            if not item:
                continue
            vid = item.get("id", "")
            accepted = bool(re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) and exact_video(item, artist, title))
            print("[LOOKUP] YouTube candidate:", repr(item.get("title")), "| channel:", repr(item.get("channel") or item.get("uploader")), "| match:", accepted, flush=True)
            if accepted:
                print("[LOOKUP] YouTube selected:", vid, flush=True)
                return "https://www.youtube.com/watch?v=" + vid
    except Exception as exc:
        print("Public video lookup failed:", type(exc).__name__, flush=True)
    print("[LOOKUP] YouTube: no exact candidate", flush=True)
    return None

def spotify_match(artist, title, album=None):
    try:
        result = spotify.discover(artist, title, album)
        tracks = [x for x in result.get("tracks", []) if spotify_url(x.get("url"))]
        # Ambiguous catalog matches must not silently select a different recording.
        ids = {x["url"] for x in tracks}
        print("[LOOKUP] Spotify:", result.get("status"), "| distinct candidates:", len(ids), flush=True)
        if len(ids) == 1:
            return tracks[0]
    except Exception as exc:
        print("Spotify lookup failed:", type(exc).__name__, flush=True)
    return None

def download_authorized_video(url, artist, title, folder, max_bytes):
    """No login, cookies, premium account, anti-bot workarounds or restricted streams.
    Only explicitly open-licensed or locally allowlisted owner-approved videos.
    """
    if not youtube_url(url):
        raise ValueError("Not a canonical YouTube video URL")
    info = json.loads(_yt(["--skip-download", "--dump-single-json", url], 40).stdout)
    if not exact_video(info, artist, title):
        raise ValueError("Video metadata does not match the recognized recording")
    license_text = str(info.get("license") or "").casefold()
    approved = {x.strip() for x in os.getenv("MUSICCATCHER_APPROVED_VIDEO_IDS", "").split(",") if x.strip()}
    if not ("creative commons" in license_text or info.get("id") in approved):
        raise ValueError("No downloadable license verified")
    path = Path(folder) / "youtube.mp3"
    _yt(["-f", "bestaudio/best", "--max-filesize", str(max_bytes),
         "-x", "--audio-format", "mp3", "--audio-quality", "0",
         "--embed-metadata", "-o", str(path.with_suffix(".%(ext)s")), url], 240)
    if not path.is_file() or not 0 < path.stat().st_size <= max_bytes:
        raise ValueError("Video MP3 missing or exceeds size limit")
    return path

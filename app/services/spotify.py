"""Public and official Spotify catalog metadata, not audio extraction."""
import os
import re
import unicodedata
import threading
import time
from uuid import UUID
from urllib.parse import quote
import requests


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).casefold().split())


def normalize_title(value):
    # Preserve the version; normalize equivalent Shazam/Spotify suffix notation.
    text = normalize(value)
    version = r"([^()\[\]]*(?:mix|remix|edit|version|remaster(?:ed)?)[^()\[\]]*)"
    text = re.sub(r"\s*[\(\[]" + version + r"[\)\]]$", r" - \1", text)
    text = re.sub(r"\s+[–—-]\s+", " - ", text)
    return text


_MB_LOCK = threading.Lock()
_MB_LAST = 0.0
_MB_BASE = "https://musicbrainz.org/ws/2/"


def _mb_get(path, params):
    # MusicBrainz requests must be spaced apart, including concurrent searches.
    global _MB_LAST
    with _MB_LOCK:
        time.sleep(max(0, 1.1 - (time.monotonic() - _MB_LAST)))
        _MB_LAST = time.monotonic()
        response = requests.get(
            _MB_BASE + path, params=params,
            headers={"User-Agent": "MusicCatcher/0.7.5 (https://github.com/BennyTheLion/MusicCatcher)"},
            timeout=(4, 6), allow_redirects=False)
        if response.status_code != 200:
            raise RuntimeError("Public music catalog unavailable")
        return response.json()


def _lucene_phrase(value):
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"') + '"'


def _credit(recording):
    return "".join(str(a.get("name") or a.get("artist", {}).get("name") or "")
                   + str(a.get("joinphrase") or "")
                   for a in recording.get("artist-credit", []))


def _public_discover(artist, title, fallback):
    result = {"status": "ok", "tracks": [], "search_url": fallback,
              "catalog": "MusicBrainz"}
    try:
        # Search both equivalent version notations, but verify full title/artist.
        query = "artist:" + _lucene_phrase(artist) + " AND (recording:" + _lucene_phrase(title)
        normalized = normalize_title(title)
        if normalized != normalize(title):
            query += " OR recording:" + _lucene_phrase(normalized)
        query += ")"
        search = _mb_get("recording", {"query": query, "fmt": "json", "limit": 15})
        seen = set()
        checked = 0
        for recording in search.get("recordings", []):
            if normalize_title(recording.get("title")) != normalize_title(title):
                continue
            if normalize(_credit(recording)) != normalize(artist):
                continue
            try:
                mbid = str(UUID(recording.get("id", "")))
            except (ValueError, TypeError, AttributeError):
                continue
            checked += 1
            if checked > 3:
                break
            info = _mb_get("recording/" + mbid, {"inc": "url-rels+artist-credits", "fmt": "json"})
            if normalize_title(info.get("title")) != normalize_title(title) or normalize(_credit(info)) != normalize(artist):
                continue
            for relation in info.get("relations", []):
                url = relation.get("url", {}).get("resource", "")
                match = re.fullmatch(r"https://open\.spotify\.com/track/([A-Za-z0-9]{22})/?", url)
                if not match or match[1] in seen:
                    continue
                seen.add(match[1])
                result["tracks"].append({"id": match[1], "artist": _credit(info),
                                         "title": info["title"], "duration_ms": info.get("length"),
                                         "url": "https://open.spotify.com/track/" + match[1]})
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError):
        if not result["tracks"]:
            result["status"] = "unavailable"
    return result


def _legacy_discover(artist, title):
    fallback = "https://open.spotify.com/search/" + quote(artist + " " + title, safe="")
    client_id = os.getenv("SPOTIFY_CLIENT_ID", "")
    client_secret = os.getenv("SPOTIFY_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        return _public_discover(artist, title, fallback)
    response = requests.post(
        "https://accounts.spotify.com/api/token",
        data={"grant_type": "client_credentials"},
        auth=(client_id, client_secret), timeout=10, allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError("Spotify authentication unavailable")
    token = response.json().get("access_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("Spotify authentication unavailable")
    query = artist.strip() + " " + title.strip()
    response = requests.get(
        "https://api.spotify.com/v1/search",
        params={"q": query, "type": "track", "limit": 10},
        headers={"Authorization": "Bearer " + token},
        timeout=10, allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError("Spotify catalog unavailable")
    found = []
    for track in response.json().get("tracks", {}).get("items", []):
        artists = [a.get("name", "") for a in track.get("artists", [])]
        combined = " & ".join(artists)
        if normalize_title(track.get("name")) != normalize_title(title):
            continue
        if normalize(artist) != normalize(combined):
            continue
        track_id = track.get("id", "")
        if not re.fullmatch(r"[A-Za-z0-9]{22}", track_id):
            continue
        found.append({"id": track_id, "artist": combined, "title": track["name"],
                      "album": track.get("album", {}).get("name"), "duration_ms": track.get("duration_ms"),
                      "url": "https://open.spotify.com/track/" + track_id})
    return {"status": "ok", "tracks": found, "search_url": fallback}


def discover(artist, title, album=None):
    """Try the no-key metadata lookup first, then existing catalog services."""
    from app.services import listenbrainz
    from urllib.parse import quote
    fallback = "https://open.spotify.com/search/" + quote(artist + " " + title, safe="")
    public = listenbrainz.discover(artist, title, album)
    public["search_url"] = fallback
    if public["tracks"]:
        return public
    try:
        legacy = _legacy_discover(artist,title)
        if album:
            legacy["tracks"] = [x for x in legacy.get("tracks",[]) if normalize(x.get("album")) == normalize(album)]
        if legacy.get("tracks"):
            return legacy
        return legacy if public["status"] == "unavailable" else public
    except (OSError, RuntimeError, ValueError, TypeError):
        return public

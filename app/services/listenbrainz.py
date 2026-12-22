"""Public metadata discovery, independently verified on canonical Spotify pages."""
import json
from html.parser import HTMLParser
import re
import threading
import time
from urllib.request import Request, urlopen

_ENDPOINT = "https://labs.api.listenbrainz.org/spotify-id-from-metadata/json"
_USER_AGENT = "MusicCatcher/0.8.2 (https://github.com/BennyTheLion/MusicCatcher)"
_ID = re.compile(r"[A-Za-z0-9]{22}")
_LOCK = threading.Lock()
_LAST = 0.0



def _lookup(artist, title, album):
    import requests
    global _LAST

    payload = [{
        "artist_name": artist,
        "track_name": title,
        "release_name": album or ""
    }]

    with _LOCK:
        for attempt in range(1, 4):
            time.sleep(max(0, 1.1 - (time.monotonic() - _LAST)))
            _LAST = time.monotonic()

            try:
                with requests.post(
                    _ENDPOINT,
                    json=payload,
                    headers={"User-Agent": _USER_AGENT},
                    timeout=15,
                    allow_redirects=False
                ) as response:

                    if response.status_code == 200:
                        print("[LOOKUP] ListenBrainz HTTP 200", flush=True)
                        return response.json()

                    print("[LOOKUP] ListenBrainz HTTP",
                          response.status_code, flush=True)

                    if response.status_code not in (500, 502, 503, 504):
                        raise RuntimeError("ListenBrainz unavailable")

            except requests.exceptions.RequestException as exc:
                print("[LOOKUP] ListenBrainz attempt",
                      attempt, "failed:", str(exc), flush=True)

            if attempt < 3:
                time.sleep(attempt * 2)

        raise RuntimeError("ListenBrainz lookup failed after 3 attempts")


class _Meta(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.values = {}
    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            a = dict(attrs)
            prop = a.get("property")
            if prop in {"og:title", "og:description", "og:url", "og:type"}:
                self.values.setdefault(prop, a.get("content") or "")


def _track_metadata(track_id):
    if not _ID.fullmatch(track_id):
        raise ValueError("Invalid Spotify track ID")
    url = "https://open.spotify.com/track/" + track_id
    req = Request(url, headers={"User-Agent":_USER_AGENT, "Accept":"text/html"})
    import requests

    with requests.get(
        url,
        timeout=15,
        allow_redirects=False
    ) as response:
        if response.status_code != 200 or response.url != url:
            raise RuntimeError("Spotify track page unavailable")

        parser = _Meta()
        parser.feed(response.text[:262144])
    d = parser.values
    # Standard public Spotify OpenGraph metadata: Artist · Album · Song · Year.
    desc = [x.strip() for x in d.get("og:description", "").split(" · ")]
    if d.get("og:url") != url or d.get("og:type") != "music.song" or len(desc) < 3 or desc[2] != "Song":
        return None
    return {"id":track_id, "title":d.get("og:title"), "artist":desc[0],
            "album":desc[1], "duration_ms":None, "url":url}


def discover(artist, title, album=None):
    from app.services.spotify import normalize, normalize_title
    result = {"status":"ok","tracks":[],"catalog":"ListenBrainz"}
    try:
        rows = _lookup(artist,title,album)
        if not isinstance(rows,list):
            raise ValueError("Unexpected ListenBrainz response")
        ids = []
        for row in rows:
            if not isinstance(row,dict) or normalize(row.get("artist_name")) != normalize(artist) or normalize_title(row.get("track_name")) != normalize_title(title):
                continue
            candidates = row.get("spotify_track_ids") or []
            if not isinstance(candidates,list):
                continue
            for candidate in candidates:
                if isinstance(candidate,str) and _ID.fullmatch(candidate) and candidate not in ids:
                    ids.append(candidate)
        print("[LOOKUP] ListenBrainz candidates:", len(ids), flush=True)
        # Preserve the provider's candidate order; independently verify artist,
        # full title and recognized release (when present). Limit page requests.
        for candidate in ids[:5]:
            try:
                track = _track_metadata(candidate)
            except (OSError, RuntimeError, ValueError) as exc:
                print("[LOOKUP] Spotify page unavailable:", type(exc).__name__, flush=True)
                continue
            if not track or normalize(track.get("artist")) != normalize(artist) or normalize_title(track.get("title")) != normalize_title(title):
                continue
            if album and re.sub(
                r"\s*\([^)]*remaster(?:ed)?[^)]*\)\s*$", "",
                normalize(track.get("album"))
            ) != re.sub(
                r"\s*\([^)]*remaster(?:ed)?[^)]*\)\s*$", "",
                normalize(album)
            ):
                continue
            result["tracks"].append(track)
            print("[LOOKUP] Spotify verified:", track["url"], "| album:", track.get("album"), flush=True)
            break
        return result
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        print("[LOOKUP] ListenBrainz unavailable:", type(exc).__name__, flush=True)
        result["status"] = "unavailable"
        return result

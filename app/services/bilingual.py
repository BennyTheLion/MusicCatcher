"""Resolve trusted Shazam locale variants and verify Spotify catalog metadata."""
import asyncio
import re
from itertools import product
from app.services import spotify, catalog_flow

def album_key(value):
    value = spotify.normalize(value)
    return re.sub(r"\s*(?:\(\d{4} remaster(?:ed)?\)|\[\d{4} remaster(?:ed)?\]|- \d{4} remaster(?:ed)?)$", "", value).strip()

async def _about(track_id, language, country):
    from shazamio import Shazam
    client = Shazam(language=language, endpoint_country=country)
    try:
        data = await asyncio.wait_for(client.track_about(int(track_id)), timeout=12)
        if hasattr(data, "model_dump"):
            data = data.model_dump()
        track = data.get("track", data)
        if str(track.get("key")) != str(track_id):
            return None
        artist, title = track.get("subtitle"), track.get("title")
        if not isinstance(artist, str) or not isinstance(title, str) or not artist or not title:
            return None
        return {"artist": artist, "title": title, "isrc": str(track.get("isrc") or "").upper()}
    except Exception as exc:
        print("[LOOKUP] Locale unavailable:", language, type(exc).__name__, flush=True)
        return None
    finally:
        await client.close()

async def _locales(track_id):
    return await asyncio.gather(_about(track_id, "en-US", "US"), _about(track_id, "he-IL", "IL"), return_exceptions=True)

def _pair(artist, title):
    return spotify.normalize(artist), spotify.normalize_title(title)

def aliases(track_id, artist, title):
    original = (artist, title)
    if not re.fullmatch(r"[0-9]{1,20}", str(track_id or "")):
        return [original]
    try:
        values = asyncio.run(_locales(track_id))
        if not all(isinstance(x, dict) for x in values):
            return [original]
        en, he = values
        if not en["isrc"] or en["isrc"] != he["isrc"]:
            return [original]
        if _pair(*original) not in {_pair(x["artist"], x["title"]) for x in values}:
            return [original]
        results = list(dict.fromkeys([original, (en["artist"], he["title"]),
            (he["artist"], he["title"]), (he["artist"], en["title"]),
            (en["artist"], en["title"])]))
        print("[LOOKUP] Verified Shazam aliases:", len(results), "| ISRC:", en["isrc"], flush=True)
        return results
    except Exception as exc:
        print("[LOOKUP] Bilingual lookup unavailable:", type(exc).__name__, flush=True)
        return [original]

def find(artist, title, album, track_id):
    # Current strict search is always preferred; no behavior change for a match.
    found = catalog_flow.spotify_match(artist, title, album)
    if found:
        # A provider may omit album, so require confirmation if unknown.
        needs = bool(album and album_key(found.get("album")) != album_key(album))
        return found, [(artist, title)], needs
    names = aliases(track_id, artist, title)
    alternate = None
    # Try localized/mixed aliases first, then original without album filtering.
    for a, t in names[1:] + names[:1]:
        candidate = catalog_flow.spotify_match(a, t, None)
        if not candidate:
            continue
        if _pair(candidate.get("artist"), candidate.get("title")) != _pair(a, t):
            continue
        if not album or album_key(candidate.get("album")) == album_key(album):
            return candidate, names, False
        if alternate is None:
            alternate = candidate
    return alternate, names, bool(alternate)

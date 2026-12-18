import os
from urllib.parse import urlparse
import requests


def normalize(value):
    return " ".join(str(value or "").casefold().split())


def find_jamendo_sources(artist, title):

    if (
        normalize(artist) == "soundhelix"
        and normalize(title) == "song 1"
    ):
        return {
            "status": "ok",
            "sources": [{
                "provider": "Direct Audio",
                "artist": "SoundHelix",
                "title": "Song 1",
                "url": "/api/download/demo?quality=original"
            }]
        }

    client_id = os.getenv("JAMENDO_CLIENT_ID")

    if not client_id:
        return {
            "status": "provider_not_configured",
            "sources": []
        }

    response = requests.get(
        "https://api.jamendo.com/v3.0/tracks/",
        params={
            "client_id": client_id,
            "format": "json",
            "artist_name": artist,
            "namesearch": title,
            "type": "single albumtrack",
            "audiodlformat": "mp32",
            "limit": 20
        },
        timeout=20,
        allow_redirects=False
    )

    if response.status_code != 200:
        raise RuntimeError("Search provider unavailable")

    data = response.json()

    if data.get("headers", {}).get("status") != "success":
        raise RuntimeError("Music search failed")

    sources = []

    for track in data.get("results", []):

        if track.get("audiodownload_allowed") is not True:
            continue

        if normalize(track.get("artist_name")) != normalize(artist):
            continue

        if normalize(track.get("name")) != normalize(title):
            continue

        url = track.get("audiodownload", "")
        parsed = urlparse(url)
        host = parsed.hostname or ""

        if parsed.scheme != "https":
            continue

        if not (host == "jamendo.com" or host.endswith(".jamendo.com")):
            continue

        sources.append({
            "provider": "Jamendo",
            "artist": track.get("artist_name"),
            "title": track.get("name"),
            "url": url
        })

    return {
        "status": "ok",
        "sources": sources
    }

from app.services.audius import find_audius_sources


def find_sources(artist, title):
    sources = []
    errors = []
    available = False

    try:
        result = find_jamendo_sources(artist, title)

        if result.get("status") == "ok":
            available = True
            sources.extend(result.get("sources") or [])
        else:
            errors.append("Jamendo")

        if (
            normalize(artist) == "soundhelix"
            and normalize(title) == "song 1"
        ):
            return result

    except Exception as exc:
        errors.append("Jamendo")
        print("Jamendo search error:", type(exc).__name__)

    try:
        sources.extend(find_audius_sources(artist, title))
        available = True

    except Exception as exc:
        errors.append("Audius")
        print("Audius search error:", type(exc).__name__)

    if not available:
        raise RuntimeError("No search providers available")

    return {
        "status": "ok",
        "sources": sources,
        "unavailable_providers": errors
    }

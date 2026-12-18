import os
import re
import requests


def normalize(value):
    return " ".join(str(value or "").casefold().split())


def find_audius_sources(artist, title):
    headers = {}

    api_key = os.getenv("AUDIUS_API_KEY")
    if api_key:
        headers["x-api-key"] = api_key

    response = requests.get(
        "https://api.audius.co/v1/tracks/search",
        params={
            "query": title,
            "limit": 50
        },
        headers=headers,
        timeout=15,
        allow_redirects=False
    )

    if response.status_code != 200:
        raise RuntimeError("Audius search unavailable")

    sources = []

    for track in response.json().get("data") or []:
        user = track.get("user") or {}
        track_artist = user.get("name")
        track_title = track.get("title")

        if normalize(track_artist) != normalize(artist):
            continue

        if normalize(track_title) != normalize(title):
            continue

        if track.get("is_downloadable") is not True:
            continue

        if track.get("is_download_gated") is not False:
            continue

        if track.get("is_original_available") is not True:
            continue

        if (track.get("access") or {}).get("download") is False:
            continue

        filename = track.get("orig_filename") or ""

        if not filename.lower().endswith(".mp3"):
            continue

        track_id = str(track.get("id") or "")

        if not re.fullmatch(r"[A-Za-z0-9]+", track_id):
            continue

        sources.append({
            "provider": "Audius",
            "artist": track_artist,
            "title": track_title,
            "url": (
                "https://api.audius.co/v1/tracks/"
                + track_id
                + "/download"
            ),
            "format": "mp3",
            "duration": track.get("duration")
        })

    return sources

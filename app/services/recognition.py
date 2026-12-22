import asyncio
import time
from shazamio import Shazam

async def recognize(path):
    client = Shazam()
    start = time.perf_counter()
    try:
        result = await asyncio.wait_for(client.recognize(str(path)), 60)
        track = result.get('track') or {}
        album = next((entry.get("text") for section in track.get("sections", [])
                      if section.get("type") == "SONG" for entry in section.get("metadata", [])
                      if str(entry.get("title", "")).casefold() == "album" and entry.get("text")), None)
        return {'album': album, 'matched': bool(track), 'title': track.get('title'), 'artist': track.get('subtitle'), 'track_id': track.get('key'), 'seconds': round(time.perf_counter()-start, 2)}
    finally:
        await client.close()

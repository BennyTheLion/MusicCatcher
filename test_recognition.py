import asyncio
import json
import time
import sys
from pathlib import Path

from shazamio import Shazam


async def main():

    audio_file = Path(
        sys.argv[1] if len(sys.argv) > 1
        else "downloads/sample_10sec.wav"
    )

    if not audio_file.is_file():
        print(f"ERROR: File not found: {audio_file}")
        return 1

    print("=" * 60)
    print("MusicCatcher - Recognition POC v1.1")
    print("=" * 60)
    print(f"Audio file: {audio_file}")
    print(f"File size: {audio_file.stat().st_size:,} bytes")
    print("Recognizing music...")

    shazam = Shazam()
    start_time = time.perf_counter()

    try:
        result = await asyncio.wait_for(
            shazam.recognize(str(audio_file)),
            timeout=60
        )

        elapsed = time.perf_counter() - start_time

        output_file = Path("recognition_result.json")

        output_file.write_text(
            json.dumps(result, indent=4, ensure_ascii=False),
            encoding="utf-8"
        )

        track = result.get("track") or {}

        print("\n===== RECOGNITION RESULT =====")

        if track:
            print("Status: SUCCESS")
            print(f"Title: {track.get('title', 'Unknown')}")
            print(f"Artist: {track.get('subtitle', 'Unknown')}")
            print(f"Track ID: {track.get('key', 'Unknown')}")
            print(f"URL: {track.get('url', 'N/A')}")
        else:
            print("Status: NO MATCH")

        print(f"Recognition time: {elapsed:.2f} seconds")
        print(f"JSON saved to: {output_file.resolve()}")

        return 0 if track else 2

    except asyncio.TimeoutError:
        print("Status: TIMEOUT")
        return 3

    except Exception as exc:
        print("Status: ERROR")
        print(f"Error type: {type(exc).__name__}")
        print(f"Error: {exc}")
        return 1

    finally:
        await shazam.close()
        print("Shazam HTTP client closed.")


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

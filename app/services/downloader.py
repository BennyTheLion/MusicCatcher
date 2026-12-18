import shutil
import subprocess
import tempfile
from pathlib import Path

import requests

DEMO_URL = (
    "https://www.soundhelix.com/examples/mp3/"
    "SoundHelix-Song-1.mp3"
)

MAX_BYTES = 50 * 1024 * 1024


def prepare_demo_mp3(quality: str):
    if quality not in {"original", "192", "256", "320"}:
        raise ValueError("Unsupported quality")

    folder = Path(tempfile.mkdtemp(prefix="musiccatcher_"))
    source = folder / "source.mp3"
    output = folder / "output.mp3"

    try:
        with requests.get(
            DEMO_URL,
            stream=True,
            timeout=(10, 30),
            allow_redirects=False,
        ) as response:

            if response.status_code != 200:
                raise RuntimeError("Audio source unavailable")

            size = 0
            with source.open("wb") as file:
                for chunk in response.iter_content(65536):
                    size += len(chunk)

                    if size > MAX_BYTES:
                        raise RuntimeError("Audio file too large")

                    file.write(chunk)

        if quality == "original":
            return folder, source

        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v", "error",
                "-y",
                "-i", str(source),
                "-vn",
                "-c:a", "libmp3lame",
                "-b:a", f"{quality}k",
                str(output)
            ],
            check=True,
            timeout=120,
            capture_output=True
        )

        return folder, output

    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise

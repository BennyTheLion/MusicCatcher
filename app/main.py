import asyncio
import os
import tempfile
import json
import shutil
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.staticfiles import StaticFiles
from app.services.recognition import recognize

app = FastAPI(title='MusicCatcher POC v0.2')

DEBUG_MODE = os.getenv("DEBUG_MODE", "false").lower() == "true"
DEBUG_DIR = Path(__file__).resolve().parent.parent / 'debug_recordings'


@app.post('/api/recognize')
async def identify(audio: UploadFile = File(...)):
    try:
        data = await audio.read(8 * 1024 * 1024 + 1)

        if not data or len(data) > 8 * 1024 * 1024:
            raise HTTPException(400, 'Invalid audio size')

        print('\n========== RECOGNITION START ==========')
        print(f'Filename: {audio.filename}')
        print(f'Content type: {audio.content_type}')
        print(f'Received bytes: {len(data)}')

        debug_folder = None

        if DEBUG_MODE:
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
            debug_folder = DEBUG_DIR / timestamp
            debug_folder.mkdir(parents=True, exist_ok=True)

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'input.audio'
            target = Path(folder) / 'sample.wav'

            source.write_bytes(data)

            if debug_folder:
                mime = (audio.content_type or '').split(';')[0]
                extension = {
                    'audio/webm': '.webm',
                    'audio/ogg': '.ogg',
                    'audio/mp4': '.m4a',
                    'audio/wav': '.wav'
                }.get(mime, '.audio')

                shutil.copy2(
                    source,
                    debug_folder / f'recording_original{extension}'
                )

            proc = await asyncio.create_subprocess_exec(
                'ffmpeg',
                '-nostdin',
                '-v', 'error',
                '-i', str(source),
                '-t', '15',
                '-vn',
                '-ac', '1',
                '-ar', '44100',
                '-c:a', 'pcm_s16le',
                str(target),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE
            )

            try:
                _, err = await asyncio.wait_for(
                    proc.communicate(), 20
                )
            except asyncio.TimeoutError:
                proc.kill()
                await proc.communicate()
                raise HTTPException(504, 'Audio conversion timed out')

            if proc.returncode:
                print(f'FFmpeg error: {err.decode(errors="replace")}')
                raise HTTPException(400, 'Unsupported or invalid audio')

            print(f'Converted WAV bytes: {target.stat().st_size}')

            if debug_folder:
                shutil.copy2(
                    target,
                    debug_folder / 'recording_converted.wav'
                )
                print(f'Debug folder: {debug_folder}')

            result = await recognize(target)

            print(f'Recognition result: {result}')

            if debug_folder:
                (debug_folder / 'result.json').write_text(
                    json.dumps(result, indent=2, ensure_ascii=False),
                    encoding='utf-8'
                )

            print('========== RECOGNITION END ==========\n')

            return result

    except HTTPException:
        raise

    except asyncio.TimeoutError:
        raise HTTPException(504, 'Recognition timed out')

    except Exception as exc:
        print(f'Recognition error: {exc!r}')
        raise HTTPException(502, 'Recognition failed; check server console')

    finally:
        await audio.close()


import shutil
from typing import Literal

from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.services.downloader import prepare_demo_mp3


@app.get("/api/download/demo")
def download_demo(
    quality: Literal["original", "192", "256", "320"] = "original"
):
    try:
        folder, path = prepare_demo_mp3(quality)

        return FileResponse(
            path,
            media_type="audio/mpeg",
            filename="SoundHelix - Song 1.mp3",
            background=BackgroundTask(
                shutil.rmtree,
                folder,
                ignore_errors=True
            )
        )

    except Exception as exc:
        print(f"Download error: {exc}")
        raise HTTPException(502, "Audio download failed")


from fastapi import Query
from app.services.search import find_sources


@app.get("/api/search")
def search_music(
    artist: str = Query(min_length=1, max_length=200),
    title: str = Query(min_length=1, max_length=200)
):
    try:
        return find_sources(artist, title)
    except Exception:
        raise HTTPException(502, "Music search unavailable")


app.mount(
    '/',
    StaticFiles(
        directory=Path(__file__).parent / 'static',
        html=True
    ),
    name='web'
)



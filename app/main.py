import asyncio
import os
import tempfile
import json
import shutil
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from app.services.recognition import recognize

app = FastAPI(title='MusicCatcher v0.9.5')

DEBUG_MODE = os.getenv("DEBUG_MODE", "false").lower() == "true"
DEBUG_DIR = Path(__file__).resolve().parent.parent / 'debug_recordings'


@app.post('/api/recognize')
async def identify(audio: UploadFile = File(...), budget_seconds: int = Query(default=10, ge=1, le=10)):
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

            deadline = asyncio.get_running_loop().time() + budget_seconds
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
                    proc.communicate(), max(0.01, deadline - asyncio.get_running_loop().time())
                )
            except (asyncio.TimeoutError, asyncio.CancelledError):
                if proc.returncode is None:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                await proc.communicate()
                raise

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

            result = await asyncio.wait_for(recognize(target), max(0.01, deadline - asyncio.get_running_loop().time()))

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



import base64
import hmac

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool
from app.services import user_library as ul

AUTH_USER = os.getenv("MUSICCATCHER_USER", "")
AUTH_PASSWORD = os.getenv("MUSICCATCHER_PASSWORD", "")

AUTH_REQUIRED = (
    os.getenv("MUSICCATCHER_REQUIRE_AUTH", "false").lower()
    == "true"
)

if AUTH_REQUIRED and not (AUTH_USER and AUTH_PASSWORD):
    raise RuntimeError("Authentication credentials are required")

if bool(AUTH_USER) != bool(AUTH_PASSWORD):
    raise RuntimeError("Incomplete authentication configuration")


@app.middleware("http")
async def authenticate(request: Request, call_next):

    if request.url.path == "/api/library/import":
        if request.headers.get("X-MusicCatcher-Import") != "1":
            return JSONResponse(status_code=400, content={"detail": "Import request header required"})
        length = request.headers.get("content-length", "")
        if not length.isdigit() or int(length) > library.MAX_BYTES + 1024 * 1024:
            return JSONResponse(status_code=413, content={"detail": "Import size limit exceeded"})

    if request.url.path.startswith("/api/relay/"):
        if ul.enabled():
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        if request.method in {"GET", "HEAD"}:
            return await call_next(request)

    if request.url.path == "/api/health":
        return await call_next(request)

    if not AUTH_USER or not AUTH_PASSWORD:
        if ul.enabled():
            return JSONResponse(status_code=503, content={"detail": "Authentication configuration required"})
        return await call_next(request)

    authorization = request.headers.get("Authorization", "")

    try:
        scheme, encoded = authorization.split(" ", 1)

        if scheme.lower() == "basic":
            decoded = base64.b64decode(
                encoded, validate=True
            ).decode("utf-8")

            username, password = decoded.split(":", 1)

            valid_user = hmac.compare_digest(
                username.encode(), AUTH_USER.encode()
            )

            valid_password = hmac.compare_digest(
                password.encode(), AUTH_PASSWORD.encode()
            )

            if valid_user and valid_password:
                return await account_access(request, call_next)

    except (ValueError, UnicodeError):
        pass

    return JSONResponse(
        status_code=401,
        content={"detail": "Authentication required"},
        headers={
            "WWW-Authenticate": 'Basic realm="MusicCatcher"'
        }
    )


async def account_access(request, call_next):
    if not ul.enabled():
        return await call_next(request)
    path = request.url.path
    # Only these sign-in endpoints, the account page and static help/assets
    # are exempt from the personal session. The Basic gate still applies.
    account_paths = {"/api/accounts/status", "/api/accounts/start",
                     "/api/accounts/verify", "/api/accounts/logout"}
    if path in account_paths or (not path.startswith("/api/") and path not in ("/", "/index.html")):
        return await call_next(request)
    from app.services import accounts
    from app.account_routes import SESSION_COOKIE
    try:
        user = await run_in_threadpool(accounts.current_user, request.cookies.get(SESSION_COOKIE))
    except Exception as exc:
        print("Session check failed:", type(exc).__name__, flush=True)
        return JSONResponse(status_code=503, content={"detail": "Account service unavailable"})
    if not user:
        if path in ("/", "/index.html"):
            return RedirectResponse("/account", status_code=303, headers={"Cache-Control":"no-store"})
        return JSONResponse(status_code=401, content={"detail": "Sign in to your MusicCatcher account"},
                            headers={"Cache-Control":"no-store"})
    if request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get("X-MusicCatcher-App") != "1":
        return JSONResponse(status_code=403, content={"detail": "Application request header required"})
    request.state.musiccatcher_user = user
    with ul.scope(user["user_id"]):
        response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.get("/api/health")
def health():
    return {"status": "ok"}


from pydantic import BaseModel, Field
from app.services import library
from app.services.youtube import discover


def is_loopback(request):
    return bool(request.client and request.client.host in {"127.0.0.1", "::1"})


def telegram_status(request):
    if ul.enabled():
        return "disabled"
    transport = library.telegram_transport
    if not transport.enabled():
        return "disabled"
    if transport.server_mode():
        # Authentication middleware validates credentials on every protected endpoint.
        # Explicit server mode must never fall back to the unauthenticated local policy.
        if not (AUTH_REQUIRED and AUTH_USER and AUTH_PASSWORD):
            return "authentication_required"
        if not transport.server_profile_ready():
            return "setup_required"
        return "ready"
    return "ready" if is_loopback(request) else "local_only"


def telegram_allowed(request):
    return telegram_status(request) == "ready"


def local_save_allowed(request):
    from app.services import local_save
    return not ul.enabled() and not library.telegram_transport.server_mode() and local_save.enabled() and is_loopback(request)


class DownloadRequest(BaseModel):
    bots: list[Literal["deezload", "scdlbot"]] | None = Field(default=None, max_length=2)
    priority: Literal["spotify", "youtube", "automatic"] = "spotify"
    fallback: bool = True
    shazam_id: str | None = Field(default=None, pattern=r'^[0-9]{1,20}$')
    album: str | None = Field(default=None, max_length=200)
    artist: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=200)
    authorized: bool = False


@app.post("/api/jobs", status_code=202)
def start_job(data: DownloadRequest, request: Request):
    if not data.artist.strip() or not data.title.strip():
        raise HTTPException(400, "Artist and title required")
    if data.authorized and (not telegram_allowed(request) or
            request.headers.get("X-MusicCatcher-Share") != "1"):
        raise HTTPException(403, "Authorized Telegram mode required")
    # Legacy local clients omit bots and can use their local upload-bot path.
    # VPS requests must never implicitly route a URL via the server's session.
    if ul.enabled() or library.telegram_transport.server_mode():
        if data.authorized and not data.bots:
            raise HTTPException(400, "Select at least one authorized Telegram bot")
        bots = data.bots if data.authorized else []
        try:
            return {"id": library.submit(data.artist, data.title, data.authorized, data.album, data.shazam_id, bots, data.priority, data.fallback)}
        except OverflowError:
            raise HTTPException(429, "Download queue full")
    try:
        if data.bots is not None:
            return {"id": library.submit(data.artist, data.title, data.authorized, data.album, data.shazam_id, data.bots, data.priority, data.fallback)}
        if data.shazam_id:
            return {"id": library.submit(data.artist, data.title, data.authorized, data.album, data.shazam_id)}
        return {"id": library.submit(data.artist, data.title, data.authorized, data.album) if data.album else library.submit(data.artist, data.title, data.authorized)}
    except OverflowError:
        raise HTTPException(429, "Download queue full")


class AlbumDecision(BaseModel):
    approved: bool

@app.post("/api/jobs/{job_id}/album-decision")
def album_decision(job_id: str, data: AlbumDecision, request: Request):
    if (not telegram_allowed(request) or request.headers.get("X-MusicCatcher-Share") != "1"):
        raise HTTPException(403, "Authorized Telegram mode required")
    if not library.decide_album(job_id, data.approved):
        raise HTTPException(409, "Album approval is no longer pending")
    return {"status": "ok"}

@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    result = library.job_status(job_id)
    if not result:
        raise HTTPException(404, "Download job not found")
    return result


@app.get("/api/mode")
def app_mode(request: Request):
    status = telegram_status(request)
    user = getattr(request.state, "musiccatcher_user", None)
    preferences = None
    if ul.enabled() and user:
        from app.services.preferences import get_preferences
        preferences = get_preferences(user["user_id"])
    return {"telegram": status == "ready", "telegram_status": status,
            "deployment": "server" if library.telegram_transport.server_mode() else "local",
            "local_save": local_save_allowed(request), "version": "0.9.5",
            "account_pilot": ul.enabled(),
            "user": getattr(request.state, "musiccatcher_user", None),
            "cache_ttl_hours": ul.ttl_hours() if ul.enabled() else None,
            "preferences": preferences}


class LocalSaveRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=180)


@app.post("/api/library/{track_id}/save-local")
def save_local_file(track_id: str, data: LocalSaveRequest, request: Request):
    from app.services import local_save
    if not local_save_allowed(request) or request.headers.get("X-MusicCatcher-Save")!="1":
        raise HTTPException(403, "Local Windows save mode required")
    if not library.cached(track_id):
        raise HTTPException(404, "Audio file not found")
    try:
        target = local_save.save(library.root() / f"{track_id}.mp3", local_save.download_dir(), data.filename)
        return {"filename":target.name, "path":str(target)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception:
        raise HTTPException(502, "Local save failed")


@app.api_route("/api/relay/{token}/audio.mp3", methods=["GET", "HEAD"])
def relay_audio(token: str):
    from app.services import relay
    path = relay.resolve(token)
    if not path:
        raise HTTPException(404, "Expired or missing file")
    return FileResponse(path, media_type="audio/mpeg", filename="audio.mp3",
                        headers={"Cache-Control": "private, no-store", "Referrer-Policy":"no-referrer"})


@app.get("/api/library")
def get_library(q: str = Query(default="", max_length=200),
                source: str = Query(default="", max_length=30),
                sort: str = Query(default="recent", max_length=20),
                page: int = Query(default=1, ge=1),
                limit: int | None = Query(default=None, ge=1, le=50)):
    return library.query_library(q, source, sort, page, limit)


def cache_version_matches(info, version, field):
    if not ul.enabled():
        return True
    from urllib.parse import urlsplit, parse_qs
    expected = parse_qs(urlsplit(info.get(field, "")).query).get("v", [""])[0]
    return bool(version and expected and hmac.compare_digest(version.encode(), expected.encode()))


@app.get("/api/library/{track_id}/play")
def play_cached(track_id: str, v: str | None = Query(default=None, max_length=64)):
    info = library.cached(track_id)
    if not info or not cache_version_matches(info, v, "play_url"):
        raise HTTPException(404, "Audio file not found")
    return FileResponse(library.root() / f"{track_id}.mp3", media_type="audio/mpeg",
                        headers={"Cache-Control":"private, no-store"})


@app.delete("/api/library/{track_id}")
def delete_library_track(track_id: str, request: Request):
    # This release is single-user. Remote deletion requires existing HTTP auth.
    local = bool(request.client and request.client.host in {"127.0.0.1", "::1"})
    if request.headers.get("X-MusicCatcher-Library") != "1" or not (local or (AUTH_USER and AUTH_PASSWORD)):
        raise HTTPException(403, "Library deletion requires authorized access")
    try:
        removed = library.delete_cached(track_id)
    except (ValueError, OSError):
        raise HTTPException(409, "Could not remove track; close audio playback and retry")
    if not removed:
        raise HTTPException(404, "Audio file not found")
    return {"deleted":True}


@app.get("/api/library/{track_id}/download")
def download_cached(track_id: str, filename: str | None = Query(default=None, max_length=180),
                    v: str | None = Query(default=None, max_length=64)):
    info = library.cached(track_id)
    if not info or not cache_version_matches(info, v, "url"):
        raise HTTPException(404, "Audio file not found")
    try:
        name = library.download_filename(filename) if filename is not None else library.filename_for(info)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return FileResponse(library.root() / f"{track_id}.mp3",
                        media_type="audio/mpeg", filename=name,
                        headers={"Cache-Control": "private, no-store"})


@app.get("/api/youtube")
def search_youtube(artist: str = Query(min_length=1, max_length=200),
                   title: str = Query(min_length=1, max_length=200)):
    try:
        return discover(artist, title)
    except Exception:
        raise HTTPException(502, "YouTube discovery unavailable")



from fastapi import Form
from app.services.spotify import discover as spotify_discover


@app.get("/api/spotify")
def search_spotify(artist: str = Query(min_length=1, max_length=200),
                   title: str = Query(min_length=1, max_length=200)):
    try:
        return spotify_discover(artist, title)
    except Exception:
        raise HTTPException(502, "Spotify discovery unavailable")


from app.services import telegram_share, telegram_transport

class SpotifyShareRequest(BaseModel):
    artist: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=200)
    track_id: str = Field(min_length=22, max_length=22)
    authorized: bool

@app.post("/api/telegram/share-spotify")
def share_spotify(data: SpotifyShareRequest, request: Request):
    if not telegram_allowed(request):
        raise HTTPException(403, "Authorized Telegram mode required")
    if request.headers.get("X-MusicCatcher-Share") != "1" or not data.authorized:
        raise HTTPException(400, "Confirm authorized audio use before sending")
    try:
        telegram_share.track_url(data.track_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    try:
        matches = spotify_discover(data.artist, data.title)
    except Exception:
        raise HTTPException(502, "Spotify catalog unavailable")
    if not any(x.get("id")==data.track_id for x in matches.get("tracks", [])):
        raise HTTPException(400, "Selected track is not an exact catalog match")
    try:
        return telegram_share.send_catalog_link(data.track_id)
    except Exception as exc:
        print("Telegram sharing failed:", type(exc).__name__, flush=True)
        raise HTTPException(502, "Telegram could not confirm sending. Check the bot chat before retrying.")

@app.post("/api/library/import", status_code=201)
def import_audio(artist: str = Form(min_length=1, max_length=200),
                 title: str = Form(min_length=1, max_length=200),
                 authorized: bool = Form(...), audio: UploadFile = File(...)):
    try:
        if not authorized:
            raise HTTPException(400, "Confirm that you may store this audio file")
        if audio.size is not None and audio.size > library.MAX_BYTES:
            raise HTTPException(413, "Audio file too large")
        return library.import_mp3(audio.file, artist, title)
    except FileExistsError as exc:
        raise HTTPException(409, str(exc))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    finally:
        audio.file.close()


# Account pilot is opt-in and keeps Basic authentication on ALL existing routes.
if os.getenv("ACCOUNT_PILOT_ENABLED") == "true":
    if not (AUTH_REQUIRED and AUTH_USER and AUTH_PASSWORD):
        raise RuntimeError("Account pilot requires the existing Basic-auth gate")
    from app.services import accounts
    from app.account_routes import router as account_router

    import threading
    ul.default_ttl_hours()
    if DEBUG_MODE:
        raise RuntimeError("Debug recordings are not permitted in multi-user mode")
    cleanup_stop = threading.Event()

    @app.on_event("startup")
    def initialize_account_pilot():
        accounts.initialize()
        cleanup_stop.clear()
        threading.Thread(target=library.cleanup_loop, args=(cleanup_stop,), daemon=True,
                         name="private-cache-cleanup").start()

    @app.on_event("shutdown")
    def stop_cache_cleanup():
        cleanup_stop.set()

    app.include_router(account_router)
    from app.admin_routes import router as admin_router
    app.include_router(admin_router)
    from app.preferences_routes import router as preferences_router
    app.include_router(preferences_router)


app.mount(
    '/',
    StaticFiles(
        directory=Path(__file__).parent / 'static',
        html=True
    ),
    name='web'
)



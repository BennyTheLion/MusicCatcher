"""Bounded, single-worker downloads of files returned by trusted providers.

No client-supplied URLs. HTTPS redirects are bounded and every connection is
pinned to a verified public IP, while normal certificate checks remain active.
"""
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import uuid
from contextvars import copy_context
from app.services import user_library as ul
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit

from app.services.search import find_sources, normalize
from app.services import telegram_transport

ROOT = Path(os.getenv("MUSICCATCHER_LIBRARY_DIR", str(Path(__file__).resolve().parents[2] / "music_library")))
MAX_BYTES = int(os.getenv("MUSICCATCHER_MAX_AUDIO_BYTES", str(350 * 1024**2)))
MAX_LIBRARY = int(os.getenv("MUSICCATCHER_MAX_LIBRARY_BYTES", str(2 * 1024**3)))
MAX_ACTIVE = 6
POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="music-download")
LOCK = threading.RLock()
JOBS = {}
TERMINAL = {"ready", "no_match", "failed"}


def root():
    return ul.storage_root(ROOT)


def owner():
    return ul.owner()


def owns(job):
    return job.get("_owner") == owner()


def occupied_bytes():
    # Global limit covers all accounts AND the untouched legacy store.
    return sum(p.stat().st_size for p in ROOT.rglob("*.mp3") if p.is_file()
               and valid_key(p.stem))


def quota_check(size):
    if occupied_bytes() + size > MAX_LIBRARY:
        raise ValueError("Server storage limit reached")


def cleanup_expired(now=None):
    """Only clean the private cache. Never touch legacy library or live temp files."""
    now = time.time() if now is None else now
    with LOCK:
        base = ROOT / "users"
        for folder in base.iterdir() if base.exists() else ():
            if not folder.is_dir() or folder.is_symlink() or not folder.name.isdecimal():
                continue
            for path in folder.glob("*.json"):
                if not valid_key(path.stem):
                    continue
                try:
                    info = json.loads(path.read_text(encoding="utf-8"))
                    if float(info["expires_at"]) > now:
                        continue
                except (OSError, ValueError, KeyError, TypeError):
                    # Unrecognized cache files are not usable; don't delete
                    # recent writes or unknown files automatically.
                    continue
                try:
                    (folder / (path.stem + ".mp3")).unlink(missing_ok=True)
                    path.unlink(missing_ok=True)
                except OSError:
                    continue
            for audio in folder.glob("*.mp3"):
                try:
                    if valid_key(audio.stem) and not (folder / f"{audio.stem}.json").exists() and audio.stat().st_mtime < now-3600:
                        audio.unlink(missing_ok=True)
                except OSError:
                    continue


def cleanup_loop(stop):
    while not stop.is_set():
        try:
            cleanup_expired()
        except Exception as exc:
            print("Cache cleanup failed:", type(exc).__name__, flush=True)
        stop.wait(60)


def prepare_info(info):
    return ul.finalize(info)


def record_info(info):
    ul.record(info)


def key_for(artist, title, album=None):
    identity = [normalize(artist), normalize(title)]
    if album:
        identity.append(normalize(album))
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


def valid_key(key):
    return bool(re.fullmatch(r"[a-f0-9]{64}", key))


def cached(key):
    if not valid_key(key):
        return None
    try:
        info = json.loads((root() / f"{key}.json").read_text(encoding="utf-8"))
        path = root() / f"{key}.mp3"
        if owner() is not None and float(info["expires_at"]) <= time.time():
            return None
        if path.is_file() and path.stat().st_size == info["size"] and info["size"] > 0:
            return info
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def list_library():
    if owner() is not None:
        items = []
        for entry in ul.history():
            live = cached(entry["id"])
            items.append(live or dict(entry, available=False, url=None, play_url=None))
        return sorted(items, key=lambda x: x.get("created", 0), reverse=True)
    if not root().exists():
        return []
    items = []
    for path in root().glob("*.json"):
        item = cached(path.stem)
        if item:
            items.append(item)
    return sorted(items, key=lambda x: x.get("created", 0), reverse=True)


def library_source(info):
    provider = str(info.get("provider", "")).casefold()
    if "spotify" in provider or "deezload" in provider:
        return "Spotify"
    if "youtube" in provider or "scdlbot" in provider:
        return "YouTube"
    if "jamendo" in provider:
        return "Jamendo"
    if "audius" in provider:
        return "Audius"
    return "Other"


def safe_source_url(value):
    if isinstance(value, str) and re.fullmatch(
        r"https://(?:open\.spotify\.com/track/[A-Za-z0-9]{22}|www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11})", value
    ):
        return value
    return None


def query_library(q="", source="", sort="recent", page=1, limit=None):
    with LOCK:
        items = [dict(item, source=library_source(item),
                      source_url=safe_source_url(item.get("source_url")))
                 for item in list_library()]
    total = len(items)
    artist_count = len({str(item.get("artist", "")).strip().casefold()
                        for item in items if str(item.get("artist", "")).strip()})
    total_bytes = sum(item["size"] for item in items if item.get("available", True))
    search = q.casefold().strip().split()
    items = [item for item in items if
             (not source or item["source"] == source) and
             all(word in (str(item.get("artist","")) + " " +
                          str(item.get("title",""))).casefold() for word in search)]
    if sort == "title":
        items.sort(key=lambda x: str(x.get("title","")).casefold())
    elif sort == "artist":
        items.sort(key=lambda x: (str(x.get("artist","")).casefold(), str(x.get("title","")).casefold()))
    elif sort == "size":
        items.sort(key=lambda x: x.get("size",0), reverse=True)
    count = len(items)
    pages = max(1, (count + limit - 1) // limit) if limit else 1
    page = min(max(1,page),pages)
    if limit:
        items = items[(page-1)*limit:page*limit]
    return {"tracks":items,"total":total,"filtered_total":count,"page":page,"pages":pages,"limit":limit,
            "artist_count":artist_count,"total_bytes":total_bytes}


def delete_cached(key):
    with LOCK:
        if not valid_key(key):
            return False
        if owner() is not None:
            if any(owns(job) and job.get("key") == key and job.get("state") not in TERMINAL for job in JOBS.values()):
                raise ValueError("Track is currently being processed")
            (root() / f"{key}.mp3").unlink(missing_ok=True)
            (root() / f"{key}.json").unlink(missing_ok=True)
            return ul.remove_history(key)
        if not cached(key):
            return False
        if any(owns(job) and job.get("key") == key and job.get("state") not in TERMINAL for job in JOBS.values()):
            raise ValueError("Track is currently being processed")
        # Move the metadata first, then audio; restore on failure.
        folder = Path(tempfile.mkdtemp(prefix=".deleted-",dir=root()))
        meta = root() / f"{key}.json"
        audio = root() / f"{key}.mp3"
        try:
            os.replace(meta, folder / meta.name)
            try:
                os.replace(audio, folder / audio.name)
            except OSError:
                os.replace(folder / meta.name, meta)
                raise
        except OSError:
            # Retain any recovery files if restoring failed.
            if not any(folder.iterdir()):
                folder.rmdir()
            raise
        shutil.rmtree(folder)
        return True


def filename_for(info):
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", f"{info['artist']} - {info['title']}").strip(" .")
    stem = stem[:176]
    while len((stem + ".mp3").encode("utf-8")) > 240:
        stem = stem[:-1]
    stem = stem.rstrip(" .") or "track"
    name = stem + ".mp3"
    try:
        return download_filename(name)
    except ValueError:
        return "track.mp3"


def download_filename(value):
    """Validate a user-selected filename, never use it as a storage path."""
    name = value.strip()
    if not name.lower().endswith(".mp3"):
        name += ".mp3"
    stem = name[:-4]
    reserved = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    reserved.update(f"{prefix}{i}" for prefix in ("COM", "LPT") for i in "123456789¹²³")
    if (not stem.strip(" .") or stem.endswith((" ", ".")) or
            re.search(r'[\\/:*?"<>|\x00-\x1f\x7f]', name) or
            stem.split(".")[0].rstrip().upper() in reserved or
            len(name) > 180 or len(name.encode("utf-8")) > 240):
        raise ValueError("Enter a valid MP3 filename (up to 180 characters)")
    return name


def set_job(job_id, **updates):
    with LOCK:
        JOBS[job_id].update(updates)
        if "state" in updates:
            print("[DOWNLOAD]", "State:", updates["state"], "Provider:", JOBS[job_id].get("provider"), "Message:", updates.get("message", ""), flush=True)


def job_status(job_id):
    with LOCK:
        data = JOBS.get(job_id)
        return {k: v for k, v in data.items() if k != "_owner"} if data and owns(data) else None


def submit(artist, title, authorized=False, album=None, shazam_id=None, bots=None, priority='spotify', fallback=True):
    artist, title = artist.strip(), title.strip()
    key = key_for(artist, title, album)
    with LOCK:
        # Reuse only active jobs. A failed or no-match job may be retried.
        for jid, job in JOBS.items():
            if owns(job) and job["key"] == key and job["state"] not in TERMINAL:
                return jid
        if sum(j["state"] not in TERMINAL for j in JOBS.values()) >= MAX_ACTIVE:
            raise OverflowError("Download queue full")
        for jid in list(JOBS):
            if len(JOBS) < 128:
                break
            if JOBS[jid]["state"] in TERMINAL:
                del JOBS[jid]
        jid = uuid.uuid4().hex
        JOBS[jid] = {"_owner": owner(), "id": jid, "key": key, "artist": artist, "title": title, "state": "queued", "bytes": 0, "total": None}
        print("[DOWNLOAD] Artist:", artist, "| Title:", title, "| DeezLoad enabled:", authorized, flush=True)
        POOL.submit(copy_context().run, run_job, jid, artist, title, key, authorized, album, shazam_id, bots, priority, fallback)
        return jid


def initial_url(source):
    """Accept only provider-specific URLs produced by exact-match search."""
    provider = source.get("provider")
    url = source.get("url", "")
    p = urlsplit(url)
    if provider == "Audius" and p.scheme == "https" and p.netloc == "api.audius.co" and re.fullmatch(r"/v1/tracks/[A-Za-z0-9]+/download", p.path) and not p.query and not p.fragment:
        return url
    if provider == "Jamendo" and p.scheme == "https" and p.hostname and (p.hostname == "jamendo.com" or p.hostname.endswith(".jamendo.com")) and not p.username and not p.password and p.port in (None, 443):
        return url
    if provider == "Direct Audio" and url == "/api/download/demo?quality=original":
        return "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-1.mp3"
    raise ValueError("Unsupported download source")


def public_addresses(host):
    infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if not addresses or any(not ipaddress.ip_address(addr).is_global or ipaddress.ip_address(addr).is_multicast for addr in addresses):
        raise ValueError("Non-public download destination")
    return addresses


def open_response(url):
    p = urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.port not in (None, 443) or "\\" in url:
        raise ValueError("Unsafe download destination")
    addresses = public_addresses(p.hostname)
    conn = http.client.HTTPSConnection(p.hostname, 443, timeout=25)

    def pinned_connection(address, timeout, source_address=None):
        last = None
        for ip in addresses:
            try:
                return socket.create_connection((ip, 443), timeout, source_address)
            except OSError as exc:
                last = exc
        raise last or OSError("Connection unavailable")

    conn._create_connection = pinned_connection
    try:
        target = p.path or "/"
        if p.query:
            target += "?" + p.query
        conn.request("GET", target, headers={"User-Agent": "MusicCatcher/0.5", "Accept": "audio/*, application/octet-stream, */*"})
        return conn, conn.getresponse()
    except Exception:
        conn.close()
        raise


def transfer(url, dest, job_id):
    deadline = time.monotonic() + 240
    for _ in range(6):
        if time.monotonic() > deadline:
            raise TimeoutError("Download timed out")
        conn, response = open_response(url)
        try:
            if response.status in {301, 302, 303, 307, 308}:
                location = response.getheader("Location")
                if not location:
                    raise RuntimeError("Invalid redirect")
                url = urljoin(url, location)
                continue
            if response.status != 200:
                raise RuntimeError("Provider download unavailable")
            total = response.getheader("Content-Length")
            total = int(total) if total and total.isdigit() else None
            if total is not None and not 0 < total <= MAX_BYTES:
                raise ValueError("Audio file too large or empty")
            length = 0
            set_job(job_id, state="downloading", bytes=0, total=total)
            with dest.open("wb") as f:
                while True:
                    if time.monotonic() > deadline:
                        raise TimeoutError("Download timed out")
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    length += len(chunk)
                    if length > MAX_BYTES:
                        raise ValueError("Audio file too large")
                    f.write(chunk)
                    set_job(job_id, bytes=length)
            if not length or (total is not None and length != total):
                raise RuntimeError("Incomplete download")
            return
        finally:
            response.close()
            conn.close()
    raise RuntimeError("Too many redirects")


def probe(path, force_mp3=False):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", * (["-f", "mp3"] if force_mp3 else []), "-show_entries", "stream=codec_type,codec_name,channels,sample_rate,bit_rate:format=duration,bit_rate,format_name", "-of", "json", str(path)],
        capture_output=True, check=True, timeout=30)
    data = json.loads(result.stdout)
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not audio or not float(data.get("format", {}).get("duration", 0)) > 0:
        raise ValueError("Invalid audio")
    return audio, data["format"]


def _publish_catalog_file(jid, path, key, artist, title, provider, delivery, converted):
    audio, fmt = probe(path)
    if audio.get("codec_name") != "mp3" or fmt.get("format_name") != "mp3":
        raise ValueError("Expected MP3 audio")
    size = path.stat().st_size
    if not 0 < size <= MAX_BYTES:
        raise ValueError("Audio size invalid")
    info = {"id": key, "artist": artist, "title": title, "provider": provider,
            "delivery": delivery, "size": size, "duration": float(fmt["duration"]),
            "bitrate": int(audio.get("bit_rate") or fmt.get("bit_rate") or 0),
            "sample_rate": int(audio.get("sample_rate") or 0), "channels": audio.get("channels"),
            "converted": converted, "created": time.time(), "url": f"/api/library/{key}/download"}
    source_url = safe_source_url((job_status(jid) or {}).get("source_url"))
    if source_url:
        info["source_url"] = source_url
    info = prepare_info(info)
    meta = path.parent / "catalog-info.json"
    meta.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    with LOCK:
        existing = cached(key)
        if existing:
            record_info(existing)
            set_job(jid, state="ready", file=existing, cached=True)
            return
        occupied = sum(p.stat().st_size for p in root().glob("*.mp3") if p.is_file())
        if occupied + size > MAX_LIBRARY:
            raise ValueError("Library storage limit reached")
        quota_check(size)
        os.replace(path, root() / f"{key}.mp3")
        os.replace(meta, root() / f"{key}.json")
        record_info(info)
    set_job(jid, state="ready", file=info, cached=False)


def decide_album(jid, approved):
    with LOCK:
        job = JOBS.get(jid)
        if not job or not owns(job) or job["state"] != "album_confirmation" or "album_approved" in job:
            return False
        job["album_approved"] = bool(approved)
        return True

def wait_album_confirmation(jid, album, candidate):
    set_job(jid, state="album_confirmation", recognized_album=album,
            candidate={"artist": candidate.get("artist"), "title": candidate.get("title"),
                       "album": candidate.get("album"), "url": candidate.get("url")})
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        with LOCK:
            answer = JOBS[jid].get("album_approved")
        if answer is not None:
            return answer
        time.sleep(.25)
    return False

def _catalog_job(jid, artist, title, key, album=None, shazam_id=None, bots=None, priority='spotify', fallback=True):
    if bots is not None:
        from app.services import priority_routing
        return priority_routing.run(jid, artist, title, key, album, shazam_id, bots, priority, fallback)
    from app.services import catalog_flow, deezload, relay
    report = lambda phase: set_job(jid, state=phase)
    report("spotify_search")
    selected = {"deezload"} if bots is None else set(bots)
    if "deezload" not in selected:
        from app.services import bilingual
        spotify_track, needs_confirmation = None, False
        accepted_names = bilingual.aliases(shazam_id, artist, title)
    elif shazam_id or album:
        from app.services import bilingual
        spotify_track, accepted_names, needs_confirmation = bilingual.find(artist, title, album, shazam_id)
    else:
        spotify_track = catalog_flow.spotify_match(artist, title, album)
        accepted_names, needs_confirmation = [(artist, title)], False
    if spotify_track and needs_confirmation:
        if not wait_album_confirmation(jid, album, spotify_track):
            set_job(jid, state="no_match", message="Different album was not approved. No audio downloaded.")
            return True
        print("[DOWNLOAD] Alternate album approved", flush=True)
    video_url = None
    if not spotify_track and bots is None:
        report("youtube_search")
        video_url = catalog_flow.youtube_match(artist, title)
    # DeezLoad rejected YouTube links in live testing; send Spotify only.
    url = spotify_track["url"] if spotify_track else None
    if url:
        with tempfile.TemporaryDirectory(prefix="deezload-", dir=root()) as folder:
            received = Path(folder) / "received.mp3"
            set_job(jid, state="telegram_waiting", provider="DeezLoad", delivery="Telegram", source_url=url)
            try:
                extra = {"aliases": accepted_names} if len(accepted_names) > 1 else {}
                deezload.receive(url, artist, title, received, MAX_BYTES, report,
                                  spotify_track.get("duration_ms") if spotify_track else None, **extra)
            except Exception as exc:
                print("DeezLoad failed:", type(exc).__name__, str(exc) if type(exc) is RuntimeError else "", flush=True)
            else:
                _publish_catalog_file(jid, received, key, artist, title, "DeezLoad", "Telegram", False)
                return True
    if "scdlbot" in selected:
        from app.services import scdlbot
        report("youtube_search")
        if shazam_id and len(accepted_names) == 1:
            from app.services import bilingual
            accepted_names = bilingual.aliases(shazam_id, artist, title)
        candidate = scdlbot.find_video(accepted_names)
        if candidate:
            with tempfile.TemporaryDirectory(prefix="scdlbot-", dir=root()) as folder:
                received = Path(folder) / "received.mp3"
                set_job(jid, state="telegram_waiting", provider="scdlbot", delivery="Telegram", source_url=candidate["url"])
                try:
                    converted = scdlbot.receive(candidate, accepted_names, received, MAX_BYTES, report)
                except Exception as exc:
                    print("scdlbot failed:", type(exc).__name__, str(exc) if isinstance(exc, (RuntimeError, ValueError)) else "", flush=True)
                else:
                    _publish_catalog_file(jid, received, key, artist, title, "scdlbot", "Telegram", converted)
                    return True
    # Explicit setup choices use external bots only for the YouTube route.
    if bots is not None:
        return False
    if spotify_track and not video_url:
        report("youtube_search")
        video_url = catalog_flow.youtube_match(artist, title)
    if video_url:
        with tempfile.TemporaryDirectory(prefix="video-", dir=root()) as folder:
            set_job(jid, state="video_conversion", source_url=video_url, provider="YouTube (authorized)", delivery="Direct")
            try:
                converted = catalog_flow.download_authorized_video(video_url, artist, title, folder, MAX_BYTES)
                audio, fmt = probe(converted)
                if audio.get("codec_name") != "mp3" or fmt.get("format_name") != "mp3":
                    raise ValueError("Invalid converted audio")
            except Exception as exc:
                print("Authorized video fallback failed:", type(exc).__name__, str(exc) if type(exc) is ValueError else "", flush=True)
            else:
                delivery = "Direct"
                try:
                    with relay.publish(converted) as public_url:
                        if public_url:
                            forwarded = Path(folder) / "relay.mp3"
                            report("telegram_waiting")
                            telegram_transport.receive(public_url, converted, forwarded, report=report)
                            if not telegram_transport.verify_received(converted, forwarded):
                                raise ValueError("Relay file mismatch")
                            converted = forwarded
                            delivery = "Telegram"
                except Exception as exc:
                    print("URL Uploader relay failed; preserving verified local file:", type(exc).__name__, flush=True)
                _publish_catalog_file(jid, converted, key, artist, title, "YouTube (authorized)", delivery, True)
                return True
    return False


def run_job(jid, artist, title, key, authorized=False, album=None, shazam_id=None, bots=None, priority='spotify', fallback=True):
    try:
        info = cached(key)
        if info:
            record_info(info)
            set_job(jid, state="ready", file=info, cached=True)
            return
        root().mkdir(parents=True, exist_ok=True)
        occupied = sum(p.stat().st_size for p in root().glob("*.mp3") if p.is_file())
        if occupied >= MAX_LIBRARY or shutil.disk_usage(root()).free < 2 * MAX_BYTES:
            raise RuntimeError("Library storage limit reached")
        if authorized and telegram_transport.enabled() and _catalog_job(jid, artist, title, key, album, shazam_id, bots, priority, fallback):
            return
        set_job(jid, state="searching", provider=None, source_url=None)
        result = find_sources(artist, title)
        candidates = result.get("sources") or []
        if not candidates:
            if result.get("unavailable_providers"):
                set_job(jid, state="no_match", message="No downloadable match; some providers were unavailable.", unavailable_providers=result["unavailable_providers"])
            else:
                set_job(jid, state="no_match", message="No authorized downloadable match found.")
            return
        for source in candidates:
            if normalize(source.get("artist")) != normalize(artist) or normalize(source.get("title")) != normalize(title):
                continue
            try:
                with tempfile.TemporaryDirectory(prefix="incoming-", dir=root()) as folder:
                    raw = Path(folder) / "input.audio"
                    mp3 = Path(folder) / "output.mp3"
                    set_job(jid, provider=source["provider"])
                    url = initial_url(source)
                    delivery = "Direct"
                    if telegram_transport.enabled() and bots is None:
                        # Fetch a trusted reference to verify Telegram did not
                        # return an unrelated or modified recording.
                        if not telegram_transport.public_source(url):
                            raise ValueError("This source cannot be shared with Telegram")
                        set_job(jid, provider=source["provider"], delivery="Telegram")
                        reference = Path(folder) / "reference.audio"
                        transfer(url, reference, jid)
                        audio_check, fmt_check = probe(reference)
                        if audio_check.get("codec_name") != "mp3" or fmt_check.get("format_name") != "mp3":
                            raise ValueError("Telegram mode requires a public MP3 source")
                        set_job(jid, state="telegram_waiting")
                        try:
                            telegram_transport.receive(url, reference, raw,
                                report=lambda phase: set_job(jid, state=phase))
                            if not telegram_transport.verify_received(reference, raw):
                                raise ValueError("Telegram file differs from provider reference")
                            reference.unlink()
                            delivery = "Telegram"
                        except Exception:
                            if not authorized:
                                raise
                            # Already fetched trusted, permitted provider MP3, so
                            # no reason to lose it if Telegram is unavailable.
                            shutil.copyfile(reference, raw)
                            delivery = "Direct"
                    else:
                        transfer(url, raw, jid)
                    audio, fmt = probe(raw)
                    converted = audio["codec_name"] != "mp3" or fmt.get("format_name") != "mp3"
                    if converted:
                        set_job(jid, state="converting")
                        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(raw), "-map", "0:a:0", "-vn", "-c:a", "libmp3lame", "-b:a", "320k", "-fs", str(MAX_BYTES + 1), str(mp3)], check=True, capture_output=True, timeout=240)
                        out_audio, out_fmt = probe(mp3)
                        if abs(float(out_fmt["duration"]) - float(fmt["duration"])) > 1:
                            raise ValueError("Output duration mismatch or size limit")
                        audio, fmt = out_audio, out_fmt
                    else:
                        mp3 = raw
                    size = mp3.stat().st_size
                    if size > MAX_BYTES or occupied + size > MAX_LIBRARY:
                        raise ValueError("Library storage limit reached")
                    info = {
                        "id": key, "artist": artist, "title": title, "provider": source["provider"], "delivery": delivery,
                        "size": size, "duration": float(fmt["duration"]),
                        "bitrate": int(audio.get("bit_rate") or fmt.get("bit_rate") or 0),
                        "sample_rate": int(audio.get("sample_rate") or 0), "channels": audio.get("channels"),
                        "converted": converted, "created": time.time(), "url": f"/api/library/{key}/download"
                    }
                    if album:
                        info["album"] = album
                    if shazam_id:
                        info["track_id"] = shazam_id
                    info = prepare_info(info)
                    meta = Path(folder) / "info.json"
                    meta.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
                    with LOCK:
                        existing = cached(key)
                        if existing:
                            record_info(existing)
                            set_job(jid, state="ready", file=existing, cached=True)
                            return
                        occupied_now = sum(p.stat().st_size for p in root().glob("*.mp3") if p.is_file())
                        if occupied_now + size > MAX_LIBRARY:
                            raise ValueError("Library storage limit reached")
                        quota_check(size)
                        os.replace(mp3, root() / f"{key}.mp3")
                        os.replace(meta, root() / f"{key}.json")
                        record_info(info)
                    set_job(jid, state="ready", file=info, cached=False)
                    return
            except Exception as exc:
                print("Music download provider failed:", source.get("provider"), type(exc).__name__, flush=True)
        set_job(jid, state="failed", message=("Telegram could not return a verified MP3. Check the URL Uploader chat and retry." if telegram_transport.enabled() else "Available sources could not be downloaded or validated. Try again later."))
    except Exception as exc:
        print("Music job failed:", type(exc).__name__, flush=True)
        set_job(jid, state="failed", message="Search or storage unavailable. Check server logs and free space.")


def import_mp3(stream, artist, title):
    """Store a user-provided authorized MP3, preserving its original bytes."""
    artist, title = artist.strip(), title.strip()
    if not artist or not title or len(artist) > 200 or len(title) > 200:
        raise ValueError("Artist and title required")
    key = key_for(artist, title)
    root().mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="import-", dir=root()) as folder:
        raw = Path(folder) / "input.mp3"
        size = 0
        with raw.open("wb") as output:
            while chunk := stream.read(256 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("File exceeds audio limit")
                output.write(chunk)
        if not size:
            raise ValueError("Empty file")
        try:
            audio, fmt = probe(raw, force_mp3=True)
        except Exception as exc:
            raise ValueError("Invalid MP3 file") from exc
        if audio.get("codec_name") != "mp3" or fmt.get("format_name") != "mp3":
            raise ValueError("Import requires an actual MP3 file")
        with LOCK:
            existing = cached(key)
            if existing:
                raise FileExistsError("Track already in library")
            if any(owns(j) and j["key"] == key and j["state"] not in TERMINAL for j in JOBS.values()):
                raise FileExistsError("Track already being processed")
            occupied = sum(p.stat().st_size for p in root().glob("*.mp3") if p.is_file())
            if occupied + size > MAX_LIBRARY:
                raise ValueError("Library storage limit reached")
            info = {"id": key, "artist": artist, "title": title,
                    "provider": "User import", "size": size,
                    "duration": float(fmt["duration"]),
                    "bitrate": int(audio.get("bit_rate") or fmt.get("bit_rate") or 0),
                    "sample_rate": int(audio.get("sample_rate") or 0),
                    "channels": audio.get("channels"), "converted": False,
                    "created": time.time(), "url": f"/api/library/{key}/download"}
            info = prepare_info(info)
            meta = Path(folder) / "info.json"
            meta.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
            quota_check(size)
            os.replace(raw, root() / f"{key}.mp3")
            os.replace(meta, root() / f"{key}.json")
            record_info(info)
        return info

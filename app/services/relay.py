"""Optional short-lived, capability-only HTTPS relay for a single local MP3."""
import os
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.parse import urlsplit
from contextlib import contextmanager

_LOCK = threading.Lock()
_ITEMS = {}
def base():
    value = os.getenv("MUSICCATCHER_PUBLIC_BASE_URL", "").rstrip("/")
    if not value:
        return ""
    p = urlsplit(value)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.query or p.fragment or p.path or p.port not in (None, 443) or p.hostname in ("localhost", "127.0.0.1"):
        raise ValueError("Public relay requires an HTTPS origin")
    return value

@contextmanager
def publish(path):
    origin = base()
    if not origin:
        yield None
        return
    token = secrets.token_urlsafe(32)
    with _LOCK:
        _ITEMS[token] = (Path(path).resolve(), time.monotonic() + 300)
    try:
        yield origin + "/api/relay/" + token + "/audio.mp3"
    finally:
        with _LOCK:
            _ITEMS.pop(token, None)

def resolve(token):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token or ""):
        return None
    with _LOCK:
        item = _ITEMS.get(token)
        if item and item[1] > time.monotonic() and item[0].is_file():
            return item[0]
        _ITEMS.pop(token, None)
    return None

def allowed(url):
    try:
        origin = base()
        if not origin or not url.startswith(origin + "/api/relay/"):
            return False
        match = re.fullmatch(re.escape(origin) + r"/api/relay/([A-Za-z0-9_-]{43})/audio\.mp3", url)
        return bool(match and resolve(match[1]))
    except ValueError:
        return False

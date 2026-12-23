"""Authenticated, private file scope and durable successful-download history."""
from contextvars import ContextVar
import os
import secrets
import time
from contextlib import contextmanager

OWNER = ContextVar("musiccatcher_owner", default=None)


def enabled():
    return os.getenv("ACCOUNT_PILOT_ENABLED") == "true"


def default_ttl_hours():
    hours = int(os.getenv("MUSICCATCHER_CACHE_TTL_HOURS", "24"))
    if not 1 <= hours <= 720:
        raise ValueError("Cache TTL must be between 1 and 720 hours")
    return hours


def ttl_hours():
    default = default_ttl_hours()
    if not enabled():
        return default
    from app.services.admin import cache_ttl_override
    override = cache_ttl_override()
    return default if override is None else override


@contextmanager
def scope(user_id):
    if type(user_id) is not int or user_id <= 0:
        raise ValueError("Invalid account id")
    marker = OWNER.set(user_id)
    try:
        yield
    finally:
        OWNER.reset(marker)


def owner():
    value = OWNER.get()
    if enabled() and value is None:
        raise RuntimeError("Personal library requires an authenticated user")
    return value


def storage_root(base):
    uid = owner()
    return base if uid is None else base / "users" / str(uid)


def finalize(info):
    if owner() is None:
        return info
    hours = ttl_hours()
    version = secrets.token_urlsafe(24)
    return dict(info, expires_at=time.time()+hours*3600, retention_hours=hours,
                available=True, url=f"/api/library/{info['id']}/download?v={version}",
                play_url=f"/api/library/{info['id']}/play?v={version}")


def record(info):
    uid = owner()
    if uid is None:
        return
    from app.services.accounts import connect
    from psycopg.types.json import Jsonb
    # Store metadata, not the MP3. The private URLs are reconstructed from the
    # live cache when listing, and never returned after expiry.
    history = {k: v for k, v in info.items() if k not in ("url", "play_url", "available")}
    with connect() as db:
        db.execute("""INSERT INTO mc_accounts.tracks(user_id,track_key,metadata)
                      VALUES (%s,%s,%s) ON CONFLICT(user_id,track_key)
                      DO UPDATE SET metadata=EXCLUDED.metadata""",
                   (uid, info["id"], Jsonb(history)))


def history():
    uid = owner()
    from app.services.accounts import connect
    with connect() as db:
        rows = db.execute("SELECT metadata FROM mc_accounts.tracks WHERE user_id=%s", (uid,)).fetchall()
    return [row["metadata"] for row in rows]


def remove_history(key):
    uid = owner()
    from app.services.accounts import connect
    with connect() as db:
        return db.execute("DELETE FROM mc_accounts.tracks WHERE user_id=%s AND track_key=%s",
                          (uid, key)).rowcount == 1

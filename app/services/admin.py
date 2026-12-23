"""Administration data and durable cache policy. No audio or credential access."""
import re
import stat
from pathlib import Path

from app.services import accounts


def cache_ttl_override():
    with accounts.connect() as db:
        row = db.execute("SELECT cache_ttl_hours FROM mc_accounts.admin_settings WHERE singleton").fetchone()
    return row["cache_ttl_hours"] if row else None


def set_cache_ttl(hours, admin_id):
    if type(hours) is not int or not 1 <= hours <= 720:
        raise ValueError("Cache TTL must be between 1 and 720 hours")
    with accounts.connect() as db:
        # Check again inside the mutation transaction, including concurrent revocation.
        actor = db.execute("SELECT is_admin FROM mc_accounts.users WHERE id=%s FOR SHARE",
                           (admin_id,)).fetchone()
        if not actor or not actor["is_admin"]:
            raise PermissionError("Administrator access required")
        row = db.execute("""
            INSERT INTO mc_accounts.admin_settings(singleton,cache_ttl_hours,updated_by)
            VALUES(true,%s,%s)
            ON CONFLICT(singleton) DO UPDATE SET cache_ttl_hours=EXCLUDED.cache_ttl_hours,
                updated_at=now(),updated_by=EXCLUDED.updated_by
            RETURNING cache_ttl_hours,updated_at,updated_by
        """, (hours, admin_id)).fetchone()
    return dict(row)


def storage_usage(root):
    """Count actual private MP3 bytes, including files awaiting cleanup."""
    base = Path(root) / "users"
    usage = {}
    if not base.is_dir() or base.is_symlink():
        return usage
    for folder in base.iterdir():
        if not re.fullmatch(r"[1-9][0-9]{0,18}", folder.name) or folder.is_symlink() or not folder.is_dir():
            continue
        files = size = 0
        try:
            for path in folder.glob("*.mp3"):
                if not re.fullmatch(r"[a-f0-9]{64}", path.stem):
                    continue
                try:
                    info = path.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue  # concurrent expiry cleanup
                if stat.S_ISREG(info.st_mode):
                    files += 1
                    size += info.st_size
        except FileNotFoundError:
            continue
        usage[int(folder.name)] = {"files":files, "bytes":size}
    return usage


def dashboard(page, limit):
    from app.services import library, user_library
    with accounts.connect() as db:
        summary = db.execute("""
            SELECT (SELECT count(*) FROM mc_accounts.users) AS users,
                   (SELECT count(*) FROM mc_accounts.tracks) AS history_tracks,
                   (SELECT count(DISTINCT user_id) FROM mc_accounts.sessions
                     WHERE expires_at>now()) AS signed_in_users
        """).fetchone()
        rows = db.execute("""
            SELECT u.id,u.created_at,u.is_admin,
                   COALESCE(i.telegram_name,i.email_name,'Account '||u.id::text) AS display_name,
                   COALESCE(i.methods,ARRAY[]::text[]) AS methods,
                   (SELECT count(*) FROM mc_accounts.tracks t WHERE t.user_id=u.id) AS history_tracks,
                   EXISTS(SELECT 1 FROM mc_accounts.sessions s WHERE s.user_id=u.id AND s.expires_at>now()) AS signed_in
            FROM mc_accounts.users u
            LEFT JOIN LATERAL (
              SELECT max(display_name) FILTER(WHERE method='telegram') AS telegram_name,
                     max(display_name) FILTER(WHERE method='email') AS email_name,
                     array_agg(method ORDER BY method) AS methods
              FROM mc_accounts.identities WHERE user_id=u.id
            ) i ON true
            ORDER BY u.id DESC LIMIT %s OFFSET %s
        """,(limit,(page-1)*limit)).fetchall()
        setting = db.execute("SELECT cache_ttl_hours,updated_at,updated_by FROM mc_accounts.admin_settings WHERE singleton").fetchone()
    usage = storage_usage(library.ROOT)
    for row in rows:
        row.update(usage.get(row["id"], {"files":0,"bytes":0}))
    return {
        "summary": {**summary, "files":sum(x["files"] for x in usage.values()),
                    "bytes":sum(x["bytes"] for x in usage.values())},
        "users":rows, "page":page, "limit":limit,
        "settings": {
            "cache_ttl_hours":setting["cache_ttl_hours"] if setting else user_library.default_ttl_hours(),
            "source":"database" if setting else "environment",
            "updated_at":setting["updated_at"] if setting else None,
            "updated_by":setting["updated_by"] if setting else None,
        },
        "services":{"postgresql":"connected",
                    "telegram":"configured" if accounts.telegram_ready() else "not configured",
                    "smtp":"configured" if accounts.email_ready() else "not configured"},
    }

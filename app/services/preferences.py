"""Private, durable download preferences. No client-selected account ID."""
from app.services import accounts

DEFAULTS = {"auto_download": True, "download_delay": 5, "filename_format": "artist_title"}


def get_preferences(user_id):
    with accounts.connect() as db:
        row = db.execute("""
            SELECT auto_download,download_delay,filename_format
            FROM mc_accounts.user_preferences WHERE user_id=%s
        """, (user_id,)).fetchone()
    return dict(row) if row else dict(DEFAULTS)


def update_preferences(user_id, changes):
    if not changes or not set(changes) <= DEFAULTS.keys():
        raise ValueError("Invalid preferences")
    if "auto_download" in changes and type(changes["auto_download"]) is not bool:
        raise ValueError("Invalid automatic download setting")
    if "download_delay" in changes and (type(changes["download_delay"]) is not int or not 3 <= changes["download_delay"] <= 30):
        raise ValueError("Delay must be between 3 and 30 seconds")
    if "filename_format" in changes and changes["filename_format"] not in ("artist_title","title_artist","title"):
        raise ValueError("Invalid filename format")
    with accounts.connect() as db:
        db.execute("INSERT INTO mc_accounts.user_preferences(user_id) VALUES(%s) ON CONFLICT(user_id) DO NOTHING",
                   (user_id,))
        row = db.execute("""
            UPDATE mc_accounts.user_preferences SET
                auto_download=COALESCE(%s,auto_download),
                download_delay=COALESCE(%s,download_delay),
                filename_format=COALESCE(%s,filename_format),
                updated_at=now()
            WHERE user_id=%s RETURNING auto_download,download_delay,filename_format
        """, (changes.get("auto_download"),changes.get("download_delay"),changes.get("filename_format"),user_id)).fetchone()
    return dict(row)

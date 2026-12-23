"""Isolated account pilot. Does NOT authorize access to legacy music APIs."""
import hashlib
import hmac
import os
import re
import secrets
import smtplib
import ssl
from email.message import EmailMessage

CHALLENGE_SECONDS = 600
MAX_ATTEMPTS = 5
SESSION_HOURS = 12
LINK_FRESH_MINUTES = 15
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}")
EMAIL_RE = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}")

SCHEMA = """
CREATE SCHEMA IF NOT EXISTS mc_accounts;
CREATE TABLE IF NOT EXISTS mc_accounts.users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE mc_accounts.users ADD COLUMN IF NOT EXISTS is_admin boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS mc_accounts.identities (
    method text NOT NULL CHECK (method IN ('telegram','email')),
    subject text NOT NULL,
    user_id bigint NOT NULL REFERENCES mc_accounts.users(id),
    display_name text NOT NULL,
    PRIMARY KEY (method,subject)
);
CREATE TABLE IF NOT EXISTS mc_accounts.challenges (
    id text PRIMARY KEY,
    browser_hash text NOT NULL,
    method text NOT NULL CHECK (method IN ('telegram','email')),
    subject text,
    display_name text,
    attempts integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    consumed boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS mc_challenge_created ON mc_accounts.challenges(created_at);
CREATE TABLE IF NOT EXISTS mc_accounts.sessions (
    token_hash text PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES mc_accounts.users(id),
    expires_at timestamptz NOT NULL
);
ALTER TABLE mc_accounts.sessions ADD COLUMN IF NOT EXISTS authenticated_at timestamptz NOT NULL DEFAULT '-infinity';
ALTER TABLE mc_accounts.sessions ALTER COLUMN authenticated_at SET DEFAULT now();
ALTER TABLE mc_accounts.challenges ADD COLUMN IF NOT EXISTS link_session_hash text;
CREATE UNIQUE INDEX IF NOT EXISTS mc_one_identity_per_method ON mc_accounts.identities(user_id,method);
CREATE TABLE IF NOT EXISTS mc_accounts.user_preferences (
    user_id bigint PRIMARY KEY REFERENCES mc_accounts.users(id) ON DELETE CASCADE,
    auto_download boolean NOT NULL DEFAULT true,
    download_delay integer NOT NULL DEFAULT 5 CHECK (download_delay BETWEEN 3 AND 30),
    filename_format text NOT NULL DEFAULT 'artist_title'
        CHECK (filename_format IN ('artist_title','title_artist','title')),
    updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO mc_accounts.user_preferences(user_id)
    SELECT id FROM mc_accounts.users ON CONFLICT(user_id) DO NOTHING;
CREATE TABLE IF NOT EXISTS mc_accounts.tracks (
    user_id bigint NOT NULL REFERENCES mc_accounts.users(id),
    track_key text NOT NULL,
    metadata jsonb NOT NULL,
    PRIMARY KEY (user_id,track_key)
);
CREATE TABLE IF NOT EXISTS mc_accounts.admin_settings (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    cache_ttl_hours integer NOT NULL CHECK (cache_ttl_hours BETWEEN 1 AND 720),
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by bigint REFERENCES mc_accounts.users(id) ON DELETE SET NULL
);
"""


def enabled():
    return os.getenv("ACCOUNT_PILOT_ENABLED") == "true"


def secret():
    key = os.environ.get("ACCOUNT_SECRET", "")
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise RuntimeError("ACCOUNT_SECRET must be 32 random bytes encoded in hex")
    return bytes.fromhex(key)


def connect():
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(host=os.environ["DB_HOST"], port=os.getenv("DB_PORT", "5432"),
                           dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
                           password=os.environ["POSTGRES_PASSWORD"], connect_timeout=5,
                           row_factory=dict_row)


def initialize():
    secret()
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(92841001)")
        db.execute(SCHEMA)


def token():
    return secrets.token_urlsafe(32)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def valid_token(value):
    return isinstance(value, str) and TOKEN_RE.fullmatch(value) is not None


def otp(challenge_id, method, subject):
    msg = f"account-otp-v1:{challenge_id}:{method}:{subject}".encode()
    n = int.from_bytes(hmac.digest(secret(), msg, "sha256")[:8], "big") % 1000000
    return f"{n:06d}"


def normalize_email(value):
    value = value.strip().lower()
    if len(value) > 254 or not EMAIL_RE.fullmatch(value):
        raise ValueError("Invalid email")
    return value


def telegram_ready():
    return bool(re.fullmatch(r"[A-Za-z0-9_]{5,32}", os.getenv("TELEGRAM_BOT_USERNAME", "")))


def email_ready():
    return all(os.getenv(key) for key in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM"))


def send_email(address, code):
    msg = EmailMessage()
    msg["From"] = os.environ["SMTP_FROM"]
    msg["To"] = address
    msg["Subject"] = "MusicCatcher sign-in code"
    msg.set_content(f"Your MusicCatcher sign-in code is {code}. It expires in 10 minutes. Do not share it.")
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=15) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(msg)


class RateLimit(Exception):
    pass


class LinkRejected(Exception):
    pass


def fresh_link_user(db, session_hash, method):
    row = db.execute("""SELECT user_id FROM mc_accounts.sessions
                        WHERE token_hash=%s AND expires_at>now()
                        AND authenticated_at>now()-%s*interval '1 minute' FOR UPDATE""",
                     (session_hash, LINK_FRESH_MINUTES)).fetchone()
    if not row:
        raise LinkRejected("Sign out and sign in again before linking.")
    methods = db.execute("SELECT method FROM mc_accounts.identities WHERE user_id=%s",
                         (row["user_id"],)).fetchall()
    if len(methods) != 1 or methods[0]["method"] == method:
        raise LinkRejected("This account already has that sign-in method.")
    return row["user_id"]


def new_challenge(method, subject=None, *, link_session=None):
    challenge_id, browser = token(), token()
    with connect() as db:
        # Serialize rate limits in this small, Basic-auth protected pilot.
        db.execute("SELECT pg_advisory_xact_lock(92841002)")
        db.execute("SELECT pg_advisory_xact_lock(92841003)")
        db.execute("DELETE FROM mc_accounts.challenges WHERE expires_at < now() - interval '1 day'")
        db.execute("DELETE FROM mc_accounts.sessions WHERE expires_at < now()")
        count = db.execute("SELECT count(*) AS n FROM mc_accounts.challenges WHERE created_at > now() - interval '10 minutes'").fetchone()["n"]
        if count >= 30:
            raise RateLimit()
        if subject:
            count = db.execute("SELECT count(*) AS n FROM mc_accounts.challenges WHERE method=%s AND subject=%s AND created_at > now() - interval '10 minutes'", (method, subject)).fetchone()["n"]
            if count >= 3:
                raise RateLimit()
        link_hash = None
        if link_session is not None:
            if not valid_token(link_session):
                raise LinkRejected("Sign in before linking.")
            link_hash = digest(link_session)
            fresh_link_user(db, link_hash, method)
        db.execute("""INSERT INTO mc_accounts.challenges(id,browser_hash,method,subject,display_name,expires_at,link_session_hash)
                      VALUES (%s,%s,%s,%s,%s,now() + %s * interval '1 second',%s)""",
                   (challenge_id, digest(browser), method, subject, subject, CHALLENGE_SECONDS, link_hash))
    return challenge_id, browser


def cancel(challenge_id):
    with connect() as db:
        db.execute("UPDATE mc_accounts.challenges SET consumed=true WHERE id=%s", (challenge_id,))


def bind_telegram(challenge_id, user_id, display_name):
    if not valid_token(challenge_id) or not isinstance(user_id, int) or user_id <= 0:
        return None
    subject = str(user_id)
    with connect() as db:
        row = db.execute("""SELECT subject FROM mc_accounts.challenges
                            WHERE id=%s AND method='telegram' AND NOT consumed
                            AND expires_at>now() AND attempts<%s FOR UPDATE""",
                         (challenge_id, MAX_ATTEMPTS)).fetchone()
        if not row or row["subject"] not in (None, subject):
            return None
        db.execute("UPDATE mc_accounts.challenges SET subject=%s,display_name=%s WHERE id=%s",
                   (subject, display_name[:180], challenge_id))
    return otp(challenge_id, "telegram", subject)


def verify(challenge_id, browser, code, *, link_session=None):
    if not valid_token(challenge_id) or not valid_token(browser) or not re.fullmatch(r"[0-9]{6}", code):
        return None
    session = token()
    with connect() as db:
        row = db.execute("""SELECT * FROM mc_accounts.challenges
                            WHERE id=%s AND browser_hash=%s AND NOT consumed
                            AND expires_at>now() AND attempts<%s FOR UPDATE""",
                         (challenge_id, digest(browser), MAX_ATTEMPTS)).fetchone()
        if not row:
            return None
        if link_session is not None and not valid_token(link_session):
            return None
        link_hash = digest(link_session) if link_session is not None else None
        if row["link_session_hash"] != link_hash:
            return None
        if not row["subject"] or not hmac.compare_digest(code, otp(challenge_id, row["method"], row["subject"])):
            db.execute("UPDATE mc_accounts.challenges SET attempts=attempts+1 WHERE id=%s", (challenge_id,))
            return None
        # Serialize identity creation to avoid orphan users on concurrent sign-in.
        db.execute("SELECT pg_advisory_xact_lock(92841003)")
        identity = db.execute("SELECT user_id FROM mc_accounts.identities WHERE method=%s AND subject=%s",
                              (row["method"], row["subject"])).fetchone()
        if link_hash:
            user_id = fresh_link_user(db, link_hash, row["method"])
            if identity:
                # Personal data may now exist; never merge existing accounts in
                # this release. A data-aware migration is a separate feature.
                raise LinkRejected("This identity already belongs to another account. Contact support.")
            else:
                db.execute("INSERT INTO mc_accounts.identities(method,subject,user_id,display_name) VALUES (%s,%s,%s,%s)",
                           (row["method"], row["subject"], user_id, row["display_name"] or row["subject"]))
            # Rotate the current session and invalidate other sessions.
            db.execute("DELETE FROM mc_accounts.sessions WHERE user_id=%s", (user_id,))
        elif identity:
            user_id = identity["user_id"]
        else:
            user_id = db.execute("INSERT INTO mc_accounts.users DEFAULT VALUES RETURNING id").fetchone()["id"]
            db.execute("INSERT INTO mc_accounts.user_preferences(user_id) VALUES (%s)", (user_id,))
            db.execute("INSERT INTO mc_accounts.identities(method,subject,user_id,display_name) VALUES (%s,%s,%s,%s)",
                       (row["method"], row["subject"], user_id, row["display_name"] or row["subject"]))
        db.execute("UPDATE mc_accounts.challenges SET consumed=true WHERE id=%s", (challenge_id,))
        db.execute("INSERT INTO mc_accounts.sessions(token_hash,user_id,expires_at) VALUES (%s,%s,now()+%s*interval '1 hour')",
                   (digest(session), user_id, SESSION_HOURS))
    return session


def current_user(session):
    if not valid_token(session):
        return None
    with connect() as db:
        rows = db.execute("""SELECT s.user_id,i.method,i.display_name,u.is_admin,
                             s.authenticated_at>now()-%s*interval '1 minute' AS link_fresh
                             FROM mc_accounts.sessions s
                             JOIN mc_accounts.identities i ON i.user_id=s.user_id
                             JOIN mc_accounts.users u ON u.id=s.user_id
                             WHERE s.token_hash=%s AND s.expires_at>now()
                             ORDER BY CASE WHEN i.method='telegram' THEN 0 ELSE 1 END""",
                          (LINK_FRESH_MINUTES, digest(session))).fetchall()
        if not rows:
            return None
        return {**rows[0], "methods": [r["method"] for r in rows],
                "identities": [{"method": r["method"], "display_name": r["display_name"]} for r in rows]}


def logout(session):
    if valid_token(session):
        with connect() as db:
            db.execute("DELETE FROM mc_accounts.sessions WHERE token_hash=%s", (digest(session),))

"""Opt-in Telegram Web transport for public authorized audio URLs.

Only URLs produced by the trusted provider search are accepted. The normal
Telegram Download menu is used. A byte-for-byte reference from the provider
prevents saving an unrelated attachment from the chat. No Telegram credentials
are exposed to the web UI. VPS enrollment uses a separate private profile.
"""
import hashlib
import os
from pathlib import Path
import re
import shutil
import time
import threading
from contextlib import contextmanager
from urllib.parse import urlsplit

BOT = "https://web.telegram.org/k/#@uploadbot"
MAX_CANDIDATES = 3
PROFILE_LOCK = threading.Lock()

@contextmanager
def profile_access():
    if not PROFILE_LOCK.acquire(blocking=False):
        raise RuntimeError("Telegram browser is currently busy; retry later")
    try:
        yield
    finally:
        PROFILE_LOCK.release()



def enabled():
    return os.getenv("MUSICCATCHER_TELEGRAM_ENABLED", "false").lower() == "true"


def server_mode():
    return os.getenv("MUSICCATCHER_DEPLOYMENT", "local").lower() == "server"


def profile_path():
    if server_mode():
        return Path(os.getenv("MUSICCATCHER_TELEGRAM_PROFILE", "/data/telegram-profile/browser_profile"))
    return Path(os.getenv("LOCALAPPDATA", str(Path.home()/".local/share"))) / "MusicCatcher-Telegram" / "browser_profile"


def enrollment_marker():
    return profile_path().parent / ".enrolled"


def server_profile_ready():
    return profile_path().is_dir() and enrollment_marker().is_file()


def launch_context(playwright):
    profile = profile_path()
    if not profile.is_dir():
        raise RuntimeError("Existing Telegram browser profile is missing")
    if server_mode() and not server_profile_ready():
        raise RuntimeError("VPS Telegram profile must be enrolled first")
    return playwright.chromium.launch_persistent_context(
        str(profile), headless=server_mode(), accept_downloads=True)


def public_source(url):
    """Never send a signed URL, private link, login token or arbitrary URL."""
    from app.services import relay
    if relay.allowed(url):
        return True
    p = urlsplit(url)
    if p.scheme != "https" or p.query or p.fragment or p.username or p.password or p.port not in {None, 443}:
        return False
    return (
        (p.hostname == "www.soundhelix.com" and p.path == "/examples/mp3/SoundHelix-Song-1.mp3")
        or (p.hostname == "api.audius.co" and bool(re.fullmatch(r"/v1/tracks/[A-Za-z0-9]+/download", p.path)))
        or (p.hostname is not None and p.hostname.endswith(".storage.jamendo.com")
            and bool(re.fullmatch(r"/download/track/[0-9]+/(?:mp3|mp32|flac)/?",p.path)))
    )


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def verify_received(reference, received):
    reference, received = Path(reference), Path(received)
    return reference.stat().st_size == received.stat().st_size and digest(reference) == digest(received)


def fresh_ids(ids, baseline, tried):
    return sorted({int(x) for x in ids if str(x).isdigit() and int(x)>baseline and int(x) not in tried})


def receive(url, reference, destination, report=lambda _phase: None):
    if not enabled():
        raise RuntimeError("Telegram transport is disabled")
    if not public_source(url):
        raise ValueError("Source cannot be shared with Telegram")
    # Import lazily so the regular Docker/direct mode needs no Playwright.
    from playwright.sync_api import sync_playwright
    with profile_access(), sync_playwright() as p:
        context = launch_context(p)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(BOT, timeout=30000)
            composer=page.locator('div.input-message-input[role="textbox"]:visible')
            composer.wait_for(timeout=30000)
            if not page.url.endswith("#@uploadbot"):
                raise RuntimeError("Unexpected Telegram chat")
            if composer.count()!=1 or composer.inner_text().strip():
                raise RuntimeError("Telegram composer unavailable or contains a draft")
            # Scope everything to actual conversation bubbles, not sidebar or previews.
            bubbles=page.locator(".bubble[data-mid]:visible")
            bubbles.last.wait_for(timeout=15000)
            def message_ids(locator):
                return locator.evaluate_all("els => els.map(e => e.getAttribute('data-mid'))")
            previous=message_ids(bubbles)
            numeric=[int(x) for x in previous if x and x.isdigit()]
            if not numeric:
                raise RuntimeError("Could not identify current chat history")
            baseline=max(numeric)
            composer.click()
            page.keyboard.insert_text(url)
            page.keyboard.press("Enter")
            report("telegram_waiting")
            # Only fresh inbound audio/file attachments from this bot chat.
            incoming=page.locator(".bubble.is-in[data-mid]:visible").filter(
                has=page.locator("audio-element, .document"))
            tried=set()
            deadline=time.monotonic()+150
            while time.monotonic()<deadline and len(tried)<MAX_CANDIDATES:
                if not page.url.endswith("#@uploadbot"):
                    raise RuntimeError("Telegram chat changed")
                ids=fresh_ids(message_ids(incoming),baseline,tried)
                if not ids:
                    page.wait_for_timeout(500)
                    continue
                mid=ids[0]
                tried.add(mid)
                bubble=incoming.filter(has=page.locator("audio-element, .document")).and_(
                    page.locator(f'.bubble[data-mid="{mid}"]'))
                if bubble.count()!=1:
                    continue
                try:
                    # Verified normal browser context menu, not stream extraction.
                    attachment=bubble.locator("audio-element:visible, .document:visible").first
                    attachment.click(button="right",timeout=5000)
                    menu=page.get_by_role("menuitem",name="Download",exact=True)
                    menu.wait_for(timeout=5000)
                    report("telegram_receiving")
                    with page.expect_download(timeout=120000) as event:
                        menu.click(timeout=5000)
                    download=event.value
                    received=Path(download.path())
                    if not verify_received(reference,received):
                        download.delete()
                        continue
                    shutil.copyfile(received,destination)
                    download.delete()
                    return
                except Exception:
                    page.keyboard.press("Escape")
                    if not page.url.endswith("#@uploadbot"):
                        raise RuntimeError("Telegram chat changed")
                    continue
            raise RuntimeError("No fresh matching Telegram attachment could be verified")
        finally:
            context.close()

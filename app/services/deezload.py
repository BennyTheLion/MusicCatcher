"""Receive a new, user-authorized MP3 Telegram attachment from DeezLoad."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from app.services import telegram_transport as transport, catalog_flow, spotify

def check_mp3(path, artist, title, max_bytes, duration_ms=None, aliases=()):
    path = Path(path)
    if not 0 < path.stat().st_size <= max_bytes:
        raise ValueError("Invalid file size")
    result = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
        "-show_entries", "stream=codec_type,codec_name:format=format_name,duration:format_tags",
        "-of", "json", str(path)], capture_output=True, check=True, timeout=30)
    data = json.loads(result.stdout)
    fmt = data.get("format", {})
    if fmt.get("format_name") != "mp3" or not any(x.get("codec_type") == "audio" and x.get("codec_name") == "mp3" for x in data.get("streams", [])):
        raise ValueError("Not an MP3")
    duration = float(fmt.get("duration", 0))
    if duration <= 0:
        raise ValueError("Empty audio")
    if duration_ms and abs(duration - duration_ms / 1000) > max(3, duration_ms / 1000 * .025):
        raise ValueError("Recording duration mismatch")
    tags = {k.casefold(): v for k,v in fmt.get("tags", {}).items()}
    actual = (spotify.normalize(tags.get("artist")), spotify.normalize_title(tags.get("title")))
    expected = {(spotify.normalize(a), spotify.normalize_title(t)) for a,t in [(artist,title), *aliases]}
    if actual not in expected:
        raise ValueError("MP3 tags do not match the recording")
    return True

def receive(url, artist, title, destination, max_bytes, report, duration_ms=None, aliases=(),
            bot_username=None, attachment_handler=None):
    if not transport.enabled() or not (catalog_flow.spotify_url(url) or catalog_flow.youtube_url(url)):
        raise ValueError("Local Telegram mode and a supported public track URL required")
    from playwright.sync_api import sync_playwright
    username = (bot_username or os.getenv("MUSICCATCHER_DEEZLOAD_BOT", "DeezLoadApp")).lstrip("@")
    if bot_username is not None and (username.lower() != "scdlbot" or not catalog_flow.youtube_url(url)):
        raise ValueError("Unsupported bot or source")
    if not re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
        raise ValueError("Invalid Telegram bot username")
    suffix = "#@" + username.lower()
    profile = Path(os.getenv("LOCALAPPDATA", str(Path.home()/".local/share"))) / "MusicCatcher-Telegram" / "browser_profile"
    if not profile.is_dir():
        raise RuntimeError("Existing Telegram profile not found")
    with transport.profile_access(), sync_playwright() as p:
        context = p.chromium.launch_persistent_context(str(profile), headless=False, accept_downloads=True)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto("https://web.telegram.org/k/" + suffix, timeout=30000)
            composer = page.locator('div.input-message-input[role="textbox"]:visible')
            composer.wait_for(timeout=30000)
            if not page.url.lower().endswith(suffix) or composer.count()!=1 or composer.inner_text().strip():
                raise RuntimeError("Unexpected chat or unsent draft")
            bubbles = page.locator(".bubble[data-mid]:visible")
            bubbles.last.wait_for(timeout=15000)
            def ids(loc):
                return loc.evaluate_all("els=>els.map(e=>e.getAttribute('data-mid'))")
            old = [int(x) for x in ids(bubbles) if str(x).isdigit()]
            if not old:
                raise RuntimeError("Could not verify chat history")
            baseline = max(old)
            outgoing = page.locator(".bubble.is-out[data-mid]:visible").filter(has_text=url)
            composer.click()
            page.keyboard.insert_text(url)
            composer.press("Enter")
            sent = None
            for _ in range(24):
                if not page.url.lower().endswith(suffix):
                    raise RuntimeError("Chat changed")
                fresh = transport.fresh_ids(ids(outgoing), baseline, set())
                if fresh:
                    sent = fresh[-1]
                    break
                page.wait_for_timeout(500)
            if sent is None:
                raise RuntimeError("Could not confirm sent link")
            report("telegram_waiting")
            incoming = page.locator(".bubble.is-in[data-mid]:visible").filter(has=page.locator("audio-element, .document, .audio-title, .audio-details"))
            tried = set()
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline and len(tried) < 3:
                if not page.url.lower().endswith(suffix):
                    raise RuntimeError("Chat changed")
                fresh = transport.fresh_ids(ids(incoming), sent, tried)
                if not fresh:
                    page.wait_for_timeout(500)
                    continue
                mid = fresh[0]
                tried.add(mid)
                print("[DEEZLOAD] New audio message:", mid, flush=True)
                bubble = incoming.and_(page.locator(f'.bubble[data-mid="{mid}"]'))
                if bubble.count() != 1:
                    continue
                try:
                    bubble.locator(".audio-title:visible, audio-element:visible, .document:visible").first.click(button="right", timeout=5000)
                    menu = page.get_by_role("menuitem", name="Download", exact=True)
                    menu.wait_for(timeout=5000)
                    report("telegram_receiving")
                    with page.expect_download(timeout=90000) as event:
                        menu.click(timeout=5000)
                    download = event.value
                    try:
                        received = Path(download.path())
                        if attachment_handler:
                            attachment_handler(received, destination)
                        else:
                            check_mp3(received, artist, title, max_bytes, duration_ms, aliases)
                            shutil.copyfile(received, destination)
                        return
                    finally:
                        download.delete()
                except Exception as exc:
                    print("Rejected bot attachment:", type(exc).__name__, str(exc) if isinstance(exc, ValueError) else "", flush=True)
                    page.keyboard.press("Escape")
            raise RuntimeError("No new matching audio from " + username)
        finally:
            context.close()

"""Explicit local Spotify reference sharing; no automated stream extraction."""
import os
from pathlib import Path
import re
from app.services.telegram_transport import enabled, profile_access



def track_url(track_id):
    if not re.fullmatch(r"[A-Za-z0-9]{22}",track_id):
        raise ValueError("Invalid Spotify track ID")
    return "https://open.spotify.com/track/" + track_id


def send_catalog_link(track_id):
    if not enabled():
        raise RuntimeError("Start MusicCatcher in local Telegram mode")
    url = track_url(track_id)
    from playwright.sync_api import sync_playwright
    profile = Path(os.getenv("LOCALAPPDATA", str(Path.home()/".local/share"))) / "MusicCatcher-Telegram" / "browser_profile"
    if not profile.is_dir():
        raise RuntimeError("Existing Telegram profile not found")
    username = os.getenv("MUSICCATCHER_DEEZLOAD_BOT", "DeezLoadApp").lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_]{5,32}",username):
        raise ValueError("Invalid Telegram bot username")
    suffix = "#@" + username.lower()
    with profile_access(), sync_playwright() as p:
        context=p.chromium.launch_persistent_context(str(profile),headless=False,accept_downloads=True)
        try:
            page=context.pages[0] if context.pages else context.new_page()
            page.goto("https://web.telegram.org/k/#@" + username,timeout=30000)
            composer=page.locator('div.input-message-input[role="textbox"]:visible')
            composer.wait_for(timeout=30000)
            if not page.url.lower().endswith(suffix) or composer.count()!=1:
                raise RuntimeError("Could not verify the target chat")
            if composer.inner_text().strip():
                raise RuntimeError("The chat has an unsent draft")
            # Require a new outgoing bubble with this exact public track link.
            outgoing=page.locator(".bubble.is-out[data-mid]:visible").filter(has_text=url)
            old=set(outgoing.evaluate_all("els=>els.map(e=>e.getAttribute('data-mid'))"))
            composer.click()
            page.keyboard.insert_text(url)
            composer.press("Enter")
            for _ in range(30):
                if not page.url.lower().endswith(suffix):
                    raise RuntimeError("Chat changed; check Telegram")
                ids=set(outgoing.evaluate_all("els=>els.map(e=>e.getAttribute('data-mid'))"))
                if any(x and x not in old for x in ids):
                    return {"status":"sent","url":url}
                page.wait_for_timeout(500)
            raise RuntimeError("Could not confirm sending; check Telegram before retrying")
        finally:
            context.close()

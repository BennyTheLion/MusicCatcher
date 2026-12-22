"""Repeat the verified local URL Uploader test with the authorized SoundHelix demo.

The fixed test source and reference hash prevent selecting an unrelated attachment.
No account credentials or browser profile are imported into the web server.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import time
from save_local import choose_name, copy_unique, notify_saved
from playwright.sync_api import sync_playwright

URL = "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-1.mp3"
BOT = "https://web.telegram.org/k/#@uploadbot"
PATTERN = re.compile(r"SoundHelix\s*[—–-]\s*SoundHelix_Song_1", re.I)


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    base = Path(os.getenv("LOCALAPPDATA", str(Path.home()/".local/share"))) / "MusicCatcher-Telegram"
    folder = base / "downloads"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, default=folder/"20261218_101317.mp3",
                        help="Previously verified original SoundHelix demo MP3")
    args = parser.parse_args()
    if not args.reference.is_file():
        parser.error("The verified reference MP3 is missing")
    expected = digest(args.reference)
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(str(base/"browser_profile"), headless=False, accept_downloads=True)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(BOT)
            composer = page.locator('div.input-message-input[role="textbox"]:visible')
            composer.wait_for(timeout=30000)
            players = page.get_by_text(PATTERN).filter(visible=True)
            players.last.wait_for(timeout=20000)
            def ids():
                return players.evaluate_all("""els => els.map(e=>e.closest('[data-mid]')?.getAttribute('data-mid') || null)""")
            old = ids()
            if not old or not all(x and x.isdigit() for x in old):
                raise RuntimeError("Previous audio could not be identified; open the uploader chat")
            last = max(map(int,old))
            if composer.inner_text().strip():
                raise RuntimeError("Clear the unsent text in the message box")
            composer.click()
            page.keyboard.insert_text(URL)
            page.keyboard.press("Enter")
            print("Link sent; waiting for fresh demo attachment", flush=True)
            deadline = time.monotonic()+120
            audio = None
            while time.monotonic()<deadline:
                for i, mid in enumerate(ids()):
                    if mid and mid.isdigit() and int(mid)>last:
                        audio=players.nth(i)
                        break
                if audio is not None:
                    break
                page.wait_for_timeout(500)
            if audio is None:
                raise RuntimeError("No fresh matching attachment")
            audio.click(button="right")
            menu=page.get_by_role("menuitem",name="Download",exact=True)
            menu.wait_for(timeout=10000)
            with page.expect_download(timeout=120000) as event:
                menu.click()
            download=event.value
            incoming=download.path()
            if incoming.stat().st_size != args.reference.stat().st_size or digest(incoming)!=expected:
                raise RuntimeError("Received file does not match the verified demo")
            filename=choose_name(folder,"SoundHelix_Song_1.mp3")
            if filename is None:
                raise SystemExit("Save cancelled")
            saved=copy_unique(incoming,folder,filename)
            print("FULL AUTOMATION SUCCESS")
            print("Full path:",saved)
            notify_saved(saved)
        finally:
            context.close()


if __name__=="__main__":
    main()

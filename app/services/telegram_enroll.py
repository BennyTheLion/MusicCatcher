"""Private, operator-only one-time enrollment for the VPS Chromium profile.

Run from a terminal inside the container, with Telegram disabled in the app.
No login route, password collection or profile transfer is provided by the web UI.
"""
import getpass
import os
import re
from pathlib import Path
import time
from app.services import telegram_transport as transport


def main():
    if not transport.server_mode() or transport.enabled():
        raise SystemExit("Enrollment requires server mode with Telegram disabled.")
    from playwright.sync_api import sync_playwright
    os.umask(0o077)
    profile = transport.profile_path()
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    marker = transport.enrollment_marker()
    marker.unlink(missing_ok=True)
    screenshot = Path("/tmp/musiccatcher-telegram-qr.png")
    success = False
    try:
        with transport.profile_access(), sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                str(profile), headless=True, accept_downloads=True)
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.goto("https://web.telegram.org/k/#@DeezLoadApp", timeout=60000)
                print("Open Telegram on your phone and use Settings > Devices > Link Desktop Device.")
                print("Fetch the private QR image from /tmp/musiccatcher-telegram-qr.png when available.")
                print("Start the DeezLoad and scdlbot chats on the phone first. Never share the QR or profile.")
                deadline = time.monotonic() + 600
                last_capture = 0
                password_prompted = False
                reopened_bot = False
                while time.monotonic() < deadline:
                    composer = page.locator('div.input-message-input[role="textbox"]:visible')
                    if page.url.lower().endswith("#@deezloadapp") and composer.count() == 1:
                        success = True
                        break
                    if not reopened_bot and page.locator(".chatlist:visible").count() and not page.url.lower().endswith("#@deezloadapp"):
                        reopened_bot = True
                        page.goto("https://web.telegram.org/k/#@DeezLoadApp", timeout=30000)
                    password = page.locator('input[type="password"]:visible')
                    if password.count() == 1 and not password_prompted:
                        password_prompted = True
                        screenshot.unlink(missing_ok=True)
                        password.fill(getpass.getpass("Telegram two-step password (private terminal): "))
                        password.press("Enter")
                    # Only capture the login QR canvas; never take snapshots of conversations.
                    qr = page.locator('.qr-canvas:visible, .qr-container canvas:visible, canvas.qr-canvas:visible')
                    if not qr.count() and page.get_by_text(re.compile(r"log in by qr code|scan.*qr code", re.I)).count():
                        qr = page.locator("canvas:visible")
                    if qr.count() and time.monotonic() - last_capture > 5:
                        qr.first.screenshot(path=str(screenshot), timeout=5000)
                        screenshot.chmod(0o600)
                        print("Private QR image refreshed.", flush=True)
                        last_capture = time.monotonic()
                    page.wait_for_timeout(1000)
            finally:
                context.close()
    finally:
        screenshot.unlink(missing_ok=True)
    if not success:
        raise SystemExit("Enrollment not confirmed. Check the bot is started; if the QR never appeared, the Telegram login UI may have changed.")
    marker.touch(mode=0o600)
    print("Telegram enrollment confirmed. Enable Telegram in .env and recreate the container.")


if __name__ == "__main__":
    main()

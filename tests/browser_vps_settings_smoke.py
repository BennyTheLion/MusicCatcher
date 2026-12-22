"""Real browser settings test with mocked API; no external services or accounts."""
import functools
import http.server
import os
from pathlib import Path
import threading
from playwright.sync_api import sync_playwright, expect

def main():
    static = Path(__file__).resolve().parents[1] / "app/static"
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(static))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            options = {"headless": True}
            if os.getenv("CHROMIUM_PATH"):
                options["executable_path"] = os.environ["CHROMIUM_PATH"]
            browser = p.chromium.launch(**options)
            page = browser.new_page(viewport={"width":390,"height":844})
            mode = {"telegram":False,"telegram_status":"disabled","local_save":False}
            page.route("**/api/mode", lambda route: route.fulfill(json=mode))
            page.route("**/api/library?*", lambda route: route.fulfill(json={
                "tracks":[],"total":0,"filtered_total":0,"artist_count":0,"total_bytes":0,
                "page":1,"pages":1,"limit":20}))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            expect(page.locator("#botSettings")).to_be_visible()
            expect(page.locator("#botPermission")).not_to_be_visible()
            page.locator("#botSettings").click()
            expect(page.locator("#telegramStatus")).to_contain_text("disabled")
            page.locator("#setupScdl").check()
            page.locator('input[name="sourcePriority"][value="youtube"]').check()
            page.locator("#setupFallback").uncheck()
            page.locator("#setupSave").click()
            page.reload()
            page.locator("#botSettings").click()
            expect(page.locator("#setupScdl")).to_be_checked()
            expect(page.locator('input[name="sourcePriority"][value="youtube"]')).to_be_checked()
            expect(page.locator("#setupFallback")).not_to_be_checked()
            page.locator("#setupCancel").click()
            mode.update(telegram=True,telegram_status="ready")
            page.reload()
            expect(page.locator("#botPermission")).to_be_visible()
            expect(page.locator("#authorizedBot")).to_be_enabled()
            expect(page.locator("#authorizedBot")).not_to_be_checked()
            page.locator("#botSettings").click()
            expect(page.locator("#telegramStatus")).to_contain_text("available")
            browser.close()
            print("PASS: mobile Settings visible when disabled; preferences persist; ready mode restores explicit opt-in.")
    finally:
        server.shutdown()
        server.server_close()

if __name__ == "__main__":
    main()

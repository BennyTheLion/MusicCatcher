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
            expect(page.locator("#userMenuToggle")).to_be_visible()
            expect(page.locator("#botSettings")).to_be_hidden()
            expect(page.locator("#botPermission")).not_to_be_visible()
            page.locator("#userMenuToggle").click()
            page.locator("#botSettings").click()
            expect(page.locator("#telegramStatus")).to_contain_text("disabled")
            page.locator("#setupScdl").check()
            page.locator('input[name="sourcePriority"][value="youtube"]').check()
            page.locator("#setupFallback").uncheck()
            page.locator("#setupSave").click()
            page.reload()
            page.locator("#userMenuToggle").click()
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
            page.locator("#userMenuToggle").click()
            page.locator("#botSettings").click()
            expect(page.locator("#telegramStatus")).to_contain_text("available")
            page.locator("#setupCancel").click()
            mode.update(telegram=False,telegram_status="disabled",account_pilot=True,
                        cache_ttl_hours=48,user={"user_id":1,"display_name":"Benny Maimon","is_admin":True,"methods":["telegram"]},
                        preferences={"auto_download":True,"download_delay":5,"filename_format":"artist_title"})
            def preferences_route(route):
                if route.request.method=="PATCH":
                    mode["preferences"].update(route.request.post_data_json)
                route.fulfill(json=mode["preferences"])
            page.route("**/api/preferences",preferences_route)
            page.reload()
            expect(page.locator("#menuShortName")).to_have_text("Benny")
            assert page.locator("html").get_attribute("dir")=="ltr"
            page.locator("#userMenuToggle").click()
            expect(page.locator("#menuFullName")).to_have_text("Benny Maimon")
            expect(page.locator("#menuAvatar")).to_have_text("BM")
            expect(page.locator("#menuAdminLink")).to_be_visible()
            expect(page.locator("#signOut")).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.locator("#menuAdminLink")).to_be_hidden()
            page.locator("#userMenuToggle").click()
            page.locator("#titleInput").click()
            expect(page.locator("#menuIdentity")).to_be_hidden()
            mode["user"]={"user_id":2,"display_name":"Normal User","is_admin":False}
            page.reload()
            expect(page.locator("#menuShortName")).to_have_text("Normal")
            page.locator("#userMenuToggle").click()
            expect(page.locator("#menuAdminLink")).to_be_hidden()
            expect(page.locator("#accountPilotLink")).to_be_visible()
            page.locator('a[href="#libraryPanel"]').click()
            expect(page.locator("#menuIdentity")).to_be_hidden()
            assert page.evaluate("location.hash")=="#libraryPanel"
            page.locator("#userMenuToggle").click()
            page.locator("#botSettings").click()
            expect(page.locator("#personalSettings")).to_be_visible()
            expect(page.locator("#botSetup")).to_be_hidden()
            page.locator("#prefDelay").fill("12")
            page.locator("#prefFilename").select_option("title_artist")
            page.locator("#personalSettingsSave").click()
            expect(page.locator("#personalSettings")).to_be_hidden()
            expect(page.locator("#autoSaveLabel")).to_contain_text("12 seconds")
            page.locator("#autoSave").uncheck()
            expect(page.locator("#autoSave")).to_be_enabled()
            assert mode["preferences"]["auto_download"] is False
            page.reload()
            expect(page.locator("#autoSave")).not_to_be_checked()
            page.locator("#userMenuToggle").click()
            page.locator("#botSettings").click()
            expect(page.locator("#prefFilename")).to_have_value("title_artist")
            expect(page.locator("#prefDelay")).to_have_value("12")
            expect(page.locator("#prefDelay")).to_be_disabled()
            page.locator("#personalSettingsCancel").click()
            browser.close()
            print("PASS: mobile Settings visible when disabled; preferences persist; ready mode restores explicit opt-in.")
    finally:
        server.shutdown()
        server.server_close()

if __name__ == "__main__":
    main()

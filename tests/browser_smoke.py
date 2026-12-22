"""Real Chromium smoke test, local only. Run from project root.

Requires Playwright and Chromium; set CHROMIUM_PATH if using system Chromium.
Does not contact music providers or Telegram. Uses generated MP3 test audio.
"""
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Reuse test-only dependency stubs if production packages are absent.
import test_automation
from app import main
from app.services import library
from playwright.sync_api import sync_playwright, expect

def run():
    with tempfile.TemporaryDirectory() as d, patch.object(library, "ROOT", Path(d)/"library"), patch.object(main, "AUTH_USER", ""), patch.object(main, "AUTH_PASSWORD", ""), patch.object(main, "spotify_discover", return_value={"status":"not_configured"}):
        source=Path(d)/"fixture.mp3"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:duration=0.6","-y",str(source)],check=True)
        with source.open("rb") as f:
            library.import_mp3(f,"Test Artist","Test Track")
        sock=socket.socket()
        sock.bind(("127.0.0.1",0))
        sock.listen()
        port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(main.app, log_level="error"))
        thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started: break
                time.sleep(.05)
            assert server.started
            with sync_playwright() as p:
                opts={"headless":True}
                if os.getenv("CHROMIUM_PATH"): opts["executable_path"]=os.environ["CHROMIUM_PATH"]
                browser=p.chromium.launch(**opts)
                context=browser.new_context(accept_downloads=True,viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
                page=context.new_page()
                page.goto(f"http://127.0.0.1:{port}")
                expect(page.locator("#libraryItems")).to_contain_text("Test Artist")
                page.locator("#artistInput").fill("Test Artist")
                page.locator("#titleInput").fill("Test Track")
                t=time.monotonic()
                with page.expect_download(timeout=15000) as event:
                    page.locator("#manualButton").click()
                    expect(page.locator("#saveDialog")).to_be_visible()
                assert time.monotonic()-t>=4.9
                assert event.value.suggested_filename=="Test Artist - Test Track.mp3", event.value.suggested_filename
                assert event.value.path().read_bytes()==source.read_bytes()
                print("PASS auto save after five seconds, original bytes")
                expect(page.locator("#saveNotice")).to_contain_text("Download requested")
                page.locator("#libraryItems button").click()
                page.locator("#saveFilename").fill("שיר שלי")
                page.wait_for_timeout(5300)
                expect(page.locator("#saveDialog")).to_be_visible()
                with page.expect_download(timeout=10000) as event:
                    page.locator("#confirmSave").click()
                assert event.value.suggested_filename=="שיר שלי.mp3", event.value.suggested_filename
                assert event.value.path().read_bytes()==source.read_bytes()
                print("PASS editing pauses timeout and Unicode rename")
                page.locator("#libraryItems button").click()
                page.locator("#cancelSave").click()
                expect(page.locator("#saveDialog")).not_to_be_visible()
                page.wait_for_timeout(5200)
                expect(page.locator("#saveNotice")).not_to_be_visible()
                print("PASS cancel clears timer")
                browser.close()
        finally:
            server.should_exit=True
            thread.join(timeout=5)
            sock.close()

if __name__=="__main__":
    run()

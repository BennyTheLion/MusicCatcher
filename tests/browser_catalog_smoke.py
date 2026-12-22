"""Real browser integration; mocked external catalog and bot, actual MP3 bytes."""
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
import test_automation
from app import main
from app.services import library, catalog_flow, deezload
from playwright.sync_api import sync_playwright, expect


def run():
    with tempfile.TemporaryDirectory() as d:
        source=Path(d)/"fixture.mp3"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:duration=0.6",
                        "-metadata","artist=Test Artist","-metadata","title=Test Track","-y",str(source)],check=True)
        def receive(url,artist,title,destination,max_bytes,report,duration_ms):
            destination.write_bytes(source.read_bytes())
            deezload.check_mp3(destination,artist,title,max_bytes,duration_ms)
        with patch.object(library,"ROOT",Path(d)/"library"), patch.dict(os.environ,{"MUSICCATCHER_TELEGRAM_ENABLED":"true"}), patch.object(main,"AUTH_USER",""), patch.object(main,"AUTH_PASSWORD",""), patch.object(catalog_flow,"spotify_match",return_value={"url":"https://open.spotify.com/track/"+"a"*22,"duration_ms":600}), patch.object(deezload,"receive",side_effect=receive) as bot:
            sock=socket.socket()
            sock.bind(("127.0.0.1",0)); sock.listen()
            port=sock.getsockname()[1]
            server=uvicorn.Server(uvicorn.Config(main.app,log_level="error"))
            thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if server.started: break
                    time.sleep(.05)
                assert server.started
                with sync_playwright() as p:
                    opts={"headless":True}
                    if os.getenv("CHROMIUM_PATH"):
                        opts["executable_path"]=os.environ["CHROMIUM_PATH"]
                    browser=p.chromium.launch(**opts)
                    context=browser.new_context(accept_downloads=True)
                    page=context.new_page()
                    page.goto(f"http://127.0.0.1:{port}")
                    expect(page.locator("#botPermission")).to_be_visible()
                    page.locator("#authorizedBot").check()
                    page.locator("#artistInput").fill("Test Artist")
                    page.locator("#titleInput").fill("Test Track")
                    with page.expect_download(timeout=20000) as event:
                        page.locator("#manualButton").click()
                        expect(page.locator("#saveDialog")).to_be_visible()
                    assert event.value.suggested_filename=="Test Artist - Test Track.mp3"
                    assert event.value.path().read_bytes()==source.read_bytes()
                    bot.assert_called_once()
                    expect(page.locator("#saveNotice")).to_contain_text("Download requested")
                    expect(page.locator("#libraryItems")).to_contain_text("Test Artist")
                    browser.close()
                    print("PASS browser: consent → Spotify → mocked bot → real MP3 → 5-second save")
            finally:
                server.should_exit=True
                thread.join(timeout=5)
                sock.close()

if __name__=="__main__":
    run()

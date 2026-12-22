"""Save a selected, authorized Telegram attachment and import it to MusicCatcher.

This uses the normal browser download control, not stream extraction.
The user selects the conversation and attachment. The download, format check,
and transfer to the private library happen after that selection.
"""
import argparse
from pathlib import Path
import os
import subprocess
import sys
from save_local import choose_name, copy_unique, notify_saved
import json
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True, help="Private HTTPS MusicCatcher URL (or localhost)")
    parser.add_argument("--artist", required=True)
    parser.add_argument("--title", required=True)
    args = parser.parse_args()
    base = Path(os.getenv("LOCALAPPDATA", str(Path.home() / ".local" / "share"))) / "MusicCatcher-Telegram"
    downloads = base / "downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(str(base / "browser_profile"),
            headless=False, accept_downloads=True)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto("https://web.telegram.org/k/")
            print("Requested track:", args.artist, "—", args.title)
            print("Open your Telegram chat containing the authorized audio attachment.")
            print("Verify the displayed artist and title are correct before continuing.")
            if input("Type YES if the attachment is correct and authorized for download: ") != "YES":
                raise SystemExit("Capture cancelled")
            print("Click the attachment's Download control now.")
            try:
                with page.expect_download(timeout=180000) as event:
                    pass
                download = event.value
            except PlaywrightTimeoutError:
                raise SystemExit("No browser download detected in 180 seconds.")
            if Path(download.suggested_filename).suffix.lower() != ".mp3":
                raise SystemExit("Selected attachment is not an MP3.")
            source = download.path()
            if source.stat().st_size > 350 * 1024**2:
                raise SystemExit("File exceeds 350 MiB")
            result = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
                "-f", "mp3", "-select_streams", "a:0", "-show_entries", "stream=codec_name:format=duration",
                "-of", "json", str(source)], check=True, timeout=30, capture_output=True)
            info = json.loads(result.stdout)
            if not info.get("streams") or info["streams"][0].get("codec_name") != "mp3" or not float(info.get("format", {}).get("duration",0)) > 0:
                raise SystemExit("Selected file is not valid MP3 audio")
            filename = choose_name(downloads, download.suggested_filename)
            if filename is None:
                raise SystemExit("Save cancelled")
            target = copy_unique(source, downloads, filename)
            print("Download saved:", target)
            notify_saved(target)
        finally:
            context.close()
    # Preserve the original attachment, including its cover art and tags.
    probe = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
        "-f", "mp3", "-show_entries", "stream=codec_name,bit_rate,sample_rate,channels:format=duration,size",
        "-of", "json", str(target)], check=True, timeout=30)
    # Transfer is separate and asks for server authorization; never exports browser credentials.
    subprocess.run([sys.executable, str(Path(__file__).with_name("import_mp3.py")),
        str(target), "--server", args.server, "--artist", args.artist, "--title", args.title], check=True)


if __name__ == "__main__":
    main()

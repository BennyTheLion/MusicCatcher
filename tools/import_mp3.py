"""Explicitly import an authorized MP3 from local disk to a private MusicCatcher."""
import argparse
import getpass
from pathlib import Path
from urllib.parse import urlsplit
import requests


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--server", required=True)
    parser.add_argument("--artist", required=True)
    parser.add_argument("--title", required=True)
    args = parser.parse_args()
    url = urlsplit(args.server)
    if (url.scheme != "https" and not (url.scheme == "http" and url.hostname in {"localhost","127.0.0.1","::1"})) or not url.hostname or url.username or url.password or url.query or url.fragment or url.path not in {"", "/"}:
        parser.error("Use HTTPS or localhost HTTP, without credentials or path")
    if not args.file.is_file() or args.file.suffix.lower() != ".mp3":
        parser.error("Select an existing MP3 file")
    if args.file.stat().st_size > 350 * 1024**2:
        parser.error("File exceeds 350 MiB default upload limit")
    print("Import:", args.file.name)
    print("Track:", args.artist, "—", args.title)
    print("Destination:", args.server)
    if input("You have permission to store this file? Type YES: ") != "YES":
        raise SystemExit("Import cancelled.")
    user = input("MusicCatcher username (leave empty if localhost has no authentication): ")
    password = getpass.getpass("MusicCatcher password: ") if user else ""
    if not user and url.scheme == "https":
        parser.error("Credentials required for remote import")
    with args.file.open("rb") as f:
        result = requests.post(args.server.rstrip("/") + "/api/library/import",
            data={"artist":args.artist,"title":args.title,"authorized":"true"},
            files={"audio": ("track.mp3", f, "audio/mpeg")},
            headers={"X-MusicCatcher-Import":"1"}, auth=(user,password) if user else None,
            timeout=(15,300), allow_redirects=False)
    print("HTTP:", result.status_code)
    try:
        body = result.json()
    except ValueError:
        raise SystemExit("Server did not return JSON. Verify the MusicCatcher URL.")
    if result.status_code != 201:
        raise SystemExit(str(body.get("detail","Import failed")))
    print("Saved:", body["artist"], "—", body["title"])
    print("Download:", args.server.rstrip("/") + body["url"])


if __name__ == "__main__":
    main()

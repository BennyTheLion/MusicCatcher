"""Offline regression tests. No real music sites or recognition requests."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch

# The build/test sandbox may not have the production network dependencies.
# Substitute only missing modules; no actual network calls are made in tests.
if importlib.util.find_spec("requests") is None:
    requests = types.ModuleType("requests")
    requests.get = lambda *_args, **_kwargs: None
    requests.post = lambda *_args, **_kwargs: None
    sys.modules["requests"] = requests
if importlib.util.find_spec("shazamio") is None:
    shazamio = types.ModuleType("shazamio")
    shazamio.Shazam = object
    sys.modules["shazamio"] = shazamio

from app import main
from app.services import library, audius, search, youtube, spotify
from fastapi.testclient import TestClient

ARTIST = "Test Artist"
TITLE = "Test Track"
SOURCE = {"provider": "Audius", "artist": ARTIST, "title": TITLE,
          "url": "https://api.audius.co/v1/tracks/Ab123/download"}


class Response:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


class AutomationTests(unittest.TestCase):
    def setUp(self):
        env_patch = patch.dict(os.environ, {"MUSICCATCHER_TELEGRAM_ENABLED":"false"})
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.lib = self.root / "library"
        self.lib.mkdir()
        self.root_patch = patch.object(library, "ROOT", self.lib)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.addCleanup(self.temp.cleanup)
        with library.LOCK:
            library.JOBS.clear()
        self.client = TestClient(main.app)

    def wait_for(self, jid):
        for _ in range(200):
            status = self.client.get("/api/jobs/" + jid).json()
            if status["state"] in library.TERMINAL:
                return status
            time.sleep(.02)
        self.fail("Job timed out")

    def start(self, artist=ARTIST, title=TITLE):
        response = self.client.post("/api/jobs", json={"artist": artist, "title": title})
        self.assertEqual(response.status_code, 202)
        return self.wait_for(response.json()["id"])

    def fixture(self, dest, kind):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.6",
                        "-f", kind, str(dest)], check=True)

    def test_recognition_budget_and_match(self):
        import asyncio
        from unittest.mock import AsyncMock
        sample = self.root / "sample.wav"
        self.fixture(sample, "wav")
        files = {"audio": ("sample.wav", sample.read_bytes(), "audio/wav")}
        result = {"matched": True, "artist": ARTIST, "title": TITLE}
        with patch.object(main, "recognize", new=AsyncMock(return_value=result)):
            response = self.client.post("/api/recognize?budget_seconds=8", files=files)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), result)
        async def slow(_path):
            await asyncio.sleep(5)
        with patch.object(main, "recognize", new=slow):
            response = self.client.post("/api/recognize?budget_seconds=1", files=files)
            self.assertEqual(response.status_code, 504, response.text)
        self.assertEqual(self.client.post("/api/recognize?budget_seconds=0", files=files).status_code,422)

    def test_mp3_job_and_cache_and_attachment(self):
        def transfer(_url, dest, _jid):
            self.fixture(dest, "mp3")
        with patch.object(library, "find_sources", return_value={"sources": [SOURCE]}) as search_mock, patch.object(library, "transfer", side_effect=transfer) as transfer_mock:
            result = self.start()
            self.assertEqual(result["state"], "ready", result)
            file = result["file"]
            self.assertFalse(file["converted"])
            self.assertGreater(file["size"], 0)
            response = self.client.get(file["url"])
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["content-type"], "audio/mpeg")
            self.assertIn("attachment", response.headers["content-disposition"])
            self.assertEqual(len(response.content), file["size"])
            self.assertEqual(len(self.client.get("/api/library").json()["tracks"]), 1)
            self.assertTrue(self.start(" test artist ", "TEST TRACK")["cached"])
            self.assertEqual(search_mock.call_count, 1)
            self.assertEqual(transfer_mock.call_count, 1)

    def test_custom_download_filename(self):
        with patch.object(library, "find_sources", return_value={"sources": [SOURCE]}), patch.object(library, "transfer", side_effect=lambda _url, dest, _jid: self.fixture(dest, "mp3")):
            result = self.start()
        url = result["file"]["url"]
        from urllib.parse import unquote
        for name, expected in [("My song", "My song.mp3"), ("שיר שלי.mp3", "שיר שלי.mp3")]:
            response = self.client.get(url, params={"filename": name})
            self.assertEqual(response.status_code, 200)
            self.assertIn(expected, unquote(response.headers["content-disposition"]))
            self.assertEqual(response.content, (self.lib / (result["key"] + ".mp3")).read_bytes())
        for name in ["../bad.mp3", "CON.mp3", "x\\y.mp3", "x:y.mp3", ".mp3", "x. .mp3", "🚀"*80]:
            self.assertEqual(self.client.get(url, params={"filename": name}).status_code, 400, name)
        self.assertEqual(len(list(self.lib.glob("*.mp3"))), 1)

    def test_telegram_route_verified(self):
        import shutil
        from app.services import telegram_transport
        def transfer(_url, dest, _jid):
            self.fixture(dest, "mp3")
        def receive(_url, reference, destination, report):
            report("telegram_receiving")
            shutil.copyfile(reference, destination)
        with patch.dict(os.environ, {"MUSICCATCHER_TELEGRAM_ENABLED":"true"}), patch.object(library,"find_sources",return_value={"sources":[SOURCE]}), patch.object(library,"transfer",side_effect=transfer), patch.object(telegram_transport,"receive",side_effect=receive) as transport:
            result=self.start()
            self.assertEqual(result["state"],"ready",result)
            self.assertEqual(result["file"]["delivery"],"Telegram")
            transport.assert_called_once()

    def test_telegram_route_rejects_wrong_attachment(self):
        from app.services import telegram_transport
        def transfer(_url, dest, _jid):
            self.fixture(dest, "mp3")
        def receive(_url, reference, destination, report):
            destination.write_bytes(b"wrong")
        with patch.dict(os.environ, {"MUSICCATCHER_TELEGRAM_ENABLED":"true"}), patch.object(library,"find_sources",return_value={"sources":[SOURCE]}), patch.object(library,"transfer",side_effect=transfer), patch.object(telegram_transport,"receive",side_effect=receive):
            result=self.start()
            self.assertEqual(result["state"],"failed",result)
            self.assertEqual(list(self.lib.iterdir()),[])

    def test_conversion(self):
        def transfer(_url, dest, _jid):
            self.fixture(dest, "wav")
        with patch.object(library, "find_sources", return_value={"sources": [SOURCE]}), patch.object(library, "transfer", side_effect=transfer):
            result = self.start()
            self.assertEqual(result["state"], "ready", result)
            self.assertTrue(result["file"]["converted"])
            self.assertEqual(library.probe(self.lib / (result["key"] + ".mp3"))[0]["codec_name"], "mp3")

    def test_no_match(self):
        with patch.object(library, "find_sources", return_value={"sources": [], "unavailable_providers": []}):
            self.assertEqual(self.start()["state"], "no_match")
            self.assertEqual(self.client.get("/api/library").json()["tracks"], [])

    def test_wrong_match_rejected(self):
        with patch.object(library, "find_sources", return_value={"sources": [dict(SOURCE, title="Wrong track")]}), patch.object(library, "transfer") as transfer:
            self.assertEqual(self.start()["state"], "failed")
            transfer.assert_not_called()

    def test_failure_has_no_partial_file(self):
        def transfer(_url, dest, _jid):
            dest.write_bytes(b"not audio")
        with patch.object(library, "find_sources", return_value={"sources": [SOURCE]}), patch.object(library, "transfer", side_effect=transfer):
            self.assertEqual(self.start()["state"], "failed")
            self.assertEqual(list(self.lib.iterdir()), [])

    def test_auth_and_input(self):
        with patch.object(main, "AUTH_USER", "tester"), patch.object(main, "AUTH_PASSWORD", "private-test"):
            self.assertEqual(self.client.get("/api/health").status_code, 200)
            self.assertEqual(self.client.get("/api/library").status_code, 401)
            self.assertEqual(self.client.post("/api/jobs", json={"artist": ARTIST, "title": TITLE}).status_code, 401)
            self.assertEqual(self.client.get("/api/library", auth=("tester", "private-test")).status_code, 200)
        self.assertEqual(self.client.post("/api/jobs", json={"artist": " ", "title": TITLE}).status_code, 400)
        self.assertEqual(self.client.get("/api/library/bad/download").status_code, 404)

    def test_urls_and_private_network(self):
        self.assertEqual(library.initial_url(SOURCE), SOURCE["url"])
        with self.assertRaises(ValueError):
            library.initial_url(dict(SOURCE, url="https://127.0.0.1/private"))
        for ip in ("127.0.0.1", "169.254.169.254", "10.0.0.2", "::1"):
            with patch.object(socket, "getaddrinfo", return_value=[(None, None, None, None, (ip, 443))]):
                with self.assertRaises(ValueError):
                    library.public_addresses("fake.example")

    def test_redirect_and_progress(self):
        class Reply:
            def __init__(self, status, body=b"", location=None):
                self.status, self.body, self.location = status, body, location
            def getheader(self, name):
                return self.location if name == "Location" else str(len(self.body))
            def read(self, _size):
                body, self.body = self.body, b""
                return body
            def close(self):
                pass
        from unittest.mock import MagicMock
        jid = "local-test"
        library.JOBS[jid] = {}
        conn = MagicMock()
        target = self.root / "result.audio"
        with patch.object(library, "open_response", side_effect=[
            (conn, Reply(302, location="https://public.example/file")),
            (conn, Reply(200, body=b"test-data"))
        ]) as fetch:
            library.transfer(SOURCE["url"], target, jid)
            self.assertEqual(target.read_bytes(), b"test-data")
            self.assertEqual(library.JOBS[jid]["bytes"], 9)
            self.assertEqual(fetch.call_args_list[1].args[0], "https://public.example/file")

    def test_limits_and_rejected_redirect(self):
        with self.assertRaises(ValueError):
            library.open_response("http://example.com/file")
        with patch.object(library, "public_addresses", side_effect=ValueError("Non-public")):
            with self.assertRaises(ValueError):
                library.open_response("https://127.0.0.1/file")
        from unittest.mock import MagicMock
        conn, response = MagicMock(), MagicMock()
        response.status = 200
        response.getheader.return_value = str(library.MAX_BYTES + 1)
        with patch.object(library, "open_response", return_value=(conn,response)):
            with self.assertRaises(ValueError):
                library.transfer(SOURCE["url"], self.root / "too-big", "unused")
        self.assertFalse((self.root / "too-big").exists())

    def test_audius_filters(self):
        base = {"user": {"name": ARTIST}, "title": TITLE, "is_downloadable": True,
                "is_download_gated": False, "is_original_available": True,
                "orig_filename": "track.mp3", "id": "Ab123"}
        others = [dict(base, title="Wrong"), dict(base, is_downloadable=False), dict(base, is_download_gated=True),
                  dict(base, id="invalid/id"), dict(base, access={"download": False})]
        with patch.object(audius.requests, "get", return_value=Response({"data": [base] + others})):
            results = audius.find_audius_sources(ARTIST, TITLE)
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]["url"], SOURCE["url"])

    def test_jamendo_filters(self):
        track = {"artist_name": ARTIST, "name": TITLE, "audiodownload_allowed": True, "audiodownload": "https://prod-1.storage.jamendo.com/download/track/171/mp32/"}
        with patch.dict(os.environ, {"JAMENDO_CLIENT_ID": "test"}), patch.object(search.requests, "get",
             return_value=Response({"headers":{"status":"success"}, "results":[track, dict(track,name="False title"),dict(track,audiodownload_allowed=False),dict(track,audiodownload="https://invalid.example/file")]})):
            result = search.find_jamendo_sources(ARTIST, TITLE)
            self.assertEqual(len(result["sources"]), 1)

    def test_youtube_discovery_only(self):
        with patch.dict(os.environ, {"YOUTUBE_API_KEY": ""}), patch.object(youtube.requests, "get") as request:
            self.assertEqual(youtube.discover(ARTIST, TITLE)["status"], "not_configured")
            request.assert_not_called()
        with patch.dict(os.environ, {"YOUTUBE_API_KEY": "test"}), patch.object(youtube.requests, "get",
             return_value=Response({"items":[{"id":{"videoId":"aBcDeFgHiJ1"},"snippet":{"title":"Example","channelTitle":"Artist"}}]})):
            result = youtube.discover(ARTIST, TITLE)
            self.assertEqual(result["videos"][0]["url"], "https://www.youtube.com/watch?v=aBcDeFgHiJ1")
            self.assertNotIn("download", result["videos"][0])


    def test_spotify_exact_metadata_only(self):
        p = patch("app.services.listenbrainz.discover", return_value={"status":"unavailable","tracks":[],"catalog":"ListenBrainz"})
        p.start(); self.addCleanup(p.stop)
        with patch.dict(os.environ, {"SPOTIFY_CLIENT_ID": "", "SPOTIFY_CLIENT_SECRET": ""}), patch.object(spotify, "_mb_get", return_value={"recordings": []}):
            result = spotify.discover(ARTIST, TITLE)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["tracks"], [])
            self.assertEqual(result["catalog"], "MusicBrainz")
        track = {"id":"a"*22, "name": TITLE, "artists": [{"name": ARTIST}], "album": {"name": "Album"}, "duration_ms": 600}
        with patch.dict(os.environ, {"SPOTIFY_CLIENT_ID": "client", "SPOTIFY_CLIENT_SECRET": "secret"}), patch.object(spotify.requests, "post", return_value=Response({"access_token": "token"})), patch.object(spotify.requests, "get", return_value=Response({"tracks":{"items":[track, dict(track,name="Wrong"), dict(track,id="bad/id"), dict(track,artists=[{"name":"Wrong"}])]}})):
            result = self.client.get("/api/spotify", params={"artist":ARTIST,"title":TITLE}).json()
        self.assertEqual(len(result["tracks"]), 1)
        self.assertEqual(result["tracks"][0]["url"], "https://open.spotify.com/track/" + "a"*22)
        self.assertNotIn("download", result["tracks"][0])

    def test_free_catalog_exact_recording_only(self):
        p = patch("app.services.listenbrainz.discover", return_value={"status":"unavailable","tracks":[],"catalog":"ListenBrainz"})
        p.start(); self.addCleanup(p.stop)
        rec = {"id": "e7c8b210-b78e-4ada-8b45-cdb942f721de",
               "title": "Test Track - 2023 mix", "artist-credit": [{"name": ARTIST}]}
        info = dict(rec, relations=[{"url": {"resource": "https://open.spotify.com/track/" + "a"*22}},
                                   {"url": {"resource": "https://open.spotify.com.evil.test/track/" + "b"*22}}])
        with patch.dict(os.environ, {"SPOTIFY_CLIENT_ID": "", "SPOTIFY_CLIENT_SECRET": ""}), patch.object(spotify, "_mb_get", side_effect=[{"recordings": [dict(rec, title="Test Track - Original Mix"), rec]}, info]) as get:
            result = spotify.discover(ARTIST, "Test Track (2023 mix)")
        self.assertEqual(len(result["tracks"]), 1)
        self.assertEqual(result["tracks"][0]["id"], "a"*22)
        self.assertEqual(get.call_count, 2)

    def test_free_catalog_unavailable(self):
        p = patch("app.services.listenbrainz.discover", return_value={"status":"unavailable","tracks":[],"catalog":"ListenBrainz"})
        p.start(); self.addCleanup(p.stop)
        with patch.dict(os.environ, {"SPOTIFY_CLIENT_ID": "", "SPOTIFY_CLIENT_SECRET": ""}), patch.object(spotify, "_mb_get", side_effect=RuntimeError("unavailable")):
            result = spotify.discover(ARTIST, TITLE)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["tracks"], [])

    def test_spotify_version_notation(self):
        self.assertEqual(spotify.normalize_title("Let There Be Light (2023 mix)"), spotify.normalize_title("Let There Be Light - 2023 mix"))
        self.assertNotEqual(spotify.normalize_title("Let There Be Light (2023 mix)"), spotify.normalize_title("Let There Be Light - Original Mix"))

    def test_spotify_share_requires_permission_and_exact_catalog_match(self):
        from app.services import telegram_share
        client = TestClient(main.app, client=("127.0.0.1", 50000))
        track_id = "a"*22
        data = {"artist":ARTIST,"title":TITLE,"track_id":track_id,"authorized":True}
        headers = {"X-MusicCatcher-Share":"1"}
        with patch.dict(os.environ,{"MUSICCATCHER_TELEGRAM_ENABLED":"true"}), patch.object(main,"spotify_discover",return_value={"tracks":[{"id":track_id}]}), patch.object(telegram_share,"send_catalog_link",return_value={"status":"sent","url":"https://open.spotify.com/track/"+track_id}) as send:
            self.assertEqual(client.post("/api/telegram/share-spotify",json=data).status_code,400)
            self.assertEqual(client.post("/api/telegram/share-spotify",json=dict(data,authorized=False),headers=headers).status_code,400)
            self.assertEqual(client.post("/api/telegram/share-spotify",json=dict(data,track_id="b"*22),headers=headers).status_code,400)
            send.assert_not_called()
            self.assertEqual(client.post("/api/telegram/share-spotify",json=data,headers=headers).status_code,200)
            send.assert_called_once_with(track_id)

    def test_import_mp3_preserves_original_and_prevents_overwrite(self):
        source = self.root / "input.mp3"
        self.fixture(source, "mp3")
        content = source.read_bytes()
        header = {"X-MusicCatcher-Import":"1"}
        args = {"artist":ARTIST,"title":TITLE,"authorized":"true"}
        files = {"audio":("input.mp3",content,"audio/mpeg")}
        self.assertEqual(self.client.post("/api/library/import", data=args, files=files).status_code, 400)
        self.assertEqual(self.client.post("/api/library/import", data=dict(args,authorized="false"), files=files, headers=header).status_code, 400)
        response = self.client.post("/api/library/import", data=args, files=files, headers=header)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(self.client.get(response.json()["url"]).content, content)
        self.assertEqual(response.json()["provider"], "User import")
        self.assertFalse(response.json()["converted"])
        self.assertEqual(self.client.post("/api/library/import", data=args, files=files, headers=header).status_code, 409)

    def test_import_rejects_untrusted_types_and_requires_auth(self):
        source = self.root / "input.wav"
        self.fixture(source, "wav")
        args = {"artist":ARTIST,"title":TITLE,"authorized":"true"}
        files = {"audio":("fake.mp3",source.read_bytes(),"audio/mpeg")}
        header = {"X-MusicCatcher-Import":"1"}
        with patch.object(main, "AUTH_USER", "tester"), patch.object(main, "AUTH_PASSWORD", "test"):
            self.assertEqual(self.client.post("/api/library/import",data=args,files=files,headers=header).status_code,401)
            result = self.client.post("/api/library/import",data=args,files=files,headers=header,auth=("tester","test"))
            self.assertEqual(result.status_code,400,result.text)
        self.assertEqual(list(self.lib.iterdir()), [])


if __name__ == "__main__":
    unittest.main()

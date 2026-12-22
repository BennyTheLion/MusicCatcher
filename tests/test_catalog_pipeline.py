import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
# Existing offline dependency stubs and test runner.
import test_automation
from fastapi.testclient import TestClient
from app import main
from app.services import library, catalog_flow, deezload, relay, telegram_transport

A = "Test Artist"
T = "Test Track (2023 mix)"
SP = {"url": "https://open.spotify.com/track/" + "a"*22, "duration_ms": 600}
YT = "https://www.youtube.com/watch?v=abcdefghijk"


class CatalogPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.fixture = root / "sample.mp3"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:duration=0.6",
                        "-metadata","artist="+A,"-metadata","title="+T,"-y",str(self.fixture)],check=True)
        self.key = library.key_for(A,T)
        self.jid = "testjob"
        p = patch.object(library,"ROOT",root/"library")
        p.start(); self.addCleanup(p.stop)
        library.ROOT.mkdir()
        with library.LOCK:
            library.JOBS.clear()
            library.JOBS[self.jid] = {"key":self.key,"state":"queued"}
        p = patch.dict(os.environ,{"MUSICCATCHER_TELEGRAM_ENABLED":"true",
                                   "MUSICCATCHER_PUBLIC_BASE_URL":""})
        p.start(); self.addCleanup(p.stop)

    def bot(self,url,artist,title,destination,max_bytes,report,duration_ms):
        self.assertEqual((artist,title),(A,T))
        destination.write_bytes(self.fixture.read_bytes())
        deezload.check_mp3(destination,A,T,max_bytes,duration_ms)

    def convert(self,url,artist,title,folder,max_bytes):
        path = Path(folder)/"youtube.mp3"
        path.write_bytes(self.fixture.read_bytes())
        return path

    def run_pipeline(self):
        library.run_job(self.jid,A,T,self.key,authorized=True)
        return library.job_status(self.jid)

    def test_spotify_first(self):
        with patch.object(catalog_flow,"spotify_match",return_value=SP), patch.object(catalog_flow,"youtube_match") as yt, patch.object(deezload,"receive",side_effect=self.bot) as bot:
            status = self.run_pipeline()
        self.assertEqual(status["state"],"ready")
        self.assertEqual(status["file"]["provider"],"DeezLoad")
        self.assertEqual(bot.call_args.args[0],SP["url"])
        yt.assert_not_called()

    def test_youtube_when_no_spotify(self):
        with patch.object(catalog_flow,"spotify_match",return_value=None), patch.object(catalog_flow,"youtube_match",return_value=YT), patch.object(deezload,"receive") as bot, patch.object(catalog_flow,"download_authorized_video",side_effect=self.convert) as convert:
            status = self.run_pipeline()
        self.assertEqual(status["state"],"ready")
        bot.assert_not_called()
        convert.assert_called_once()

    def test_backup_without_public_origin(self):
        with patch.object(catalog_flow,"spotify_match",return_value=SP), patch.object(catalog_flow,"youtube_match",return_value=YT), patch.object(deezload,"receive",side_effect=RuntimeError), patch.object(catalog_flow,"download_authorized_video",side_effect=self.convert) as conversion, patch.object(telegram_transport,"receive") as bot2:
            status = self.run_pipeline()
        self.assertEqual(status["state"],"ready")
        self.assertEqual(status["file"]["delivery"],"Direct")
        conversion.assert_called_once()
        bot2.assert_not_called()

    def test_backup_with_relay(self):
        observed = []
        def bot2(url,reference,dest,report):
            self.assertTrue(telegram_transport.public_source(url))
            observed.append(url)
            dest.write_bytes(reference.read_bytes())
        with patch.dict(os.environ,{"MUSICCATCHER_PUBLIC_BASE_URL":"https://example.org"}), patch.object(catalog_flow,"spotify_match",return_value=SP), patch.object(catalog_flow,"youtube_match",return_value=YT), patch.object(deezload,"receive",side_effect=RuntimeError), patch.object(catalog_flow,"download_authorized_video",side_effect=self.convert), patch.object(telegram_transport,"receive",side_effect=bot2):
            status = self.run_pipeline()
            self.assertFalse(relay.allowed(observed[0]))
        self.assertEqual(status["state"],"ready")
        self.assertEqual(status["file"]["delivery"],"Telegram")

    def test_no_license_does_not_download(self):
        import json
        from types import SimpleNamespace
        info = SimpleNamespace(stdout=json.dumps({"title":T,"channel":A,"id":"abcdefghijk","license":"Standard YouTube License"}))
        with patch.dict(os.environ,{"MUSICCATCHER_APPROVED_VIDEO_IDS":""}), patch.object(catalog_flow,"_yt",return_value=info) as command:
            with self.assertRaises(ValueError):
                catalog_flow.download_authorized_video(YT,A,T,library.ROOT,library.MAX_BYTES)
            command.assert_called_once()

    def test_audio_labels_and_artist_title_order(self):
        artist = "Bob Marley & The Wailers"
        title = "Natural Mystic"
        self.assertTrue(catalog_flow.exact_video({"title":artist+" - "+title+" (Audio)", "channel":"Bob Marley"},artist,title))
        self.assertTrue(catalog_flow.exact_video({"title":title+" - "+artist+" (Official Music Video)"},artist,title))
        self.assertFalse(catalog_flow.exact_video({"title":artist+" - "+title+" (Live)"},artist,title))
        self.assertFalse(catalog_flow.exact_video({"title":"Another Artist - "+title+" (Audio)"},artist,title))
        self.assertFalse(catalog_flow.exact_video({"title":artist+" - "+title+" (Remix)"},artist,title))

    def test_wrong_version_and_file(self):
        self.assertTrue(catalog_flow.exact_video({"title":A+" - Test Track - 2023 mix"},A,T))
        self.assertFalse(catalog_flow.exact_video({"title":A+" - Test Track - Original Mix"},A,T))
        with self.assertRaises(ValueError):
            deezload.check_mp3(self.fixture,"Wrong Artist",T,library.MAX_BYTES)
        with self.assertRaises(ValueError):
            deezload.check_mp3(self.fixture,A,T,library.MAX_BYTES,60000)

    def test_failed_routes_clear_status(self):
        with patch.object(catalog_flow,"spotify_match",return_value=SP), patch.object(catalog_flow,"youtube_match",return_value=YT), patch.object(deezload,"receive",side_effect=RuntimeError), patch.object(catalog_flow,"download_authorized_video",side_effect=ValueError), patch.object(library,"find_sources",return_value={"sources":[]}):
            status = self.run_pipeline()
        self.assertEqual(status["state"],"no_match")

    def test_local_permission_required(self):
        data = {"artist":A,"title":T,"authorized":True}
        client = TestClient(main.app,client=("127.0.0.1",50000))
        remote = TestClient(main.app,client=("192.0.2.1",50000))
        with patch.object(library,"submit",return_value="job") as submit:
            self.assertEqual(client.post("/api/jobs",json=data).status_code,403)
            self.assertEqual(remote.post("/api/jobs",json=data,headers={"X-MusicCatcher-Share":"1"}).status_code,403)
            self.assertEqual(client.post("/api/jobs",json=data,headers={"X-MusicCatcher-Share":"1"}).status_code,202)
            submit.assert_called_once_with(A,T,True)

    def test_local_windows_save_returns_path_and_preserves_duplicates(self):
        from app.services import local_save
        # Use real filesystem copy with simulated Windows mode.
        library.JOBS.clear()
        with self.fixture.open("rb") as f:
            info = library.import_mp3(f,A,T)
        folder = Path(self.temp.name)/"downloads"
        client = TestClient(main.app,client=("127.0.0.1",50000))
        route = "/api/library/"+info["id"]+"/save-local"
        data={"filename":"My Song.mp3"}
        with patch.object(local_save,"enabled",return_value=True), patch.object(local_save,"download_dir",return_value=folder):
            self.assertEqual(client.post(route,json=data).status_code,403)
            first=client.post(route,json=data,headers={"X-MusicCatcher-Save":"1"})
            second=client.post(route,json=data,headers={"X-MusicCatcher-Save":"1"})
            self.assertEqual(first.status_code,200)
            self.assertEqual(Path(first.json()["path"]).read_bytes(),self.fixture.read_bytes())
            self.assertEqual(second.json()["filename"],"My Song (1).mp3")
            self.assertEqual(client.post(route,json={"filename":"../outside.mp3"},headers={"X-MusicCatcher-Save":"1"}).status_code,400)

    def test_relay_only_live_capability(self):
        client = TestClient(main.app)
        with patch.dict(os.environ,{"MUSICCATCHER_PUBLIC_BASE_URL":"https://example.org"}):
            with relay.publish(self.fixture) as url:
                path = url.removeprefix("https://example.org")
                self.assertTrue(relay.allowed(url))
                self.assertEqual(client.get(path).content,self.fixture.read_bytes())
            self.assertEqual(client.get(path).status_code,404)


if __name__ == "__main__":
    unittest.main()

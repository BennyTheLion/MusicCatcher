"""Offline authorization regression checks for the optional VPS mode."""
import os
import unittest
from unittest.mock import patch
import test_automation
from app import main
from app.services import library, local_save, telegram_transport, telegram_share
from fastapi.testclient import TestClient

DATA = {"artist":"Test Artist", "title":"Test Track", "authorized":True, "bots":["deezload"]}
HEADERS = {"X-MusicCatcher-Share":"1"}
AUTH = ("tester","secret")
ENV = {"MUSICCATCHER_DEPLOYMENT":"server", "MUSICCATCHER_TELEGRAM_ENABLED":"true"}


class VPSModeTests(unittest.TestCase):
    def test_server_requires_auth_and_setup_for_all_routes(self):
        client = TestClient(main.app, client=("192.0.2.1", 12345))
        with patch.dict(os.environ, ENV), patch.object(main, "AUTH_REQUIRED", True), \
             patch.object(main, "AUTH_USER", AUTH[0]), patch.object(main, "AUTH_PASSWORD", AUTH[1]), \
             patch.object(telegram_transport, "server_profile_ready", return_value=False) as ready, \
             patch.object(library,"submit", return_value="id") as submit, \
             patch.object(library,"decide_album", return_value=True) as decide, \
             patch.object(main,"spotify_discover",return_value={"tracks":[{"id":"a"*22}]}), \
             patch.object(telegram_share,"send_catalog_link",return_value={"status":"sent"}) as share:
            self.assertEqual(client.get("/api/mode").status_code, 401)
            self.assertEqual(client.get("/api/mode",auth=AUTH).json()["telegram_status"], "setup_required")
            self.assertEqual(client.post("/api/jobs",json=DATA,headers=HEADERS,auth=AUTH).status_code,403)
            ready.return_value = True
            self.assertTrue(client.get("/api/mode",auth=AUTH).json()["telegram"])
            self.assertEqual(client.post("/api/jobs",json=DATA,headers=HEADERS).status_code,401)
            self.assertEqual(client.post("/api/jobs",json=DATA,auth=AUTH).status_code,403)
            self.assertEqual(client.post("/api/jobs",json=DATA,headers=HEADERS,auth=AUTH).status_code,202)
            submit.assert_called_once()
            self.assertEqual(client.post("/api/jobs/id/album-decision",json={"approved":True},auth=AUTH).status_code,403)
            self.assertEqual(client.post("/api/jobs/id/album-decision",json={"approved":True},headers=HEADERS,auth=AUTH).status_code,200)
            decide.assert_called_once()
            payload = dict(artist=DATA["artist"], title=DATA["title"], track_id="a"*22, authorized=True)
            self.assertEqual(client.post("/api/telegram/share-spotify",json=payload,auth=AUTH).status_code,400)
            self.assertEqual(client.post("/api/telegram/share-spotify",json=payload,headers=HEADERS,auth=AUTH).status_code,200)
            share.assert_called_once()

    def test_server_never_exposes_telegram_without_required_auth(self):
        client = TestClient(main.app, client=("127.0.0.1",12345))
        with patch.dict(os.environ, ENV), patch.object(main,"AUTH_REQUIRED",False), \
             patch.object(main,"AUTH_USER",""), patch.object(main,"AUTH_PASSWORD",""), \
             patch.object(telegram_transport,"server_profile_ready",return_value=True):
            self.assertEqual(client.get("/api/mode").json()["telegram_status"],"authentication_required")
            self.assertEqual(client.post("/api/jobs",json=DATA,headers=HEADERS).status_code,403)

    def test_local_save_disabled_on_server_even_from_loopback(self):
        client = TestClient(main.app, client=("127.0.0.1",12345))
        with patch.dict(os.environ, ENV), patch.object(local_save,"enabled",return_value=True), \
             patch.object(main,"AUTH_USER",""), patch.object(main,"AUTH_PASSWORD",""):
            self.assertFalse(client.get("/api/mode").json()["local_save"])
            self.assertEqual(client.post("/api/library/id/save-local",json={"filename":"x.mp3"},
                             headers={"X-MusicCatcher-Save":"1"}).status_code,403)

    def test_server_no_implicit_legacy_telegram_route(self):
        client = TestClient(main.app, client=("192.0.2.1",12345))
        with patch.dict(os.environ, ENV), patch.object(main,"AUTH_REQUIRED",True), \
             patch.object(main,"AUTH_USER",AUTH[0]), patch.object(main,"AUTH_PASSWORD",AUTH[1]), \
             patch.object(telegram_transport,"server_profile_ready",return_value=True), \
             patch.object(library,"submit",return_value="id") as submit:
            direct = {"artist":"Artist","title":"Title"}
            self.assertEqual(client.post("/api/jobs",json=direct,auth=AUTH).status_code,202)
            submit.assert_called_once_with("Artist","Title",False,None,None,[],"spotify",True)
            self.assertEqual(client.post("/api/jobs",json=dict(direct,authorized=True),headers=HEADERS,auth=AUTH).status_code,400)
            self.assertEqual(submit.call_count,1)

    def test_local_and_disabled_modes(self):
        remote = TestClient(main.app, client=("192.0.2.1",12345))
        local = TestClient(main.app, client=("127.0.0.1",12345))
        with patch.dict(os.environ, {"MUSICCATCHER_DEPLOYMENT":"local","MUSICCATCHER_TELEGRAM_ENABLED":"true"}):
            self.assertTrue(local.get("/api/mode").json()["telegram"])
            self.assertEqual(remote.get("/api/mode").json()["telegram_status"],"local_only")
        with patch.dict(os.environ, dict(ENV,MUSICCATCHER_TELEGRAM_ENABLED="false")):
            self.assertEqual(remote.get("/api/mode").json()["telegram_status"],"disabled")

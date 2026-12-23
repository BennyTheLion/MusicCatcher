import os
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from app.services import accounts, preferences


class PreferencesHttpTests(unittest.TestCase):
    def test_owner_and_partial_update_validation(self):
        from fastapi import FastAPI, Request
        from fastapi.testclient import TestClient
        from app.preferences_routes import router
        app=FastAPI()
        @app.middleware("http")
        async def session(request: Request, call_next):
            # Test-only session fixture; production uses existing authenticated middleware.
            if request.cookies.get("test-session") in ("1","2"):
                request.state.musiccatcher_user={"user_id":int(request.cookies["test-session"])}
            return await call_next(request)
        app.include_router(router)
        saved={1:dict(preferences.DEFAULTS),2:dict(preferences.DEFAULTS)}
        def get(uid): return saved[uid].copy()
        def update(uid,changes):
            saved[uid].update(changes)
            return saved[uid].copy()
        client=TestClient(app)
        with patch.dict(os.environ,{"ACCOUNT_PILOT_ENABLED":"true"}), \
             patch.object(preferences,"get_preferences",side_effect=get), \
             patch.object(preferences,"update_preferences",side_effect=update):
            self.assertEqual(client.get("/api/preferences").status_code,401)
            client.cookies.set("test-session","1")
            self.assertEqual(client.get("/api/preferences").json(),preferences.DEFAULTS)
            self.assertEqual(client.patch("/api/preferences",json={"auto_download":False}).status_code,403)
            headers={"X-MusicCatcher-App":"1"}
            for invalid in ({"user_id":2,"auto_download":False},{"download_delay":0},
                            {"download_delay":31},{"download_delay":"5"},{"auto_download":"false"},
                            {"filename_format":"unsupported"},{"auto_download":None},{}):
                self.assertEqual(client.patch("/api/preferences",json=invalid,headers=headers).status_code,422)
            r=client.patch("/api/preferences",json={"download_delay":12,"filename_format":"title"},headers=headers)
            self.assertEqual(r.status_code,200)
            self.assertEqual(r.headers["cache-control"],"private, no-store")
            r=client.patch("/api/preferences",json={"auto_download":False},headers=headers)
            self.assertEqual(r.json(),{"auto_download":False,"download_delay":12,"filename_format":"title"})
            client.cookies.set("test-session","2")
            self.assertEqual(client.get("/api/preferences").json(),preferences.DEFAULTS)
            client.cookies.set("test-session","1")
            self.assertEqual(client.get("/api/preferences").json()["download_delay"],12)


class PreferenceValidationTests(unittest.TestCase):
    def test_invalid_values(self):
        for changes in ({},{"user_id":1},{"auto_download":1},{"download_delay":True},{"download_delay":2},{"filename_format":None}):
            with self.assertRaises(ValueError):
                preferences.update_preferences(1,changes)


@unittest.skipUnless(os.getenv("ACCOUNT_PILOT_DB_TEST")=="true","Requires DEV PostgreSQL")
class PreferencesDatabaseTests(unittest.TestCase):
    def test_real_isolation_defaults_and_partial_persistence(self):
        accounts.initialize()
        with accounts.connect() as db:
            @contextmanager
            def same_transaction():
                yield db
            try:
                a,b=[db.execute("INSERT INTO mc_accounts.users DEFAULT VALUES RETURNING id").fetchone()["id"] for _ in range(2)]
                with patch.object(accounts,"connect",side_effect=same_transaction):
                    self.assertEqual(preferences.get_preferences(a),preferences.DEFAULTS)
                    self.assertEqual(preferences.get_preferences(b),preferences.DEFAULTS)
                    preferences.update_preferences(a,{"filename_format":"title_artist","download_delay":18})
                    preferences.update_preferences(a,{"auto_download":False})
                    self.assertEqual(preferences.get_preferences(a),{"auto_download":False,"download_delay":18,"filename_format":"title_artist"})
                    self.assertEqual(preferences.get_preferences(b),preferences.DEFAULTS)
            finally:
                db.rollback()


if __name__=="__main__":
    unittest.main()

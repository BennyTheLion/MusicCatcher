import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from unittest.mock import patch

from app.services import library, user_library as ul


class PrivateCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = patch.object(library, "ROOT", Path(tmp.name))
        root.start()
        self.addCleanup(root.stop)
        env = patch.dict(os.environ, {"ACCOUNT_PILOT_ENABLED":"true", "MUSICCATCHER_CACHE_TTL_HOURS":"36"})
        env.start()
        self.addCleanup(env.stop)
        override = patch("app.services.admin.cache_ttl_override", return_value=None)
        override.start()
        self.addCleanup(override.stop)
        self.key = library.key_for("Example", "Test")
        self.rows = {}
        def record(info):
            self.rows.setdefault(ul.owner(), {})[info["id"]] = dict(info)
        def history():
            return list(self.rows.get(ul.owner(), {}).values())
        for name, fn in [("record",record), ("history",history)]:
            p = patch.object(ul, name, side_effect=fn)
            p.start()
            self.addCleanup(p.stop)

    def store(self, uid, data=b"abc"):
        with ul.scope(uid):
            folder = library.root()
            folder.mkdir(parents=True, exist_ok=True)
            info = ul.finalize({"id":self.key,"artist":"Example","title":"Test",
                                "size":len(data),"created":time.time()})
            (folder / f"{self.key}.mp3").write_bytes(data)
            (folder / f"{self.key}.json").write_text(json.dumps(info))
            ul.record(info)
            return info

    def test_no_scope_denied_and_same_key_isolated(self):
        with self.assertRaises(RuntimeError):
            library.root()
        one = self.store(1,b"aaa")
        with ul.scope(2):
            self.assertIsNone(library.cached(self.key))
            self.assertEqual(library.list_library(), [])
        two = self.store(2,b"bbb")
        self.assertNotEqual(one["url"], two["url"])
        for uid, data in ((1,b"aaa"), (2,b"bbb")):
            with ul.scope(uid):
                self.assertEqual((library.root()/f"{self.key}.mp3").read_bytes(), data)
                self.assertEqual(len(library.list_library()), 1)

    def test_configurable_expiry_cleanup_and_history(self):
        one=self.store(1)
        self.assertAlmostEqual(one["expires_at"]-one["created"],36*3600,delta=1)
        with ul.scope(1):
            with patch("time.time",return_value=one["expires_at"]+1):
                self.assertIsNone(library.cached(self.key))
                item=library.list_library()[0]
                self.assertFalse(item["available"])
                self.assertIsNone(item["url"])
            library.cleanup_expired(one["expires_at"]+1)
            self.assertFalse((library.root()/f"{self.key}.mp3").exists())
            self.assertEqual(len(library.list_library()),1)
        with patch.dict(os.environ,{"MUSICCATCHER_CACHE_TTL_HOURS":"48"}):
            two=self.store(1)
        self.assertEqual(two["retention_hours"],48)
        self.assertNotEqual(one["url"],two["url"])

    def test_job_owner_and_worker_context(self):
        from concurrent.futures import Future
        from threading import Thread
        result=Future()
        def submit(fn,*args):
            def run():
                try:
                    result.set_result(fn(*args))
                except BaseException as exc:
                    result.set_exception(exc)
            t=Thread(target=run)
            t.start()
            return result
        def run(*args):
            library.set_job(args[0],state="ready",seen=ul.owner())
        with library.LOCK:
            library.JOBS.clear()
        try:
            with patch.object(library.POOL,"submit",side_effect=submit), patch.object(library,"run_job",side_effect=run):
                with ul.scope(1):
                    jid=library.submit("Example","Test")
                    result.result(timeout=5)
                    self.assertEqual(library.job_status(jid)["seen"],1)
                with ul.scope(2):
                    self.assertIsNone(library.job_status(jid))
        finally:
            with library.LOCK:
                library.JOBS.clear()

    def test_http_owner_and_generation_checks(self):
        try:
            from fastapi.testclient import TestClient
        except (ImportError,RuntimeError):
            self.skipTest("TestClient dependency not installed")
        with patch.dict(os.environ, {"ACCOUNT_PILOT_ENABLED":"false"}):
            from app import main
        from app.services import accounts
        from app.account_routes import SESSION_COOKIE
        a=self.store(1)
        b=self.store(2)
        def get_user(cookie):
            return {"user_id":int(cookie)} if cookie in ("1","2") else None
        with patch.object(main,"AUTH_USER","test"), patch.object(main,"AUTH_PASSWORD","pass"), \
             patch.object(accounts,"current_user",side_effect=get_user):
            client=TestClient(main.app)
            client.auth=("test","pass")
            self.assertEqual(client.get("/api/library").status_code,401)
            client.cookies.set(SESSION_COOKIE,"1")
            self.assertEqual(client.get(a["url"]).status_code,200)
            self.assertEqual(client.get(b["url"]).status_code,404)
            self.assertEqual(client.get("/api/library/"+self.key+"/download").status_code,404)
            self.assertEqual(client.delete("/api/library/"+self.key).status_code,403)
            client.cookies.set(SESSION_COOKIE,"2")
            self.assertEqual(client.get(a["url"]).status_code,404)
            self.assertEqual(client.get(b["url"]).status_code,200)
            self.assertEqual(client.get(a["play_url"]).status_code,404)
            with ul.scope(2):
                path=library.root()/f"{self.key}.json"
                obj=json.loads(path.read_text())
                obj["expires_at"]=time.time()-1
                path.write_text(json.dumps(obj))
            self.assertEqual(client.get(b["url"]).status_code,404)


@unittest.skipUnless(os.getenv("ACCOUNT_PILOT_DB_TEST")=="true", "Requires DEV PostgreSQL")
class DatabaseHistoryTests(unittest.TestCase):
    def test_real_history_is_private_and_survives_cleanup(self):
        from app.services import accounts
        accounts.initialize()
        ids=[]
        try:
            with accounts.connect() as db:
                ids=[db.execute("INSERT INTO mc_accounts.users DEFAULT VALUES RETURNING id").fetchone()["id"]
                     for _ in range(2)]
            with tempfile.TemporaryDirectory() as tmp, patch.object(library,"ROOT",Path(tmp)), \
                 patch.dict(os.environ,{"ACCOUNT_PILOT_ENABLED":"true","MUSICCATCHER_CACHE_TTL_HOURS":"1"}), \
                 patch("app.services.admin.cache_ttl_override", return_value=None):
                key=library.key_for("Test artist","Test track")
                with ul.scope(ids[0]):
                    info=ul.finalize({"id":key,"artist":"Test artist","title":"Test track","size":3,"created":time.time()})
                    library.root().mkdir(parents=True)
                    (library.root()/f"{key}.mp3").write_bytes(b"abc")
                    (library.root()/f"{key}.json").write_text(json.dumps(info))
                    ul.record(info)
                    self.assertTrue(library.list_library()[0]["available"])
                    library.cleanup_expired(info["expires_at"]+1)
                    self.assertFalse(library.list_library()[0]["available"])
                with ul.scope(ids[1]):
                    self.assertEqual(library.list_library(),[])
                    self.assertFalse(ul.remove_history(key))
                with ul.scope(ids[0]):
                    self.assertTrue(library.delete_cached(key))
                    self.assertEqual(library.list_library(),[])
        finally:
            with accounts.connect() as db:
                for uid in ids:
                    db.execute("DELETE FROM mc_accounts.tracks WHERE user_id=%s",(uid,))
                    db.execute("DELETE FROM mc_accounts.users WHERE id=%s",(uid,))


if __name__ == "__main__":
    unittest.main()

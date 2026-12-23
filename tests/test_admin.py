import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from app.services import accounts, admin, user_library


class AdminPolicyTests(unittest.TestCase):
    def test_ttl_override_and_existing_generation(self):
        with patch.dict(os.environ, {"ACCOUNT_PILOT_ENABLED":"true","MUSICCATCHER_CACHE_TTL_HOURS":"48"}), \
             patch.object(admin,"cache_ttl_override",return_value=None) as override, user_library.scope(1):
            first=user_library.finalize({"id":"x"})
            override.return_value=36
            second=user_library.finalize({"id":"x"})
            self.assertEqual(first["retention_hours"],48)
            self.assertEqual(second["retention_hours"],36)
            self.assertLess(second["expires_at"],first["expires_at"])
            self.assertNotEqual(second["url"],first["url"])

    def test_legacy_never_reads_database(self):
        with patch.dict(os.environ,{"ACCOUNT_PILOT_ENABLED":"false","MUSICCATCHER_CACHE_TTL_HOURS":"24"}), \
             patch.object(admin,"cache_ttl_override") as override:
            self.assertEqual(user_library.ttl_hours(),24)
            override.assert_not_called()

    def test_invalid_ttl_values(self):
        for value in (0,721,True,"48",2.5):
            with self.assertRaises(ValueError):
                admin.set_cache_ttl(value,1)

    def test_measured_storage_excludes_legacy_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            folder=root/"users"/"1"
            folder.mkdir(parents=True)
            (folder/("a"*64+".mp3")).write_bytes(b"abc")
            (folder/("b"*64+".mp3")).symlink_to(folder/("a"*64+".mp3"))
            (folder/"other.mp3").write_bytes(b"ignored")
            (root/("c"*64+".mp3")).write_bytes(b"legacy")
            self.assertEqual(admin.storage_usage(root),{1:{"files":1,"bytes":3}})


class AdminHttpTests(unittest.TestCase):
    def test_page_and_api_role_and_mutation_guard(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.admin_routes import router
        app=FastAPI()
        app.include_router(router)
        c=TestClient(app)
        def user(cookie):
            return {"user_id":1,"is_admin":True} if cookie=="admin" else (
                {"user_id":2,"is_admin":False} if cookie=="user" else None)
        with patch.dict(os.environ,{"ACCOUNT_PILOT_ENABLED":"true"}), \
             patch.object(accounts,"current_user",side_effect=user), \
             patch.object(admin,"dashboard",return_value={"summary":{}}) as dashboard, \
             patch.object(admin,"set_cache_ttl",return_value={"cache_ttl_hours":36}) as setter:
            for token,expected in ((None,401),("user",403),("admin",200)):
                c.cookies.clear()
                if token:
                    c.cookies.set("mc_user_session",token)
                self.assertEqual(c.get("/admin").status_code,expected)
                self.assertEqual(c.get("/api/admin/dashboard").status_code,expected)
                if token!="admin":
                    self.assertEqual(c.put("/api/admin/settings/cache",json={"cache_ttl_hours":36},
                                           headers={"X-MusicCatcher-App":"1"}).status_code,expected)
            dashboard.assert_called_once_with(1,25)
            self.assertEqual(c.put("/api/admin/settings/cache",json={"cache_ttl_hours":36}).status_code,403)
            for val in [0,721,True,"36",2.5]:
                self.assertEqual(c.put("/api/admin/settings/cache",json={"cache_ttl_hours":val},
                                       headers={"X-MusicCatcher-App":"1"}).status_code,422)
            r=c.put("/api/admin/settings/cache",json={"cache_ttl_hours":36},headers={"X-MusicCatcher-App":"1"})
            self.assertEqual(r.status_code,200)
            self.assertEqual(r.headers["cache-control"],"private, no-store")
            setter.assert_called_once_with(36,1)
            with patch.dict(os.environ,{"ACCOUNT_PILOT_ENABLED":"false"}):
                self.assertEqual(c.get("/admin").status_code,404)


@unittest.skipUnless(os.getenv("ACCOUNT_PILOT_DB_TEST")=="true","Requires DEV PostgreSQL")
class AdminDatabaseTests(unittest.TestCase):
    def test_actual_app_basic_and_account_gates(self):
        from fastapi.testclient import TestClient
        from app import main
        with patch.object(main,"AUTH_USER","dev-test"), patch.object(main,"AUTH_PASSWORD","dev-test"), \
             patch.object(admin,"dashboard",return_value={"summary":{}}):
            def current(cookie):
                if cookie=="admin":
                    return {"user_id":1,"is_admin":True}
                if cookie=="ordinary":
                    return {"user_id":2,"is_admin":False}
                return None
            with patch.object(accounts,"current_user",side_effect=current):
                client=TestClient(main.app)
                self.assertEqual(client.get("/admin").status_code,401)
                client.auth=("dev-test","dev-test")
                self.assertEqual(client.get("/admin").status_code,401)
                client.cookies.set("mc_user_session","ordinary")
                self.assertEqual(client.get("/admin").status_code,403)
                self.assertEqual(client.get("/api/admin/dashboard").status_code,403)
                client.cookies.set("mc_user_session","admin")
                self.assertEqual(client.get("/admin").status_code,200)
                self.assertEqual(client.get("/api/admin/dashboard").status_code,200)
                self.assertEqual(client.put("/api/admin/settings/cache",json={"cache_ttl_hours":24}).status_code,403)

    def test_role_and_policy_transaction_rolled_back(self):
        accounts.initialize()
        with accounts.connect() as db:
            @contextmanager
            def transaction():
                yield db
            try:
                actor=db.execute("INSERT INTO mc_accounts.users DEFAULT VALUES RETURNING id,is_admin").fetchone()
                self.assertFalse(actor["is_admin"])
                with patch.object(accounts,"connect",side_effect=transaction):
                    with self.assertRaises(PermissionError):
                        admin.set_cache_ttl(36,actor["id"])
                    db.execute("UPDATE mc_accounts.users SET is_admin=true WHERE id=%s",(actor["id"],))
                    self.assertEqual(admin.set_cache_ttl(36,actor["id"])["cache_ttl_hours"],36)
                    self.assertEqual(admin.cache_ttl_override(),36)
                    result=admin.dashboard(1,25)
                    self.assertEqual(result["settings"]["cache_ttl_hours"],36)
                    self.assertTrue(any(row["id"]==actor["id"] and row["is_admin"] for row in result["users"]))
                    db.execute("UPDATE mc_accounts.users SET is_admin=false WHERE id=%s",(actor["id"],))
                    with self.assertRaises(PermissionError):
                        admin.set_cache_ttl(48,actor["id"])
            finally:
                db.rollback()


if __name__=="__main__":
    unittest.main()

import os
import secrets
import unittest
from unittest.mock import patch

from app.services import accounts as a


class AuthHelpers(unittest.TestCase):
    def test_tokens(self):
        first, second = a.token(), a.token()
        self.assertTrue(a.valid_token(first))
        self.assertNotEqual(first, second)
        self.assertFalse(a.valid_token(first + "x"))
        self.assertFalse(a.valid_token(None))
        self.assertNotEqual(a.digest(first), first)

    @patch.dict(os.environ, {"ACCOUNT_SECRET": "11" * 32})
    def test_otp_binding(self):
        code = a.otp("challenge1", "telegram", "1234")
        self.assertRegex(code, r"^[0-9]{6}$")
        self.assertEqual(code, a.otp("challenge1", "telegram", "1234"))
        self.assertNotEqual(code, a.otp("challenge2", "telegram", "1234"))
        self.assertNotEqual(code, a.otp("challenge1", "email", "1234"))

    def test_email(self):
        self.assertEqual(a.normalize_email(" Test@Example.COM "), "test@example.com")
        for invalid in ["x", "a@b", "a@b.com\nBCC: x@y.com", ""]:
            with self.assertRaises(ValueError):
                a.normalize_email(invalid)

    @patch.dict(os.environ, {"ACCOUNT_SECRET": "bad"})
    def test_secret_required(self):
        with self.assertRaises(RuntimeError):
            a.secret()


@unittest.skipUnless(os.getenv("ACCOUNT_PILOT_DB_TEST") == "true", "Requires dedicated development PostgreSQL")
class DatabaseFlow(unittest.TestCase):
    def test_telegram_login_and_logout(self):
        a.initialize()
        ch, browser = a.new_challenge("telegram")
        subject = 10**14 + secrets.randbelow(10**13)
        try:
            code = a.bind_telegram(ch, subject, "Test account")
            self.assertIsNotNone(code)
            self.assertIsNone(a.bind_telegram(ch, subject + 1, "Other account"))
            self.assertIsNone(a.verify(ch, a.token(), code))
            session = a.verify(ch, browser, code)
            self.assertIsNotNone(session)
            self.assertIsNone(a.verify(ch, browser, code))
            self.assertEqual(a.current_user(session)["method"], "telegram")
            a.logout(session)
            self.assertIsNone(a.current_user(session))
        finally:
            with a.connect() as db:
                row = db.execute("SELECT user_id FROM mc_accounts.identities WHERE method='telegram' AND subject=%s", (str(subject),)).fetchone()
                db.execute("DELETE FROM mc_accounts.challenges WHERE id=%s", (ch,))
                if row:
                    db.execute("DELETE FROM mc_accounts.sessions WHERE user_id=%s", (row["user_id"],))
                    db.execute("DELETE FROM mc_accounts.identities WHERE user_id=%s", (row["user_id"],))
                    db.execute("DELETE FROM mc_accounts.users WHERE id=%s", (row["user_id"],))


    def test_link_requires_both_and_rejects_existing_account(self):
        a.initialize()
        subject = 10**14 + secrets.randbelow(10**13)
        email = f"test-{secrets.token_hex(12)}@example.invalid"
        new_email = f"test-{secrets.token_hex(12)}@example.invalid"
        challenges, users = [], set()
        def begin(method, value=None, **kw):
            ch, browser = a.new_challenge(method, value, **kw)
            challenges.append(ch)
            return ch, browser
        try:
            ch, browser = begin("telegram")
            first = a.verify(ch, browser, a.bind_telegram(ch, subject, "Test primary"))
            primary = a.current_user(first)["user_id"]
            users.add(primary)
            ch, browser = begin("email", email)
            other_session = a.verify(ch, browser, a.otp(ch, "email", email))
            other = a.current_user(other_session)["user_id"]
            users.add(other)
            with self.assertRaises(a.LinkRejected):
                begin("email", email, link_session=a.token())
            ch, browser = begin("email", email, link_session=first)
            with self.assertRaises(a.LinkRejected):
                a.verify(ch, browser, a.otp(ch, "email", email), link_session=first)
            self.assertEqual(a.current_user(other_session)["user_id"], other)
            ch, browser = begin("email", new_email, link_session=first)
            code = a.otp(ch, "email", new_email)
            self.assertIsNone(a.verify(ch, browser, code))
            self.assertIsNone(a.verify(ch, a.token(), code, link_session=first))
            self.assertIsNone(a.verify(ch, browser, code, link_session=other_session))
            bad = "000000" if code != "000000" else "111111"
            self.assertIsNone(a.verify(ch, browser, bad, link_session=first))
            linked = a.verify(ch, browser, code, link_session=first)
            self.assertIsNotNone(linked)
            result = a.current_user(linked)
            self.assertEqual(result["user_id"], primary)
            self.assertEqual(set(result["methods"]), {"telegram", "email"})
            self.assertIsNone(a.current_user(first))
            self.assertIsNone(a.verify(ch, browser, code, link_session=first))
            ch, browser = begin("email", new_email)
            again = a.verify(ch, browser, a.otp(ch, "email", new_email))
            self.assertEqual(a.current_user(again)["user_id"], primary)
        finally:
            with a.connect() as db:
                for ch in challenges:
                    db.execute("DELETE FROM mc_accounts.challenges WHERE id=%s", (ch,))
                for uid in users:
                    db.execute("DELETE FROM mc_accounts.sessions WHERE user_id=%s", (uid,))
                    db.execute("DELETE FROM mc_accounts.identities WHERE user_id=%s", (uid,))
                    db.execute("DELETE FROM mc_accounts.users WHERE id=%s", (uid,))


if __name__ == "__main__":
    unittest.main()

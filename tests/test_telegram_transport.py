"""Offline safety checks for Telegram Web transport."""
from pathlib import Path
import tempfile
import unittest
from app.services.telegram_transport import public_source, verify_received, fresh_ids


class TelegramTransportTests(unittest.TestCase):
    def test_public_sources(self):
        for url in (
            "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-1.mp3",
            "https://api.audius.co/v1/tracks/Ab123/download",
            "https://prod-1.storage.jamendo.com/download/track/171/mp32/"):
            self.assertTrue(public_source(url))
        for url in (
            "https://open.spotify.com/track/abcd",
            "https://www.youtube.com/watch?v=abcd",
            "https://api.audius.co/v1/tracks/Ab123/download?token=secret",
            "https://prod-1.storage.jamendo.com.evil.example/download/track/171/mp32/",
            "https://user:pass@api.audius.co/v1/tracks/Ab123/download",
            "http://api.audius.co/v1/tracks/Ab123/download"):
            self.assertFalse(public_source(url),url)
    def test_fresh_and_untested(self):
        self.assertEqual(fresh_ids(["1", "8", "8", "9", "x", None],5,{8}),[9])
    def test_hash_verification(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/"a",Path(d)/"b"
            a.write_bytes(b"track")
            b.write_bytes(b"track")
            self.assertTrue(verify_received(a,b))
            b.write_bytes(b"wrong")
            self.assertFalse(verify_received(a,b))

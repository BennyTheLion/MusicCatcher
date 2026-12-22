import tempfile
import unittest
from pathlib import Path
from tools.save_local import normalize_filename, copy_unique

class LocalSaveTests(unittest.TestCase):
    def test_name_validation(self):
        self.assertEqual(normalize_filename("שיר שלי"), "שיר שלי.mp3")
        for bad in ("../x", "CON.mp3", "a\\b.mp3", ".mp3", "a:b", "x. .mp3"):
            with self.assertRaises(ValueError, msg=bad):
                normalize_filename(bad)
    def test_exclusive_save(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            source=root/"original"; source.write_bytes(b"fixture")
            a=copy_unique(source,root,"Song")
            b=copy_unique(source,root,"Song")
            self.assertEqual(a.name,"Song.mp3")
            self.assertEqual(b.name,"Song (1).mp3")
            self.assertEqual(a.read_bytes(),b.read_bytes())

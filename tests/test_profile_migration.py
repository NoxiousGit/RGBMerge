import tempfile
import unittest
from pathlib import Path

from RGBMerge import migrate_profile, profile_paths


class ProfileMigrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.new, self.old = profile_paths({"LOCALAPPDATA": str(self.base)})
        self.old.mkdir()

    def test_byte_exact_and_idempotent(self):
        for kind in ("config", "state"):
            data = '{"mode":7,"unknown":"é","arduino_baud":1000000}'.encode("utf-8-sig")
            (self.old / f"NoxxRGB_{kind}.json").write_bytes(data)
        migrate_profile(self.new, self.old)
        for kind in ("config", "state"):
            self.assertEqual((self.new / f"RGBMerge_{kind}.json").read_bytes(), data)
            self.assertEqual((self.old / f"NoxxRGB_{kind}.json").read_bytes(), data)
        current = self.new / "RGBMerge_config.json"
        current.write_bytes(b'{"default_mode":2}')
        migrate_profile(self.new, self.old)
        self.assertEqual(current.read_bytes(), b'{"default_mode":2}')

    def test_custom_directory_and_precedence(self):
        env = {"NOXXRGB_DATA_DIR": str(self.old)}
        self.assertEqual(profile_paths(env), (self.old, self.old))
        (self.old / "NoxxRGB_state.json").write_bytes(b'{"mode":3}')
        migrate_profile(*profile_paths(env))
        self.assertEqual((self.old / "RGBMerge_state.json").read_bytes(), b'{"mode":3}')
        env["RGBMERGE_DATA_DIR"] = str(self.new)
        self.assertEqual(profile_paths(env), (self.new, self.new))
        migrate_profile(*profile_paths(env))
        self.assertFalse(list(self.new.iterdir()))

    def test_invalid_source_preserved(self):
        source = self.old / "NoxxRGB_config.json"
        source.write_bytes(b"broken")
        with self.assertRaises(ValueError):
            migrate_profile(self.new, self.old)
        self.assertEqual(source.read_bytes(), b"broken")
        self.assertFalse(list(self.new.iterdir()))

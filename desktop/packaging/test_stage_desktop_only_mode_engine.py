"""Offline fixtures for the backend-only packaging gate."""
import json
from pathlib import Path
import tempfile
import unittest

from stage_desktop_only_mode_engine import MANIFEST, sha, stage, verify


class DesktopOnlyModeEngineTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pla-desktop-only-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = self.base / "pair"
        self.source.mkdir()
        (self.source / "app").mkdir()
        (self.source / "app" / "engine.cjs").write_bytes(b"backend")
        self.dest = self.base / "desktop-backend"
        self.meta = {
            "ui_revision": "pla-ui-5",
            "r5_pair_protocol": 16,
            "r5_finish_receipt_gate": 1,
            "extension_count": 1,
            "extension_sha256": {"manifest.json": sha(b"external component")},
            "packaged_files_sha256": {
                "app/engine.cjs": sha(b"backend"),
                "extension/manifest.json": sha(b"external component"),
            },
        }
        self.pin = self.write_manifest()

    def write_manifest(self):
        raw = json.dumps(self.meta).encode()
        (self.source / MANIFEST).write_bytes(raw)
        return sha(raw)

    def test_stage_reads_only_backend(self):
        # The extension does not even exist on disk. It must not be read.
        result = stage(self.source, self.pin, self.dest)
        self.assertEqual(result["extension_files"], 0)
        self.assertEqual(result["backend_files"], 1)
        self.assertFalse((self.dest / "extension").exists())
        self.assertEqual(verify(self.source, self.pin, self.dest), result)
        self.assertEqual(sha((self.source / MANIFEST).read_bytes()), self.pin)
        with self.assertRaises(ValueError):
            stage(self.source, self.pin, self.dest)

    def test_wrong_pin_rejected_before_staging(self):
        with self.assertRaises(ValueError):
            stage(self.source, "0" * 64, self.dest)
        self.assertFalse(self.dest.exists())

    def test_backend_drift_rejected(self):
        (self.source / "app" / "engine.cjs").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            stage(self.source, self.pin, self.dest)

    def test_extra_extension_and_modified_payload_rejected(self):
        stage(self.source, self.pin, self.dest)
        (self.dest / "extension").mkdir()
        with self.assertRaises(ValueError):
            verify(self.source, self.pin, self.dest)
        (self.dest / "extension").rmdir()
        (self.dest / "app" / "engine.cjs").write_bytes(b"modified")
        with self.assertRaises(ValueError):
            verify(self.source, self.pin, self.dest)

    def test_traversal_and_native_host_rejected(self):
        for key in ("../escape", "app/pla-browser-host.exe", "app/native-host.json"):
            self.meta["packaged_files_sha256"][key] = sha(b"forbidden")
            pin = self.write_manifest()
            with self.assertRaises(ValueError):
                stage(self.source, pin, self.dest)
            self.assertFalse(self.dest.exists())
            del self.meta["packaged_files_sha256"][key]


if __name__ == "__main__":
    unittest.main()

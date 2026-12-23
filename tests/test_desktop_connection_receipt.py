"""Isolated connection receipt checks; no real credential, service or Tunnel."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from desktop_runtime import config as cfg

OLD_TUNNEL = "tunnel_" + "a" * 32
NEW_TUNNEL = "tunnel_" + "b" * 32
OLD_KEY = "synthetic-existing-key"
NEW_KEY = "synthetic-new-key"
BASE = {"runtime_port": 18766, "health_port": 18082}


def fixture_protect(data, *, decrypt=False):
    # Fixture only: just let tests distinguish the two mock credentials.
    return data[::-1]


class ConnectionReceiptTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="pla-test-connection-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.desktop = cfg.DesktopConfig(self.root)
        self.desktop.save({**BASE, "tunnel_id": OLD_TUNNEL})
        self.patcher = patch.object(cfg, "protect", fixture_protect)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.desktop.set_secret(OLD_KEY)

    def test_new_tunnel_cannot_silently_inherit_old_credential(self):
        with self.assertRaisesRegex(ValueError, "runtime API key for this Tunnel"):
            self.desktop.save_connection({**BASE, "tunnel_id": NEW_TUNNEL}, "")
        self.assertEqual(self.desktop.value["tunnel_id"], OLD_TUNNEL)
        self.assertEqual(self.desktop.secret(), OLD_KEY)

    def test_reopened_manager_cannot_use_credential_after_partial_save(self):
        write = cfg.atomic_write
        def fail_key_file(path, contents):
            if path == self.desktop.secret_path:
                raise PermissionError("fixture")
            write(path, contents)
        with patch.object(cfg, "atomic_write", fail_key_file):
            receipt = self.desktop.save_connection({**BASE, "tunnel_id": NEW_TUNNEL}, NEW_KEY)
        self.assertEqual(receipt, {"configuration_saved": True, "key_saved": False,
                                  "connection_pending": True, "completed": False})
        reopened = cfg.DesktopConfig(self.root)
        self.assertEqual(reopened.value["tunnel_id"], NEW_TUNNEL)
        self.assertFalse(reopened.public()["credential_saved"])
        self.assertTrue(reopened.public()["connection_pending"])
        self.assertNotIn(NEW_KEY, str(reopened.public()))
        self.assertNotIn(NEW_KEY.encode(), reopened.connection_pending_path.read_bytes())
        with self.assertRaisesRegex(ValueError, "settings are incomplete"):
            reopened.secret()
        # Same reopening with a simulated Manager blocks both dispatch paths
        # before it can inspect or start any runtime process.
        from desktop_runtime.manager import Manager
        manager = Manager.__new__(Manager)
        manager.config = reopened
        manager.children = {}
        manager._alive = lambda _role: False
        with self.assertRaisesRegex(ValueError, "settings are incomplete"):
            manager.dispatch('connect', {})
        # Retry is an explicit complete save, not reuse of the old credential.
        repaired = reopened.save_connection({**BASE, "tunnel_id": NEW_TUNNEL}, NEW_KEY)
        self.assertTrue(repaired["completed"])
        confirmed = cfg.DesktopConfig(self.root)
        self.assertFalse(confirmed.public()["connection_pending"])
        self.assertTrue(confirmed.public()["credential_saved"])
        self.assertEqual(confirmed.secret(), NEW_KEY)

    def test_marker_is_written_before_a_possible_config_failure(self):
        write = cfg.atomic_write
        def fail_config_file(path, contents):
            if path == self.desktop.path:
                raise PermissionError("fixture")
            write(path, contents)
        with patch.object(cfg, "atomic_write", fail_config_file):
            receipt = self.desktop.save_connection({**BASE, "tunnel_id": NEW_TUNNEL}, NEW_KEY)
        self.assertFalse(receipt["configuration_saved"])
        self.assertTrue(receipt["connection_pending"])
        self.assertFalse(cfg.DesktopConfig(self.root).public()["credential_saved"])

    def test_ports_only_save_preserves_matching_existing_key(self):
        receipt = self.desktop.save_connection({**BASE, "runtime_port": 18767, "tunnel_id": OLD_TUNNEL}, "")
        self.assertTrue(receipt["completed"])
        self.assertEqual(self.desktop.secret(), OLD_KEY)


if __name__ == "__main__":
    unittest.main()

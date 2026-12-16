"""P21 fault injection: real process exits and private installation interlocks."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from capabilities.capability_registry import CapabilityRegistry
from desktop_runtime.broker_component import DesktopComponentBroker
from desktop_runtime.component_lock import ComponentInstallLock
from desktop_runtime.installer import ComponentInstaller
from desktop_runtime.manager import Manager
from mcp_runtime.mcp_client_manager import MCPClientManager
from provider.external_provider_runtime import ExternalProviderRuntime
from provider import source_provider_setup as source


@pytest.mark.parametrize("point,had_previous", [
    ("journal", True), ("old_moved", True), ("new_moved", True),
    ("new_moved", False),
])
def test_process_exit_recovers_private_source(tmp_path, point, had_previous):
    target = tmp_path / "wps-office"
    stage = tmp_path / ".wps-office.stage-fixture"
    backup = tmp_path / (".wps-office.backup-" + "a" * 32)
    stage.mkdir()
    (stage / "entry.js").write_bytes(b"new")
    if had_previous:
        target.mkdir()
        (target / "entry.js").write_bytes(b"old")
    script = r"""
import os, sys
from pathlib import Path
from provider.source_provider_setup import _source_promotion_journal, _write_promotion_journal
target, stage, backup = map(Path, sys.argv[1:4])
_write_promotion_journal(_source_promotion_journal(target), stage, target, backup)
if sys.argv[4] != "journal" and target.exists():
    os.replace(target, backup)
if sys.argv[4] == "new_moved":
    os.replace(stage, target)
os._exit(73)
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    child = subprocess.run([sys.executable, "-c", script, str(target), str(stage),
                            str(backup), point], env=env, capture_output=True, timeout=20)
    assert child.returncode == 73, child.stderr.decode(errors="replace")
    assert source._source_promotion_journal(target).is_file()
    source._recover_pending_promotion(target)
    source._recover_pending_promotion(target)  # idempotent
    assert not source._source_promotion_journal(target).exists()
    assert not stage.exists() and not backup.exists()
    if had_previous:
        assert (target / "entry.js").read_bytes() == b"old"
    else:
        assert not target.exists()


def test_invalid_journal_never_moves_outside_private_root(tmp_path):
    root = tmp_path / "private"
    root.mkdir()
    target = root / "wps-office"
    victim = tmp_path / "unrelated"
    victim.mkdir()
    (victim / "keep").write_bytes(b"keep")
    journal = source._source_promotion_journal(target)
    journal.write_text(json.dumps({"version": 1, "had_previous": True,
        "stage": "../unrelated", "backup": ".wps-office.backup-" + "a" * 32}))
    with pytest.raises(RuntimeError, match="needs recovery"):
        source._recover_pending_promotion(target)
    assert journal.is_file()
    assert (victim / "keep").read_bytes() == b"keep"


def test_missing_previous_tree_fails_closed(tmp_path):
    target = tmp_path / "wps-office"
    stage = tmp_path / ".wps-office.stage-fixture"
    backup = tmp_path / (".wps-office.backup-" + "a" * 32)
    target.mkdir()
    stage.mkdir()
    source._write_promotion_journal(source._source_promotion_journal(target), stage, target, backup)
    target.rmdir()
    with pytest.raises(RuntimeError, match="needs recovery"):
        source._recover_pending_promotion(target)
    assert stage.is_dir()
    assert source._source_promotion_journal(target).is_file()


def _runtime(tmp_path, monkeypatch):
    monkeypatch.delenv("PLA_DESKTOP_RUNTIME", raising=False)
    installer = ComponentInstaller(tmp_path / "data", tmp_path / "resources")
    manager = MCPClientManager(CapabilityRegistry())
    runtime = ExternalProviderRuntime(manager, installer.project.root)
    runtime._desktop_broker = SimpleNamespace(
        installer=installer, lifecycle_gate=lambda: ComponentInstallLock(installer.project.data))
    return runtime, installer


@pytest.mark.parametrize("operation,args", [("enable", ("office",)),
    ("reload", ("office",)), ("rescan", ())])
def test_lifecycle_refuses_to_mutate_during_install(tmp_path, monkeypatch, operation, args):
    runtime, installer = _runtime(tmp_path, monkeypatch)
    monkeypatch.setattr(runtime, "_load_manifests", lambda: pytest.fail("must not read/modify lifecycle"))
    with ComponentInstallLock(installer.project.data):
        with pytest.raises(ValueError, match="Another Desktop component installation"):
            asyncio.run(getattr(runtime, operation)(*args))
    assert runtime.status()["active_provider_ids"] == []
    with ComponentInstallLock(installer.project.data):
        pass


def test_pending_wps_recovery_marks_office_and_blocks_enable(tmp_path, monkeypatch):
    runtime, installer = _runtime(tmp_path, monkeypatch)
    target = installer.project.root / ".provider_sources" / "wps-office"
    target.parent.mkdir(parents=True)
    source._source_promotion_journal(target).write_text("{}")
    for provider in ("office", "wps-office", "office-enhancement"):
        assert installer.receipt_status(provider)["reasons"] == ["wps-office:source_recovery_pending"]
    assert not installer.pending_source_recovery("pdf")
    with pytest.raises(ValueError, match="repair before enable"):
        asyncio.run(runtime.enable("office"))
    with pytest.raises(ValueError, match="repair before reload"):
        asyncio.run(runtime.reload("office"))


def test_broker_rechecks_active_provider_under_gate(tmp_path, monkeypatch):
    broker = DesktopComponentBroker.__new__(DesktopComponentBroker)
    from threading import Lock
    broker._lock = Lock()
    broker._process = broker._install_gate = None
    broker.project = SimpleNamespace(data=tmp_path)
    monkeypatch.setattr(broker, "install_preview", lambda *args: {"sha256": "reviewed"})
    def snapshot():
        with pytest.raises(ValueError, match="Another Desktop"):
            ComponentInstallLock(tmp_path).acquire()
        return {"office"}
    with pytest.raises(ValueError, match="Disable"):
        broker.install_start("wps-office", "reviewed", snapshot)
    with ComponentInstallLock(tmp_path):
        pass


def test_gui_rechecks_provider_and_releases_gate(tmp_path, monkeypatch):
    gui = Manager(tmp_path / "data", tmp_path / "resources")
    monkeypatch.setattr(gui, "_alive", lambda role: role == "runtime")
    def snapshot(*args):
        with pytest.raises(ValueError, match="Another Desktop"):
            ComponentInstallLock(gui.config.root).acquire()
        return {"data": {"providers": [{"provider_id": "office", "lifecycle": {"enabled": True}}]}}
    monkeypatch.setattr(gui, "_invoke_management_capability", snapshot)
    monkeypatch.setattr(gui, "_spawn", lambda *args: pytest.fail("must not spawn installer"))
    with pytest.raises(ValueError, match="Disable"):
        gui._spawn_installer("installer:wps-office", ["fixture"])
    with ComponentInstallLock(gui.config.root):
        pass


def test_cross_process_lock_releases_on_abrupt_owner_exit(tmp_path):
    script = r"""
import os, sys
from pathlib import Path
from desktop_runtime.component_lock import ComponentInstallLock
try:
    lock = ComponentInstallLock(Path(sys.argv[1]))
    lock.acquire()
except ValueError:
    os._exit(74)
os._exit(73)
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    command = [sys.executable, "-c", script, str(tmp_path)]
    with ComponentInstallLock(tmp_path):
        assert subprocess.run(command, env=env, timeout=20).returncode == 74
    assert subprocess.run(command, env=env, timeout=20).returncode == 73
    # The child did not call release(); the OS cleaned up the lock.
    with ComponentInstallLock(tmp_path):
        pass


def test_gui_start_refuses_while_component_install_is_active(tmp_path, monkeypatch):
    gui = Manager(tmp_path / "data", tmp_path / "resources")
    monkeypatch.setattr(gui, "_start_locked", lambda: pytest.fail("must not start runtime"))
    with ComponentInstallLock(gui.config.root):
        with pytest.raises(ValueError, match="Another Desktop"):
            gui.start()

"""P22 real processes and receipt-bound source promotion fault injection."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from desktop_runtime.component_lock import ComponentInstallLock, component_worker
from desktop_runtime.config import atomic_write
from provider import source_provider_setup as source


def _env():
    return dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))


def _await_file(path, seconds=10):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if path.exists():
            return
        time.sleep(0.03)
    pytest.fail("Timed out waiting for isolated worker: " + str(path))


def test_orphan_worker_excludes_lifecycle_after_controller_exit(tmp_path):
    # The launcher and worker are independent real Windows processes. The
    # worker exits on a private signal or bounded timeout, never touches PLA.
    worker = r"""
import sys,time
from pathlib import Path
from desktop_runtime.component_lock import component_worker
data, ticket = Path(sys.argv[1]), sys.argv[2]
with component_worker(data, ticket):
    (data / "ready").write_text("ready")
    deadline = time.monotonic() + 15
    while not (data / "release").exists() and time.monotonic() < deadline:
        time.sleep(0.025)
(data / "done").write_text("done")
"""
    launcher = r"""
import os,sys,time,subprocess
from pathlib import Path
from desktop_runtime.component_lock import ComponentInstallLock
data = Path(sys.argv[1])
gate = ComponentInstallLock(data)
gate.acquire()
ticket = gate.prepare_worker()
child = subprocess.Popen([sys.executable, "-c", sys.argv[2], str(data), ticket],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
deadline = time.monotonic() + 10
while not (data / "ready").exists() and time.monotonic() < deadline:
    if child.poll() is not None: os._exit(76)
    time.sleep(.025)
os._exit(73 if (data / "ready").exists() else 77)
"""
    try:
        launch = subprocess.run([sys.executable, "-c", launcher, str(tmp_path), worker],
                                env=_env(), capture_output=True, timeout=20)
        assert launch.returncode == 73, launch.stderr.decode(errors="replace")
        assert (tmp_path / "ready").is_file()
        with pytest.raises(ValueError, match="Another Desktop"):
            ComponentInstallLock(tmp_path).acquire()
        with pytest.raises(ValueError, match="Another Desktop"):
            with component_worker(tmp_path):
                pytest.fail("direct installer must not run")
    finally:
        (tmp_path / "release").write_text("release")
    _await_file(tmp_path / "done")
    with ComponentInstallLock(tmp_path):
        pass


@pytest.mark.parametrize("launcher", ["gui", "broker"])
def test_completed_worker_releases_controller_without_status_poll(tmp_path, monkeypatch, launcher):
    from threading import Lock
    from types import SimpleNamespace
    from desktop_runtime.manager import Manager
    from desktop_runtime.broker_component import DesktopComponentBroker
    data, resources = tmp_path / "private", tmp_path / "resources"
    data.mkdir()
    resources.mkdir()
    script = r"""
import argparse,time
from pathlib import Path
from desktop_runtime.component_lock import component_worker
parser = argparse.ArgumentParser()
parser.add_argument("--data-dir", type=Path, required=True)
parser.add_argument("--installer-handoff", required=True)
args, _ = parser.parse_known_args()
with component_worker(args.data_dir, args.installer_handoff):
    (args.data_dir / "ready").write_text("ready")
    deadline = time.monotonic() + 10
    while not (args.data_dir / "release").exists() and time.monotonic() < deadline:
        time.sleep(.025)
"""
    if launcher == "gui":
        owner = Manager(data, resources)
        monkeypatch.setattr(owner, "_environment", _env)
        child = owner._spawn_installer("installer:pdf",
            [sys.executable, "-c", script, "--data-dir", str(data)])
    else:
        owner = DesktopComponentBroker.__new__(DesktopComponentBroker)
        owner._lock = Lock()
        owner._process = owner._install_gate = None
        owner.project = SimpleNamespace(data=data, resources=resources)
        monkeypatch.setattr(owner, "install_preview", lambda *args: {"sha256": "reviewed"})
        monkeypatch.setattr(owner, "_command", lambda: [sys.executable, "-c", script])
        owner.install_start("pdf", "reviewed", set())
        child = owner._process
    try:
        _await_file(data / "ready")
        with pytest.raises(ValueError, match="Another Desktop"):
            ComponentInstallLock(data).acquire()
    finally:
        (data / "release").write_text("release")
        child.wait(timeout=15)
    assert child.returncode == 0
    # No GUI/broker status polling here: the exit watcher must release the gate.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            with ComponentInstallLock(data):
                return
        except ValueError:
            time.sleep(.025)
    pytest.fail("controller did not release after child exit")


def test_delayed_ticket_invalidated_by_new_lifecycle(tmp_path):
    owner = ComponentInstallLock(tmp_path)
    owner.acquire()
    ticket = owner.prepare_worker()
    owner.release()
    with ComponentInstallLock(tmp_path):
        pass
    with pytest.raises(ValueError, match="expired or already consumed"):
        with component_worker(tmp_path, ticket):
            pytest.fail("stale installer must not run")
    with ComponentInstallLock(tmp_path):
        pass


def test_handoff_single_use_and_direct_cli_exclusion(tmp_path):
    with ComponentInstallLock(tmp_path) as owner:
        ticket = owner.prepare_worker()
        with component_worker(tmp_path, ticket):
            with pytest.raises(ValueError, match="Another Desktop"):
                with component_worker(tmp_path):
                    pytest.fail("direct installer must not run")
        with pytest.raises(ValueError, match="expired or already consumed"):
            with component_worker(tmp_path, ticket):
                pytest.fail("replayed ticket must not run")


@pytest.mark.parametrize("had_previous,point", [
    (True, "journal"), (True, "old_moved"), (True, "new_moved"),
    (True, "receipt_published"), (False, "new_moved"),
    (False, "receipt_published"),
])
def test_real_hard_exit_receipt_commit_boundary(tmp_path, had_previous, point):
    target = tmp_path / ".provider_sources" / "wps-office"
    target.parent.mkdir()
    stage = target.parent / ".wps-office.stage-fixture"
    backup = target.parent / (".wps-office.backup-" + "a" * 32)
    receipt = tmp_path / "receipts/wps-office.json"
    stage.mkdir()
    (stage / "index.js").write_bytes(b"new")
    if had_previous:
        target.mkdir()
        (target / "index.js").write_bytes(b"old")
        atomic_write(receipt, b"old receipt")
    script = r"""
import os,sys
from pathlib import Path
from desktop_runtime.config import atomic_write
from provider.source_provider_setup import _source_promotion_journal, _write_promotion_journal
target, stage, backup, receipt = map(Path, sys.argv[1:5])
point = sys.argv[5]
_write_promotion_journal(_source_promotion_journal(target), stage, target, backup,
                         receipt_content=b"new receipt")
if point != "journal" and target.exists(): os.replace(target, backup)
if point in {"new_moved", "receipt_published"}: os.replace(stage, target)
if point == "receipt_published": atomic_write(receipt, b"new receipt")
os._exit(73)
"""
    proc = subprocess.run([sys.executable, "-c", script, str(target), str(stage),
                           str(backup), str(receipt), point], env=_env(),
                          capture_output=True, timeout=20)
    assert proc.returncode == 73, proc.stderr.decode(errors="replace")
    source._recover_pending_promotion(target)
    source._recover_pending_promotion(target)
    assert not stage.exists() and not backup.exists()
    assert not source._source_promotion_journal(target).exists()
    if point == "receipt_published":
        assert receipt.read_bytes() == b"new receipt"
        assert (target / "index.js").read_bytes() == b"new"
    elif had_previous:
        assert receipt.read_bytes() == b"old receipt"
        assert (target / "index.js").read_bytes() == b"old"
    else:
        assert not receipt.exists() and not target.exists()


@pytest.mark.parametrize("receipt_state", ["unexpected", "identical"])
def test_recovery_does_not_guess_receipt_state(tmp_path, receipt_state):
    target = tmp_path / ".provider_sources" / "wps-office"
    stage = target.parent / ".wps-office.stage-fixture"
    backup = target.parent / (".wps-office.backup-" + "a" * 32)
    receipt = tmp_path / "receipts/wps-office.json"
    target.mkdir(parents=True)
    stage.mkdir()
    (target / "index.js").write_bytes(b"old")
    (stage / "index.js").write_bytes(b"new")
    atomic_write(receipt, b"old")
    journal = source._source_promotion_journal(target)
    source._write_promotion_journal(journal, stage, target, backup,
                                     receipt_content=b"old" if receipt_state == "identical" else b"new")
    os.replace(target, backup)
    os.replace(stage, target)
    if receipt_state == "unexpected":
        atomic_write(receipt, b"third state")
        with pytest.raises(RuntimeError, match="needs recovery"):
            source._recover_pending_promotion(target)
        assert journal.is_file() and backup.is_dir()
        assert (target / "index.js").read_bytes() == b"new"
    else:
        source._recover_pending_promotion(target)
        assert (target / "index.js").read_bytes() == b"old"
        assert receipt.read_bytes() == b"old"
        assert not journal.exists()

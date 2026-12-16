"""P24 isolated Windows process trees and safe finalized cleanup."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from desktop_runtime.component_lock import ComponentInstallLock
from desktop_runtime.config import atomic_write
from desktop_runtime import installation_transaction as txmod
from desktop_runtime.installer_process_guard import require_previous_job_gone


def _env():
    return dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))


def _await(path, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.is_file():
            return
        time.sleep(.025)
    pytest.fail("isolated process did not reach boundary: " + str(path))


def _eventually_gate(root):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            with ComponentInstallLock(root):
                return
        except ValueError:
            time.sleep(.025)
    pytest.fail("installer ownership did not clear")


windows = pytest.mark.skipif(os.name != "nt", reason="Windows Job Object evidence")
_GRANDCHILD = """
import os,sys,time
from pathlib import Path
Path(sys.argv[1]).write_text(str(os.getpid()))
time.sleep(20)
"""
_CHILD = """
import os,sys,subprocess,time
from pathlib import Path
root=Path(sys.argv[1])
subprocess.Popen([sys.executable,"-c",sys.argv[2],str(root/"grandchild.pid")])
(root/"child.pid").write_text(str(os.getpid()))
time.sleep(20)
"""


@windows
def test_worker_hard_kill_terminates_actual_children_and_grandchildren(tmp_path):
    script = """
import sys,subprocess,time
from pathlib import Path
from desktop_runtime.component_lock import component_worker
from desktop_runtime.installer_process_guard import installer_process_lifetime
root=Path(sys.argv[1])
with component_worker(root), installer_process_lifetime(root):
    subprocess.Popen([sys.executable,"-c",sys.argv[2],str(root),sys.argv[3]])
    time.sleep(20)
"""
    worker = subprocess.Popen([sys.executable, "-c", script, str(tmp_path), _CHILD, _GRANDCHILD],
                              env=_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handles = []
    try:
        for name in ("child.pid", "grandchild.pid"):
            path = tmp_path / name
            _await(path)
            # Open the actual fixture process while alive. Keep the handle
            # rather than relying on PID reuse or scanning arbitrary processes.
            handle = kernel.OpenProcess(0x00100000, False, int(path.read_text()))
            assert handle
            handles.append(handle)
        with pytest.raises(ValueError, match="Another Desktop"):
            ComponentInstallLock(tmp_path).acquire()
        worker.kill()
        worker.wait(timeout=10)
        for handle in handles:
            assert kernel.WaitForSingleObject(handle, 5000) == 0
        _eventually_gate(tmp_path)
    finally:
        if worker.poll() is None:
            worker.kill()
            worker.wait(timeout=10)
        for handle in handles:
            kernel.CloseHandle(handle)


@windows
def test_named_job_barrier_survives_file_lock_release(tmp_path):
    script = """
import sys,time
from pathlib import Path
from desktop_runtime.component_lock import component_worker
from desktop_runtime.installer_process_guard import installer_process_lifetime
root=Path(sys.argv[1])
with component_worker(root), installer_process_lifetime(root):
    pass
(root/"released").write_text("released")
time.sleep(20)
"""
    worker = subprocess.Popen([sys.executable, "-c", script, str(tmp_path)], env=_env())
    try:
        _await(tmp_path / "released")
        with pytest.raises(ValueError, match="process tree is still exiting"):
            ComponentInstallLock(tmp_path).acquire()
    finally:
        worker.kill()
        worker.wait(timeout=10)
    _eventually_gate(tmp_path)


@windows
@pytest.mark.parametrize("mode", ["timeout_with_inherited_pipes", "orphan_after_success"])
def test_command_boundary_aborts_worker_before_mutation_can_continue(tmp_path, mode):
    # The second case deliberately gives the descendant independent stdout;
    # the direct command succeeds, but a live child must not permit rollback.
    script = """
import sys
from pathlib import Path
from desktop_runtime.component_lock import component_worker
from desktop_runtime.installer_process_guard import installer_process_lifetime,run_install_command
root=Path(sys.argv[1])
with component_worker(root), installer_process_lifetime(root):
    run_install_command([sys.executable,"-c",sys.argv[2],str(root),sys.argv[3]],
        timeout=3, capture_output=True, check=True)
    (root/"continued").write_text("unsafe")
"""
    child = _CHILD if mode.startswith("timeout") else """
import os,sys,subprocess
from pathlib import Path
root=Path(sys.argv[1])
subprocess.Popen([sys.executable,"-c",sys.argv[2],str(root/"grandchild.pid")],
    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
(root/"child.pid").write_text(str(os.getpid()))
"""
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path), child, _GRANDCHILD],
                            env=_env(), capture_output=True, timeout=15)
    assert result.returncode == 74, result.stderr.decode(errors="replace")
    assert b"INSTALLER CONTAINMENT" in result.stdout
    assert not (tmp_path / "continued").exists()
    _eventually_gate(tmp_path)


@windows
def test_contained_normal_command_preserves_result_and_exit_code(tmp_path):
    script = """
import sys,subprocess
from pathlib import Path
from desktop_runtime.component_lock import component_worker
from desktop_runtime.installer_process_guard import installer_process_lifetime,run_install_command
root=Path(sys.argv[1])
with component_worker(root), installer_process_lifetime(root):
    result=run_install_command([sys.executable,"-c","print('fixture')"],capture_output=True,check=True,timeout=5)
    assert result.stdout.strip()==b"fixture"
    try:
        run_install_command([sys.executable,"-c","raise SystemExit(7)"],check=True,timeout=5)
    except subprocess.CalledProcessError as exc:
        assert exc.returncode==7
    else:
        raise AssertionError("missing native error")
print("OK")
"""
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path)],
                            env=_env(), capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert b"OK" in result.stdout
    require_previous_job_gone(tmp_path)


@windows
def test_failed_job_assignment_is_fail_closed(tmp_path, monkeypatch):
    from desktop_runtime import installer_process_guard as guard
    class DeniedKernel:
        closed = False
        def CreateJobObjectW(self, *args):
            return 123
        def SetInformationJobObject(self, *args):
            return True
        def GetCurrentProcess(self):
            return 456
        def AssignProcessToJobObject(self, *args):
            ctypes.set_last_error(5)
            return False
        def CloseHandle(self, handle):
            assert handle == 123
            self.closed = True
    kernel = DeniedKernel()
    monkeypatch.setattr(guard, "_kernel32", lambda: kernel)
    with pytest.raises(OSError):
        with guard.installer_process_lifetime(tmp_path):
            pytest.fail("must not start installation when containment is denied")
    assert kernel.closed and guard._job is None


@windows
def test_actual_component_install_cli_preserves_normal_success(tmp_path):
    data, resources = tmp_path / "data", tmp_path / "res"
    specs = resources / "provider-assets/provider_specs"
    specs.mkdir(parents=True)
    (specs / "browser.npm.txt").write_text("@playwright/mcp@1.0.0\n")
    package = resources / ".provider_envs/browser/node_modules/@playwright/mcp"
    package.mkdir(parents=True)
    (resources / "node.exe").write_bytes(b"fixture")
    (package / "cli.js").write_text("// fixture")
    (package / "package.json").write_text('{"version":"1.0.0"}')
    result = subprocess.run([sys.executable, "-c",
        "from desktop_runtime.installer import main; main()",
        "--data-dir", str(data), "--resources", str(resources),
        "--provider-id", "browser"], env=_env(), capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert b"bundled_files_verified" in result.stdout
    _eventually_gate(data)


def _single_plan():
    return {"provider_id": "pdf", "specs": [{"name": "pdf.txt"}], "dependencies": []}


def test_cleanup_retains_owned_backups_until_finalized_marker_and_age(tmp_path, monkeypatch):
    env = tmp_path / ".provider_envs/pdf"
    env.mkdir(parents=True)
    (env / "old").write_bytes(b"old")
    receipt = tmp_path / "receipts/pdf.json"
    atomic_write(receipt, b"old")
    real = txmod._remove_private_checkout
    monkeypatch.setattr(txmod, "_remove_private_checkout", lambda path: None)
    with txmod.InstallationTransaction(tmp_path, _single_plan()) as tx:
        env.mkdir()
        (env / "new").write_bytes(b"new")
        atomic_write(receipt, b"new")
        tx.commit()
    marker = txmod._cleanup_marker(tx.workspace)
    assert marker.is_file() and tx.workspace.is_dir()
    assert not tx.path.exists()
    monkeypatch.setattr(txmod, "_remove_private_checkout", real)
    assert txmod.cleanup_completed_workspaces(tmp_path) == 0
    assert txmod.cleanup_completed_workspaces(tmp_path, now=marker.stat().st_mtime + 86401) == 1
    assert not marker.exists() and not tx.workspace.exists()
    assert (env / "new").read_bytes() == b"new" and receipt.read_bytes() == b"new"


def test_cleanup_skips_pending_unknown_and_unmarked_workspaces(tmp_path):
    with txmod.InstallationTransaction(tmp_path, _single_plan()) as tx:
        marker = txmod._cleanup_marker(tx.workspace)
        atomic_write(marker, json.dumps({"version": 1, "owner": "pdf",
                                      "transaction_id": tx.record["transaction_id"]}).encode())
        folder = tx.workspace.parent
        unknown = folder / ("pdf-" + "b" * 32)
        unknown.mkdir()
        (unknown / "keep").write_text("unknown")
        invalid = folder / "invalid.cleanup.json"
        atomic_write(invalid, b'{"owner":"../unrelated"}')
        assert txmod.cleanup_completed_workspaces(tmp_path, min_age_seconds=0) == 0
        assert tx.workspace.is_dir() and tx.path.is_file()
        assert (unknown / "keep").is_file() and invalid.is_file()
    assert (unknown / "keep").is_file()

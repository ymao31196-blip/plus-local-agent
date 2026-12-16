"""P23 group transaction crash windows, rollback and lifecycle exclusion."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from desktop_runtime.component_lock import ComponentInstallLock
from desktop_runtime.config import atomic_write
from desktop_runtime.installation_transaction import (
    InstallationTransaction, journal_path, recover_transaction, reviewed_artifacts)


def office_plan():
    def member(provider, spec):
        return {"provider_id": provider, "specs": [{"name": provider + spec}], "dependencies": []}
    plan = member("office", ".txt")
    plan["dependencies"] = [member("office-enhancement", ".txt"), member("wps-office", ".source.json")]
    return plan


def targets(root):
    return [
        root / ".provider_envs/office",
        root / ".provider_envs/office-enhancement",
        root / ".provider_sources/wps-office",
        *[root / "receipts" / (name + ".json")
          for name in ("office", "office-enhancement", "wps-office")],
    ]


def write_artifacts(root, value):
    for path in targets(root):
        if path.suffix == ".json":
            atomic_write(path, value)
        else:
            path.mkdir(parents=True, exist_ok=True)
            (path / "payload").write_bytes(value)


def read_artifacts(root):
    return [((p if p.suffix == ".json" else p / "payload").read_bytes()) for p in targets(root)]


@pytest.mark.parametrize("point,previous", [
    ("preparing", True), ("installing", True), ("installing", False),
    ("nested_source_receipt", True), ("rolling_back", True), ("committed", True),
])
def test_hard_exit_recovery_preserves_whole_office_generation(tmp_path, point, previous):
    if previous:
        write_artifacts(tmp_path, b"old")
    script = r"""
import json,os,sys
from pathlib import Path
from desktop_runtime import installation_transaction as txmod
from desktop_runtime.config import atomic_write
from provider import source_provider_setup as source
root = Path(sys.argv[1])
point = sys.argv[2]
plan = json.loads(sys.argv[3])
tx = txmod.InstallationTransaction(root, plan)
real_replace = os.replace
if point == "preparing":
    def kill_after_first_move(src, dst):
        real_replace(src, dst)
        if Path(dst).parent.name == "before": os._exit(73)
    os.replace = kill_after_first_move
tx.__enter__()
for kind, provider in txmod.reviewed_artifacts(plan):
    path = txmod._target(root, kind, provider)
    if point == "nested_source_receipt" and provider == "wps-office":
        continue
    if kind == "receipt":
        atomic_write(path, b"new")
    else:
        path.mkdir(parents=True, exist_ok=True)
        (path / "payload").write_bytes(b"new")
if point == "nested_source_receipt":
    target = root / ".provider_sources/wps-office"
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = target.parent / ".wps-office.stage-fixture"
    backup = target.parent / (".wps-office.backup-" + "a"*32)
    stage.mkdir()
    (stage / "payload").write_bytes(b"new")
    source._write_promotion_journal(source._source_promotion_journal(target),
        stage, target, backup, receipt_content=b"new")
    os.replace(stage, target)
    atomic_write(root / "receipts/wps-office.json", b"new")
elif point == "rolling_back":
    def kill_after_first_restore(src, dst):
        real_replace(src, dst)
        if Path(src).parent.name == "before": os._exit(73)
    os.replace = kill_after_first_restore
    txmod.recover_transaction(root, "office")
elif point == "committed":
    txmod._finish = lambda *args: os._exit(73)
    tx.commit()
os._exit(73)
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    child = subprocess.run([sys.executable, "-c", script, str(tmp_path), point,
                            json.dumps(office_plan())], env=env, capture_output=True, timeout=20)
    assert child.returncode == 73, child.stderr.decode(errors="replace")
    assert journal_path(tmp_path, "office").is_file()
    recover_transaction(tmp_path, "office")
    recover_transaction(tmp_path, "office")
    assert not journal_path(tmp_path, "office").exists()
    assert not list((tmp_path / ".install-transactions").glob("office-*"))
    if point == "committed":
        assert read_artifacts(tmp_path) == [b"new"] * 6
    elif previous:
        assert read_artifacts(tmp_path) == [b"old"] * 6
    else:
        assert not any(path.exists() for path in targets(tmp_path))


def test_invalid_group_journal_refuses_path_injection(tmp_path):
    write_artifacts(tmp_path, b"old")
    transaction = InstallationTransaction(tmp_path, office_plan())
    transaction.__enter__()
    record = json.loads(transaction.path.read_text(encoding="utf-8"))
    record["artifacts"][0]["provider"] = "../unrelated"
    atomic_write(transaction.path, json.dumps(record).encode())
    victim = tmp_path / "unrelated"
    victim.mkdir()
    (victim / "keep").write_bytes(b"keep")
    with pytest.raises(RuntimeError, match="needs recovery"):
        recover_transaction(tmp_path, "office")
    assert (victim / "keep").read_bytes() == b"keep"
    assert transaction.path.is_file()


def test_missing_previous_artifact_fails_closed_without_mutation(tmp_path):
    write_artifacts(tmp_path, b"old")
    tx = InstallationTransaction(tmp_path, office_plan())
    tx.__enter__()
    write_artifacts(tmp_path, b"new")
    path = tx.workspace / "before" / "0"
    # Simulate a missing backup without removing any original user data.
    os.replace(path, tmp_path / "fixture-missing-backup")
    with pytest.raises(RuntimeError, match="needs recovery"):
        recover_transaction(tmp_path, "office")
    assert read_artifacts(tmp_path) == [b"new"] * 6
    assert tx.path.is_file()


def test_pending_group_blocks_office_family_activation(tmp_path, monkeypatch):
    from capabilities.capability_registry import CapabilityRegistry
    from desktop_runtime.installer import ComponentInstaller
    from mcp_runtime.mcp_client_manager import MCPClientManager
    from provider.external_provider_runtime import ExternalProviderRuntime
    monkeypatch.delenv("PLA_DESKTOP_RUNTIME", raising=False)
    installer = ComponentInstaller(tmp_path / "private", tmp_path / "resources")
    runtime = ExternalProviderRuntime(MCPClientManager(CapabilityRegistry()), installer.project.root)
    runtime._desktop_broker = SimpleNamespace(
        installer=installer, lifecycle_gate=lambda: ComponentInstallLock(installer.project.data))
    tx = InstallationTransaction(installer.project.root, office_plan())
    with tx:
        for provider in ("office", "office-enhancement", "wps-office"):
            assert installer.receipt_status(provider)["reasons"] == ["office:environment_recovery_pending"]
            with pytest.raises(ValueError, match="repair before enable"):
                asyncio.run(runtime.enable(provider))
        assert not installer.pending_environment_recovery("pdf")
    assert not installer.pending_environment_recovery("office")

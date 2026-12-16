"""P13 real child-process interruption and conservative recovery tests."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from artifacts import artifact_bridge, artifact_runtime
from artifacts.recovery_journal import ROOT, MARKER
from providers import office_enhancement_server as office
from providers import office_batch_recovery
from tooling import local_tools


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    return tmp_path


def _child_artifact(workspace, mode="active"):
    root = Path(__file__).resolve().parents[1]
    code = """
import sys,os
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from tooling import local_tools
from artifacts.artifact_runtime import ArtifactInvocation
local_tools.WORKSPACE=Path(sys.argv[2])
inv=ArtifactInvocation("fixture","fixture.crash")
p=Path(inv.allocate_output("output","sample.txt"))
p.write_bytes(b"fixture")
item=inv.import_output(str(p),mime_type="text/plain")
if sys.argv[3]=="committed":
    inv._journal.phase("committed")
print(item["artifact_id"],flush=True)
os._exit(96)
"""
    r = subprocess.run([sys.executable,"-c",code,str(root/"src"),str(workspace),mode],
                       cwd=root,capture_output=True,text=True,timeout=30)
    assert r.returncode == 96, r.stderr
    return r.stdout.strip().splitlines()[-1]


def _record(report):
    rows = report["interrupted_recovery"]["records"]
    assert len(rows) == 1
    return rows[0]


def test_hard_exit_artifact_recovery_is_explicit(workspace):
    artifact_id = _child_artifact(workspace)
    target = workspace / ".artifact_bridge" / artifact_id
    assert target.is_dir()
    preview = _record(artifact_bridge.artifact_gc())
    assert preview["status"] == "interrupted"
    assert preview["artifacts"] == [{"artifact_id": artifact_id, "status": "recoverable"}]
    assert preview["staging_present"]
    artifact_bridge.artifact_gc(dry_run=False)
    assert target.exists()
    r = artifact_bridge.artifact_gc(dry_run=False, recover_interrupted=True)
    assert r["interrupted_recovery"]["removed_count"] == 1
    assert not target.exists() and (workspace/".capability_io"/preview["invocation_id"]).exists()


def test_hard_exit_after_commit_preserves_artifact(workspace):
    artifact_id = _child_artifact(workspace, "committed")
    report = artifact_bridge.artifact_gc(dry_run=False, recover_interrupted=True)
    assert _record(report)["status"] == "committed"
    assert _record(report)["artifacts"][0]["status"] == "preserved"
    assert artifact_bridge.read_artifact_bytes(artifact_id) == b"fixture"


def test_active_lease_not_recoverable(workspace):
    with artifact_runtime.ArtifactInvocation("fixture","fixture.active") as inv:
        p = Path(inv.allocate_output("output","sample.txt"))
        p.write_bytes(b"active")
        item = inv.import_output(str(p),mime_type="text/plain")
        report = artifact_bridge.artifact_gc(dry_run=False,recover_interrupted=True)
        assert _record(report)["status"] in {"active_or_locked","lease_unavailable"}
        assert report["interrupted_recovery"]["removed_count"] == 0
        assert artifact_bridge.read_artifact_bytes(item["artifact_id"]) == b"active"
    assert not list((workspace/ROOT).iterdir())


def test_recovery_requires_matching_ownership_marker(workspace):
    artifact_id = _child_artifact(workspace)
    target = workspace/".artifact_bridge"/artifact_id
    (target/MARKER).write_text(json.dumps({"artifact_id":artifact_id}),encoding="utf-8")
    r = artifact_bridge.artifact_gc(dry_run=False,recover_interrupted=True)
    assert _record(r)["artifacts"][0]["status"] == "unverified"
    assert target.exists()


def test_recovery_preserves_live_descendant_parent(workspace):
    artifact_id = _child_artifact(workspace)
    path = workspace/"child.txt"
    path.write_bytes(b"derived")
    derived = artifact_bridge.import_internal_artifact(path,parent_artifacts=[artifact_id])
    r = artifact_bridge.artifact_gc(dry_run=False,recover_interrupted=True)
    assert _record(r)["artifacts"][0]["status"] == "protected_descendant"
    assert artifact_bridge.read_artifact_bytes(artifact_id) == b"fixture"
    assert artifact_bridge.read_artifact_bytes(derived["artifact_id"]) == b"derived"


def test_corrupted_journal_fails_closed(workspace):
    artifact_id = _child_artifact(workspace)
    directory = next((workspace/ROOT).iterdir())
    (directory/"record.json").write_text('{"version":1}',encoding="utf-8")
    r = artifact_bridge.artifact_gc(dry_run=False,recover_interrupted=True)
    assert _record(r)["status"] == "invalid_record"
    assert artifact_bridge.read_artifact_bytes(artifact_id) == b"fixture"


def test_office_active_lease_and_cleanup(workspace):
    batch=office._OfficeOutputBatch()
    batch.stage_bytes(workspace/"one.dat","one.dat",b"one")
    rows=office_batch_recovery.inspect(workspace)["records"]
    assert len(rows)==1 and rows[0]["status"] in {"active_or_locked","lease_unavailable"}
    batch.finish(batch.publish())
    assert office_batch_recovery.inspect(workspace)["records"]==[]


def test_office_hard_exit_after_first_publish_is_inspectable(workspace):
    root=Path(__file__).resolve().parents[1]
    code="""
import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from providers import office_enhancement_server as office
root=Path(sys.argv[2])
batch=office._OfficeOutputBatch()
batch.stage_bytes(root/"one.dat","one.dat",b"one")
batch.stage_bytes(root/"two.dat","two.dat",b"two")
actual=os.link
def link(src,dst):
    actual(src,dst)
    os._exit(97)
office.os.link=link
batch.publish()
"""
    r=subprocess.run([sys.executable,"-c",code,str(root),str(workspace)],
                     cwd=root,capture_output=True,text=True,timeout=30)
    assert r.returncode==97,r.stderr
    report=office_batch_recovery.inspect(workspace)
    assert report["read_only"] is True and len(report["records"])==1
    record=report["records"][0]
    assert record["status"]=="prepared" and record["group_size"]==2
    assert {x["target"]:x["status"] for x in record["outputs"]}=={"one.dat":"owned_matching","two.dat":"absent"}
    assert (workspace/"one.dat").read_bytes()==b"one"
    (workspace/"one.dat").write_bytes(b"user changed")
    report=office_batch_recovery.inspect(workspace)
    assert report["records"][0]["outputs"][0]["status"]=="changed_or_foreign"
    assert (workspace/"one.dat").read_bytes()==b"user changed"


def test_office_invalid_receipt_cannot_escape_parent(workspace):
    batch=office._OfficeOutputBatch()
    batch.stage_bytes(workspace/"one.dat","one.dat",b"one")
    stage=next(workspace.glob(".pla-office-batch-*"))
    for lease in batch._leases.values():
        lease.close()
    record=json.loads((stage/"batch.json").read_text(encoding="utf-8"))
    record["entries"][0]["target"]="../foreign"
    (stage/"batch.json").write_text(json.dumps(record),encoding="utf-8")
    assert office_batch_recovery.inspect(workspace)["records"][0]["status"]=="invalid_record"
    assert not (workspace/"one.dat").exists()

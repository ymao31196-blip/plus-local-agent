"""P14 cross-process Artifact store consistency."""
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from artifacts import artifact_bridge
from artifacts.recovery_journal import ArtifactStoreBusy, store_mutation_lease
from test_tool_reliability_p13 import workspace, _child_artifact, _record


def test_store_lease_blocks_other_process_before_gc_or_import(workspace):
    artifact_id = _child_artifact(workspace)
    new_file = workspace / "new.txt"
    new_file.write_bytes(b"derived")
    code = """
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from tooling import local_tools
from artifacts import artifact_bridge as bridge
from artifacts.recovery_journal import ArtifactStoreBusy
local_tools.WORKSPACE=Path(sys.argv[2])
id=sys.argv[3]
try:
    bridge.import_internal_artifact(Path(sys.argv[2])/"new.txt",parent_artifacts=[id])
except ArtifactStoreBusy:
    pass
else:
    sys.exit(41)
try:
    bridge.artifact_gc(dry_run=False,recover_interrupted=True)
except ArtifactStoreBusy:
    pass
else:
    sys.exit(42)
try:
    bridge.revoke_artifact(id)
except ArtifactStoreBusy:
    sys.exit(43)
"""
    with store_mutation_lease(workspace):
        result = subprocess.run([sys.executable,"-c",code,
                                 str(Path(__file__).resolve().parents[1]/"src"),
                                 str(workspace),artifact_id],capture_output=True,text=True,timeout=30)
        assert result.returncode == 43, result.stderr
        assert artifact_bridge.read_artifact_bytes(artifact_id) == b"fixture"
    derived = artifact_bridge.import_internal_artifact(new_file,parent_artifacts=[artifact_id])
    report = artifact_bridge.artifact_gc(dry_run=False,recover_interrupted=True)
    assert _record(report)["artifacts"][0]["status"] == "protected_descendant"
    assert artifact_bridge.read_artifact_bytes(derived["artifact_id"]) == b"derived"


def test_store_lease_releases_on_process_interruption(workspace):
    code = """
import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from artifacts.recovery_journal import store_mutation_lease
with store_mutation_lease(Path(sys.argv[2])):
    os._exit(84)
"""
    r=subprocess.run([sys.executable,"-c",code,str(Path(__file__).resolve().parents[1]/"src"),
                      str(workspace)],capture_output=True,text=True,timeout=30)
    assert r.returncode==84,r.stderr
    assert artifact_bridge.artifact_gc()["artifact_count"]==0


def test_same_process_store_lease_excludes_other_thread(workspace):
    observed=[]
    def other():
        try:
            artifact_bridge.artifact_gc()
        except Exception as exc:
            observed.append(exc)
    with store_mutation_lease(workspace):
        t=threading.Thread(target=other)
        t.start()
        t.join(5)
        assert not t.is_alive()
        assert len(observed)==1 and isinstance(observed[0],ArtifactStoreBusy)
        assert artifact_bridge.artifact_gc()["artifact_count"]==0

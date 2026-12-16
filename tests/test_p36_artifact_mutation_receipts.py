"""Confirmed artifact deletion receipts: actual isolated deletion and crash recovery."""
import asyncio
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

import pytest

from artifacts import artifact_bridge as bridge
from artifacts.recovery_journal import InvocationJournal
from runtime.conversation_activity import CURRENT_CONVERSATION_NUMBER
from runtime.task_store import TaskStore
from tooling import local_tools
from tooling.internal_tool_executor import ACTION_LOCAL_TOOLS, EXECUTABLE_LOCAL_TOOLS

RID = "d" * 32


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    import server
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(local_tools, "WORKSPACE", work)
    store = TaskStore(db_path=tmp_path / "tasks.sqlite3")
    monkeypatch.setattr(server, "TASK_STORE", store)
    yield work, store
    store.close()


def exported(work, *, expired=False):
    (work / "sample.txt").write_text("fixture", encoding="utf8")
    artifact = bridge.export_artifact("sample.txt")
    aid = artifact["artifact_id"]
    if expired:
        expire(aid)
    return aid


def expire(aid):
    path = bridge._metadata_path(aid)
    data = json.loads(path.read_text(encoding="utf8"))
    data["expires_at"] = "2000-01-01T00:00:00+00:00"
    path.write_text(json.dumps(data), encoding="utf8")


def interrupted(work):
    aid = exported(work)
    journal = InvocationJournal(work, secrets.token_urlsafe(18))
    try:
        journal.reserve(aid)
        journal.claim(bridge._artifact_dir(aid), aid)
    finally:
        journal.release()
    return aid


def invoke(tool, args, receipt=RID, confirmation="INVOKE"):
    import server
    args = dict(args)
    if receipt is not None:
        args["receipt_id"] = receipt
    return asyncio.run(server.CAPABILITY_BROKER.invoke("core." + tool, args,
        confirmation=confirmation))


def probe(receipt=RID, **paging):
    import server
    return asyncio.run(server.CAPABILITY_BROKER.invoke("core.artifact_mutation_receipt_probe",
        {"task_id": receipt, **paging}))["data"]


def recovery(store, rid=RID):
    return store.get(rid)["artifact_mutation_recovery"]


def test_revoke_actual_and_noop(fixture):
    work, store = fixture
    aid = exported(work)
    out = invoke("artifact_revoke", {"artifact_id": aid})
    assert out["data"]["revoked"]
    assert not bridge._artifact_dir(aid).exists()
    assert (work / "sample.txt").read_text() == "fixture"
    assert recovery(store)["state"] == "targets_verified"
    assert recovery(store)["targets"][0]["stage"] == "absence_verified"
    assert probe()["observations"][0]["observed_state"] == "absent"
    assert invoke("artifact_revoke", {"artifact_id": aid})["data"]["deduplicated"]
    other = "e" * 32
    assert not invoke("artifact_revoke", {"artifact_id": aid}, other)["data"]["revoked"]
    assert recovery(store, other)["targets"][0]["stage"] == "already_absent"


def test_gc_actual_protected_ancestor_and_interrupted(fixture):
    work, store = fixture
    expired = exported(work, expired=True)
    parent = exported(work)
    child = bridge.import_internal_artifact(work / "sample.txt", parent_artifacts=[parent])["artifact_id"]
    expire(parent)
    orphan = interrupted(work)
    preview = invoke("artifact_gc_preview", {}, None, None)["data"]
    assert expired in preview["candidates"] and parent not in preview["candidates"]
    assert bridge._artifact_dir(expired).exists() and bridge._artifact_dir(orphan).exists()
    out = invoke("artifact_gc", {"recover_interrupted": True})["data"]
    assert out["removed_count"] == 1 and out["interrupted_recovery"]["removed_count"] == 1
    assert all(bridge._artifact_dir(i).exists() for i in (parent, child))
    assert all(not bridge._artifact_dir(i).exists() for i in (expired, orphan))
    evidence = recovery(store)
    assert evidence["state"] == "targets_verified"
    assert {x["artifact_id"]: x["kind"] for x in evidence["targets"]} == {expired: "expired", orphan: "interrupted"}
    assert all(x["observed_state"] == "absent" for x in probe()["observations"])
    record = store.get(RID)
    assert "invalid_entries" not in json.dumps(record["result"])
    assert "details_withheld" in json.dumps(record["result"])
    assert json.dumps(str(work))[1:-1] not in json.dumps(record)


@pytest.mark.parametrize("tool,args", [("artifact_gc", {"recover_interrupted": False}),
                                      ("artifact_revoke", {"artifact_id": "a" * 32})])
def test_confirmation_and_admission(fixture, tool, args):
    _, store = fixture
    with pytest.raises(PermissionError, match="confirmation"):
        invoke(tool, args, confirmation=None)
    assert store.get(RID)["status"] == "error"
    assert tool not in ACTION_LOCAL_TOOLS and tool not in EXECUTABLE_LOCAL_TOOLS
    assert store.execute_synchronous({"tool": tool, "arguments": args}, RID)["status"] == "error"


@pytest.mark.parametrize("point", ["receipt", "preflight", "dispatch"])
def test_persistence_failure_blocks_deletion(fixture, monkeypatch, point):
    work, store = fixture
    aid = exported(work)
    if point == "receipt":
        monkeypatch.setattr(store, "_ensure", lambda: (_ for _ in ()).throw(OSError("db unavailable")))
    else:
        real = bridge._ArtifactMutationReceipt.phase
        def phase(self, name, **data):
            if name == point:
                raise OSError("checkpoint unavailable")
            return real(self, name, **data)
        monkeypatch.setattr(bridge._ArtifactMutationReceipt, "phase", phase)
    assert invoke("artifact_revoke", {"artifact_id": aid})["is_error"]
    assert bridge._artifact_dir(aid).exists()
    if point != "receipt":
        assert recovery(store)["state"] == "not_dispatched"


CHILD = r'''
import asyncio, json, os, sqlite3, sys
from contextlib import closing
from pathlib import Path
sys.path.insert(0, str(Path.cwd()/"src"))
work, db = map(Path, sys.argv[1:3])
os.environ["AGENT_WORKSPACES_CONFIG"] = str(work.parent/"roots.yaml")
import server
from tooling import local_tools
from artifacts import artifact_bridge as bridge
from runtime.task_store import TaskStore
local_tools.WORKSPACE = work
local_tools.PLA_ROOT = work.parent
server.TASK_STORE = TaskStore(db_path=db)
tool, args, target, point = sys.argv[3], json.loads(sys.argv[4]), sys.argv[5], sys.argv[6]
assert bridge._artifact_dir(target).is_relative_to(work)
real_phase = bridge._ArtifactMutationReceipt.phase
def phase(self, name, **data):
    aimed = data.get("artifact_id") == target
    if aimed and point == "before_dispatch" and name == "dispatch":
        os._exit(37)
    real_phase(self, name, **data)
    if aimed and ((point == "after_returned" and name == "returned") or
                 (point == "after_verified" and name == "verified")):
        os._exit(37)
bridge._ArtifactMutationReceipt.phase = phase
real_delete = bridge.shutil.rmtree
def delete(path, *a, **kw):
    path = Path(path)
    assert path.parent == work/bridge.STORE_DIRNAME
    with closing(sqlite3.connect(db)) as c:
        assert c.execute("SELECT count(*) FROM task_sync_receipts WHERE task_id=?", ("d"*32,)).fetchone()[0] == 1
        assert c.execute("SELECT stage FROM task_artifact_targets WHERE task_id=? AND artifact_id=?",
                         ("d"*32,path.name)).fetchone()[0] == "dispatch_uncertain"
    real_delete(path, *a, **kw)
    if path.name == target and point == "after_delete":
        os._exit(37)
bridge.shutil.rmtree = delete
asyncio.run(server.CAPABILITY_BROKER.invoke("core."+tool, {**args,"receipt_id":"d"*32}, confirmation="INVOKE"))
'''


@pytest.mark.parametrize("mode", ["revoke", "gc", "recovery"])
@pytest.mark.parametrize("point,stage,absent", [
    ("before_dispatch", "planned", False),
    ("after_delete", "dispatch_uncertain", True),
    ("after_returned", "deletion_returned_unverified", True),
    ("after_verified", "absence_verified", True),
])
def test_real_crash_and_no_replay(fixture, monkeypatch, mode, point, stage, absent):
    import server
    work, _ = fixture
    if mode == "revoke":
        target = exported(work)
        tool, args, prior, later = "artifact_revoke", {"artifact_id": target}, None, None
    elif mode == "gc":
        prior, target, later = sorted(exported(work, expired=True) for _ in range(3))
        tool, args = "artifact_gc", {"recover_interrupted": False}
    else:
        prior, target, later = exported(work, expired=True), interrupted(work), None
        tool, args = "artifact_gc", {"recover_interrupted": True}
    db = work.parent / "crash.sqlite3"
    code = subprocess.run([sys.executable, "-c", CHILD, str(work), str(db), tool, json.dumps(args), target, point],
                          timeout=60)
    assert code.returncode == 37
    assert bridge._artifact_dir(target).exists() is (not absent)
    if prior:
        assert not bridge._artifact_dir(prior).exists()
    if later:
        assert bridge._artifact_dir(later).exists()
    store = TaskStore(db_path=db)
    monkeypatch.setattr(server, "TASK_STORE", store)
    try:
        assert store.get(RID)["status"] == "failed"
        evidence = recovery(store)
        rows = {x["artifact_id"]: x for x in evidence["targets"]}
        assert rows[target]["stage"] == stage
        if prior:
            assert rows[prior]["stage"] == "absence_verified"
        if later:
            assert rows[later]["stage"] == "planned"
        if mode == "recovery":
            assert evidence["state"] == "recovery_scan_uncertain"
        observed = {x["artifact_id"]: x["observed_state"] for x in probe()["observations"]}
        assert observed[target] == ("absent" if absent else "present_same_directory")
        assert invoke(tool, args)["data"]["deduplicated"]
        assert bridge._artifact_dir(target).exists() is (not absent)
        assert store.get(RID)["status"] == "failed"
    finally:
        store.close()


def test_partial_rmtree_and_current_directory_observation(fixture, monkeypatch):
    work, store = fixture
    aid = exported(work)
    def partial(path, **kw):
        (path / "payload").unlink()
        raise OSError("injected partial deletion " + str(work))
    monkeypatch.setattr(bridge.shutil, "rmtree", partial)
    assert invoke("artifact_revoke", {"artifact_id": aid})["is_error"]
    assert recovery(store)["targets"][0]["stage"] == "dispatch_uncertain"
    assert probe()["observations"][0]["observed_state"] == "present_same_directory"
    assert not (bridge._artifact_dir(aid) / "payload").exists()
    assert json.dumps(str(work))[1:-1] not in json.dumps(store.get(RID))


def test_rmtree_return_without_absence_is_not_success(fixture, monkeypatch):
    work, store = fixture
    aid = exported(work)
    monkeypatch.setattr(bridge.shutil, "rmtree", lambda *a, **kw: None)
    assert invoke("artifact_revoke", {"artifact_id": aid})["is_error"]
    assert recovery(store)["targets"][0]["stage"] == "deletion_returned_unverified"
    assert probe()["observations"][0]["observed_state"] == "present_same_directory"


def test_target_replaced_after_dispatch_checkpoint_blocks_delete(fixture, monkeypatch):
    work, store = fixture
    aid = exported(work)
    old = work / "saved_original"
    target = bridge._artifact_dir(aid)
    phase_real = bridge._ArtifactMutationReceipt.phase
    def phase(self, name, **data):
        phase_real(self, name, **data)
        if name == "dispatch":
            target.rename(old)
            target.mkdir()
            (target / "unrelated.txt").write_text("preserve", encoding="utf8")
    monkeypatch.setattr(bridge._ArtifactMutationReceipt, "phase", phase)
    assert invoke("artifact_revoke", {"artifact_id": aid})["is_error"]
    assert (target / "unrelated.txt").read_text() == "preserve"
    assert (old / "payload").exists()
    assert recovery(store)["targets"][0]["stage"] == "dispatch_uncertain"
    assert probe()["observations"][0]["observed_state"] == "present_other_directory"


def test_dedup_does_not_recompute_gc_candidates(fixture):
    work, store = fixture
    first = exported(work, expired=True)
    orphan = interrupted(work)
    assert invoke("artifact_gc", {})["data"]["removed_count"] == 1
    second = exported(work, expired=True)
    assert invoke("artifact_gc", {})["data"]["deduplicated"]
    assert invoke("artifact_gc", {"recover_interrupted": True})["is_error"]
    assert not bridge._artifact_dir(first).exists()
    assert bridge._artifact_dir(second).exists() and bridge._artifact_dir(orphan).exists()
    assert recovery(store)["total_targets"] == 1


def test_recovery_checkpoint_failure_aborts_scan(fixture, monkeypatch):
    work, store = fixture
    targets = [interrupted(work), interrupted(work)]
    real_event = store._event
    def event(task_id, kind, data):
        if kind == "artifact_mutation_checkpoint" and data["phase"] == "dispatch":
            raise OSError("simulated storage failure")
        real_event(task_id, kind, data)
    monkeypatch.setattr(store, "_event", event)
    assert invoke("artifact_gc", {"recover_interrupted": True})["is_error"]
    assert all(bridge._artifact_dir(i).exists() for i in targets)
    evidence = recovery(store)
    assert evidence["state"] == "recovery_scan_uncertain"
    assert evidence["total_targets"] == 1
    assert evidence["targets"][0]["stage"] == "planned"


def test_recovery_cleanup_failure_marks_partial(fixture, monkeypatch):
    work, store = fixture
    aid = interrupted(work)
    def failed(*a, **kw):
        raise OSError("injected")
    monkeypatch.setattr(bridge.shutil, "rmtree", failed)
    result = invoke("artifact_gc", {"recover_interrupted": True})
    assert result["data"]["status"] == "partial"
    assert store.get(RID)["status"] == "failed"
    assert recovery(store)["recovery_cleanup_failures"] == 1
    assert recovery(store)["targets"][0]["stage"] == "dispatch_uncertain"
    assert probe()["observations"][0]["artifact_id"] == aid


def test_truncated_recovery_scan_never_claims_completion(fixture, monkeypatch):
    _, store = fixture
    monkeypatch.setattr(bridge, "inspect_recovery", lambda *a, **kw: {"records": [], "removed_count": 0, "truncated": True})
    assert invoke("artifact_gc", {"recover_interrupted": True})["data"]["status"] == "partial"
    assert recovery(store)["state"] == "scan_incomplete"


def test_probe_no_creation_conversation_and_store_identity(fixture, monkeypatch):
    work, store = fixture
    aid = exported(work)
    invoke("artifact_revoke", {"artifact_id": aid})
    token = CURRENT_CONVERSATION_NUMBER.set(9876)
    try:
        assert probe()["status"] == "error"
    finally:
        CURRENT_CONVERSATION_NUMBER.reset(token)
    lock = work / ".artifact_store.lock"
    lock.unlink()
    assert probe()["status"] == "blocked" and not lock.exists()
    old = work / "old_store"
    (work / bridge.STORE_DIRNAME).rename(old)
    bridge._store_root()
    lock.write_bytes(b"1")
    assert probe()["status"] == "blocked"


def test_probe_pages_full_manifest_beyond_event_retention(fixture):
    work, store = fixture
    root = bridge._store_root()
    ids = [f"fixture_{i:03}" for i in range(103)]
    for aid in ids:
        directory = root / aid
        directory.mkdir()
        (directory / "metadata.json").write_text(json.dumps({"artifact_id": aid,
            "expires_at": "2000-01-01T00:00:00+00:00"}), encoding="utf8")
    assert invoke("artifact_gc", {})["data"]["removed_count"] == 103
    evidence = recovery(store)
    assert evidence["total_targets"] == 103 and evidence["next_target_offset"] == 100
    assert evidence["target_counts"] == {"absence_verified": 103}
    assert [x["artifact_id"] for x in probe()["observations"]] == ids[:100]
    page = probe(target_offset=100)
    assert page["next_target_offset"] is None
    assert [x["artifact_id"] for x in page["observations"]] == ids[100:]
    assert store.get(RID, cursor=0)["dropped_through_cursor"] > 0

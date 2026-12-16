"""P32: predispatch receipts for the explicit low-frequency Core writes."""
import asyncio
from hashlib import sha256
import sqlite3
import subprocess
import sys

import pytest

from capabilities.core_capabilities import core_local_tool_descriptors
from runtime.runtime_context import CURRENT
from runtime.sync_receipt import supports_local_receipt
from runtime.task_store import TaskStore
from tooling import local_tools

RID = "a" * 32
HEAD = "b" * 40
CHECKS = [{"id": "tests", "description": "PRIVATE_check", "evidence_kinds": ["test"]}]
MATRIX = [
    ("file_operation", {"operation": "move", "source": "a", "destination": "b"},
     {"operation", "source", "destination"}),
    ("git_stage", {"changes": [{"path": "a", "expected_sha256": "c"*64}], "expected_head": HEAD},
     {"changes", "expected_head"}),
    ("git_remove", {"paths": ["a"], "expected_head": HEAD}, {"paths", "expected_head"}),
    ("git_commit", {"paths": ["a"], "expected_head": HEAD, "message": "PRIVATE_message"},
     {"paths", "expected_head"}),
    ("project_state_init", {"project_path": ".", "project_name": "PRIVATE_name", "objective": "PRIVATE_objective"},
     {"project_path"}),
    ("project_state_update", {"expected_revision": 1, "objective": "PRIVATE_objective", "lifecycle": "computed"},
     {"expected_revision", "lifecycle"}),
    ("project_checkpoint", {"expected_revision": 1, "label": "PRIVATE_label", "summary": "PRIVATE_summary"},
     {"expected_revision"}),
    ("project_decision_record", {"expected_revision": 1, "title": "PRIVATE_title", "decision": "PRIVATE_decision", "rationale": "PRIVATE_rationale"},
     {"expected_revision"}),
    ("project_evidence_record", {"expected_revision": 1, "kind": "test", "status": "pass", "summary": "PRIVATE_summary", "source": "PRIVATE_source"},
     {"expected_revision", "kind", "status"}),
    ("project_acceptance_set", {"title": "PRIVATE_title", "checks": CHECKS, "expected_state_revision": 1, "expected_contract_revision": 0},
     {"expected_state_revision", "expected_contract_revision"}),
    ("project_acceptance_evaluate", {"bindings": [{"check_id": "tests", "evidence_ids": ["PRIVATE_evidence"]}], "expected_state_revision": 1, "expected_contract_revision": 1},
     {"expected_state_revision", "expected_contract_revision"}),
]


def invoke(name, args, rid=None):
    import server
    return asyncio.run(server.CAPABILITY_BROKER.invoke("core." + name,
        {**args, **({"receipt_id": rid} if rid else {})}))


def completed(name, args, rid=None):
    import server
    out = invoke(name, args, rid)
    assert not out["is_error"], out
    receipt = out["meta"]["execution_receipt"]
    assert receipt["retry_safe"] is False and receipt["task_status"] == "completed"
    if rid:
        assert receipt["task_id"] == rid
    state = server.TASK_STORE.get(receipt["task_id"])
    assert state["synchronous_receipt"] and state["result"]["result"] == out["data"]
    return out["data"]


@pytest.mark.parametrize("name,args,retained", MATRIX, ids=[m[0] for m in MATRIX])
def test_each_core_write_commits_receipt_before_dispatch(name, args, retained, monkeypatch, tmp_path):
    import server
    calls = []
    def native(**kw):
        with sqlite3.connect(tmp_path / "server-state" / "tasks.sqlite3") as db:
            assert db.execute("SELECT status FROM tasks WHERE task_id=?", (RID,)).fetchone() == ("running",)
            assert db.execute("SELECT COUNT(*) FROM task_sync_receipts WHERE task_id=?", (RID,)).fetchone() == (1,)
        assert CURRENT.get().task_id == RID
        calls.append(kw)
        return {"status": "completed", "example": "original"}
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, name, native)
    assert completed(name, args, RID) == {"status": "completed", "example": "original"}
    state = server.TASK_STORE.get(RID)
    assert state["request"]["arguments"] == {k: args[k] for k in retained}
    assert "PRIVATE_" not in str(state["request"])
    duplicate = invoke(name, args, RID)
    assert duplicate["is_error"] and duplicate["data"]["deduplicated"]
    assert calls == [args]
    omitted = set(args) - retained
    if omitted:
        key = sorted(omitted)[0]
        replacement = (args[key] + "_changed" if isinstance(args[key], str)
                       else [{**args[key][0], **({"description": "changed"} if key == "checks"
                                               else {"evidence_ids": ["changed"]})}])
        conflict = invoke(name, {**args, key: replacement}, RID)
        assert conflict["is_error"] and conflict["data"]["error"]["type"] == "TaskRequestConflict"
        assert calls == [args]


def test_descriptor_scope_and_original_policy():
    import server
    # P33 admits the verifier only after adding its dedicated promotion journal.
    names = {item[0] for item in MATRIX} | {"project_verify_acceptance"}
    old = {d.remote_name: d for d in core_local_tool_descriptors()}
    new = {d.remote_name: d for d in core_local_tool_descriptors(receipts=True)}
    assert {name for name, d in new.items() if "receipt_id" in d.input_schema["properties"]} == names
    for name, d in new.items():
        assert "receipt_id" not in old[name].input_schema["properties"]
        assert d.risk_level == old[name].risk_level
        assert d.requires_confirmation == old[name].requires_confirmation
        assert d.requires_transaction == old[name].requires_transaction
        assert d.input_schema.get("required") == old[name].input_schema.get("required")
        assert supports_local_receipt(name, d.risk_level) == (name in names)
        described = server.CAPABILITY_REGISTRY.describe("core." + name)
        assert ("receipt_id" in described["input_schema"]["properties"]) == (name in names)
    assert not supports_local_receipt("file_operation", "read")
    for name in ["git_tag", "git_push", "workspace_root_upsert",
                 "workspace_root_remove", "artifact_gc", "artifact_revoke", "artifact_materialize", "http_download",
                 "git_refresh_index", "workspace_index_init", "workspace_index_refresh"]:
        assert not supports_local_receipt(name)
        described = server.CAPABILITY_REGISTRY.describe("core." + name)
        # P34-P38 keep specialized admission paths.
        assert ("receipt_id" in described["input_schema"]["properties"]) == (name in {
            "git_tag", "git_push", "workspace_root_upsert", "workspace_root_remove", "artifact_gc", "artifact_revoke",
            "artifact_materialize", "http_download", "git_refresh_index", "workspace_index_init", "workspace_index_refresh"})


def test_storage_unavailable_prevents_new_core_action(monkeypatch):
    import server
    def unavailable(*args, **kwargs):
        raise OSError("injected receipt write failure")
    monkeypatch.setattr(server.TASK_STORE, "_ensure", unavailable)
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "file_operation",
                        lambda **kw: pytest.fail("dispatched without receipt"))
    out = invoke("file_operation", {"operation": "mkdir", "destination": "new"}, RID)
    assert out["is_error"] and out["data"]["request_submitted"] is False


def test_core_request_id_is_not_silently_discarded(monkeypatch):
    import server
    def commit(message, paths, expected_head):
        pytest.fail("unknown native argument was silently discarded")
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "git_commit", commit)
    with pytest.raises(TypeError, match="request_id"):
        invoke("git_commit", {"message": "not executed", "paths": ["a"],
                              "expected_head": HEAD, "request_id": "b"*32}, RID)
    assert server.TASK_STORE.get(RID)["status"] == "failed"


def test_public_mcp_core_receipt_lookup_on_both_paths(tmp_path, monkeypatch):
    import server
    from fastmcp import Client
    workspace = tmp_path / "work"
    workspace.mkdir()
    monkeypatch.setattr(local_tools, "WORKSPACE", workspace)
    async def run():
        async with Client(server.mcp) as client:
            async def call(name, args):
                result = await client.call_tool(name, args, meta={"openai/session":"test_p32_core_receipts.py-owner"})
                assert not result.is_error, result
                return result.data
            described = await call("capability_describe", {"capability_id": "core.file_operation"})
            assert "receipt_id" in described["input_schema"]["properties"]
            out = await call("capability_invoke", {"capability_id": "core.file_operation", "arguments": {
                "operation": "mkdir", "destination": "created", "receipt_id": RID}})
            assert out["meta"]["execution_receipt"]["task_id"] == RID
            top = await call("task_result", {"task_id": RID})
            routed = await call("capability_invoke", {"capability_id": "runtime.task_result", "arguments": {"task_id": RID}})
            assert top == routed["data"] and top["result"]["result"] == out["data"]
    asyncio.run(run())
    assert (workspace / "created").is_dir()


@pytest.mark.parametrize("name", ["git_tag", "git_push", "project_state_get"])
def test_task_store_admission_stays_explicit(name):
    store = TaskStore()
    try:
        out = store.execute_synchronous({"tool": name, "arguments": {}}, RID)
        assert out["error"]["type"] == "ValidationError"
        assert store._db.execute("SELECT COUNT(*) FROM task_sync_receipts").fetchone()[0] == 0
    finally:
        store.close()


def test_real_file_move_and_overwrite_guard(tmp_path, monkeypatch):
    import server
    workspace = tmp_path / "work"
    workspace.mkdir()
    monkeypatch.setattr(local_tools, "WORKSPACE", workspace)
    (workspace / "a.txt").write_text("original")
    args = {"operation": "move", "source": "a.txt", "destination": "b.txt"}
    completed("file_operation", args, RID)
    assert not (workspace / "a.txt").exists()
    assert (workspace / "b.txt").read_text() == "original"
    (workspace / "a.txt").write_text("new file")
    assert invoke("file_operation", args, RID)["data"]["deduplicated"]
    assert (workspace / "a.txt").read_text() == "new file"
    with pytest.raises((ValueError, FileExistsError)):
        invoke("file_operation", args, "b"*32)
    assert server.TASK_STORE.get("b"*32)["status"] == "failed"
    assert (workspace / "b.txt").read_text() == "original"


def test_real_move_crash_after_effect_no_replay(tmp_path, monkeypatch):
    path, workspace = tmp_path / "tasks.db", tmp_path / "work"
    workspace.mkdir()
    (workspace / "source.txt").write_text("original")
    code = r'''
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'src'))
from runtime.task_store import TaskStore
from tooling import local_tools
local_tools.WORKSPACE = Path(sys.argv[2]).resolve()
original = local_tools.LOCAL_TOOL_FUNCTIONS['file_operation']
def move(**args):
    original(**args)
    os._exit(37)
local_tools.LOCAL_TOOL_FUNCTIONS['file_operation'] = move
TaskStore(db_path=sys.argv[1]).execute_synchronous({'tool':'file_operation','arguments':
    {'operation':'move','source':'source.txt','destination':'target.txt'}}, 'a'*32)
'''
    assert subprocess.run([sys.executable, "-c", code, str(path), str(workspace)], timeout=20).returncode == 37
    assert not (workspace / "source.txt").exists()
    assert (workspace / "target.txt").read_text() == "original"
    (workspace / "source.txt").write_text("must remain")
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "file_operation", lambda **kw: pytest.fail("replayed"))
    store = TaskStore(db_path=path)
    try:
        state = store.get(RID)
        args = {"operation": "move", "source": "source.txt", "destination": "target.txt"}
        assert state["status"] == "failed" and state["error"]["type"] == "TaskInterruptedByRestart"
        assert state["request"]["arguments"] == args
        assert store.execute_synchronous({"tool": "file_operation", "arguments": args}, RID)["deduplicated"]
        assert (workspace / "source.txt").read_text() == "must remain"
    finally:
        store.close()


def test_nested_git_runner_does_not_turn_interrupted_parent_into_success(tmp_path, monkeypatch):
    path = tmp_path / "tasks.db"
    code = r'''
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'src'))
from runtime.task_store import TaskStore
from runtime.runtime_context import observe
from tooling import local_tools
def git_commit(**args):
    observe('execution_started', backend_preference='production_runner', execution_request_id='b'*32)
    os._exit(37)
local_tools.LOCAL_TOOL_FUNCTIONS['git_commit'] = git_commit
TaskStore(db_path=sys.argv[1]).execute_synchronous({'tool':'git_commit','arguments':
    {'message':'private','paths':['file.txt'],'expected_head':'c'*40}}, 'a'*32)
'''
    assert subprocess.run([sys.executable, "-c", code, str(path)], timeout=20).returncode == 37
    from execution import execution_runner_runtime as runner
    monkeypatch.setattr(runner, "execution_runner_result", lambda *a: pytest.fail("child result mistaken for parent"))
    store = TaskStore(db_path=path)
    try:
        state = store.get(RID)
        assert state["status"] == "failed" and state["error"]["type"] == "TaskInterruptedByRestart"
        assert "execution_recovery" not in state
        assert state["request"]["arguments"] == {"paths": ["file.txt"], "expected_head": "c"*40}
    finally:
        store.close()


def test_real_git_staging_commit_and_remove_guards(tmp_path, monkeypatch):
    import server
    workspace = tmp_path / "work"
    workspace.mkdir()
    monkeypatch.setattr(local_tools, "WORKSPACE", workspace)
    git = local_tools.shutil.which("git")
    if not git:
        pytest.skip("git executable unavailable")
    def cmd(*args):
        return subprocess.run([git, *args], cwd=workspace, check=True, capture_output=True, text=True).stdout.strip()
    cmd("init", "-q")
    cmd("config", "user.name", "PLA Test")
    cmd("config", "user.email", "pla@example.invalid")
    tracked = workspace / "tracked.txt"
    tracked.write_bytes(b"one\n")
    cmd("add", "tracked.txt")
    cmd("commit", "-qm", "initial")
    head = cmd("rev-parse", "HEAD")
    tracked.write_bytes(b"two\n")
    stage = {"changes": [{"path": "tracked.txt", "expected_sha256": sha256(tracked.read_bytes()).hexdigest()}],
             "expected_head": head}
    completed("git_stage", stage, RID)
    assert invoke("git_stage", stage, RID)["data"]["deduplicated"]
    commit = {"message": "SECRET commit text", "paths": ["tracked.txt"], "expected_head": head}
    completed("git_commit", commit, "b"*32)
    after = cmd("rev-parse", "HEAD")
    assert head != after and cmd("rev-list", "--count", "HEAD") == "2"
    assert invoke("git_commit", commit, "b"*32)["data"]["deduplicated"]
    assert cmd("rev-parse", "HEAD") == after
    assert "message" not in server.TASK_STORE.get("b"*32)["request"]["arguments"]
    with pytest.raises(ValueError):
        invoke("git_stage", stage, "c"*32)
    assert server.TASK_STORE.get("c"*32)["status"] == "failed"
    tracked.unlink()
    remove = {"paths": ["tracked.txt"], "expected_head": after}
    completed("git_remove", remove, "d"*32)
    assert invoke("git_remove", remove, "d"*32)["data"]["deduplicated"]
    assert cmd("diff", "--cached", "--name-status") == "D\ttracked.txt"


def test_real_project_governance_retains_cas_and_unverified_semantics(tmp_path, monkeypatch):
    import server
    workspace = tmp_path / "work"
    workspace.mkdir()
    monkeypatch.setattr(local_tools, "WORKSPACE", workspace)
    completed("project_state_init", {"project_name": "P32"})
    completed("project_state_update", {"expected_revision": 1, "current_phase": "testing"})
    completed("project_checkpoint", {"expected_revision": 2, "label": "test", "summary": "P32"})
    decision = {"expected_revision": 2, "title": "P32", "decision": "record once", "rationale": "dedup"}
    completed("project_decision_record", decision, RID)
    log = workspace / ".project-agent" / "DECISIONS.md"
    before = log.read_bytes()
    assert invoke("project_decision_record", decision, RID)["data"]["deduplicated"]
    assert log.read_bytes() == before
    evidence = {"expected_revision": 2, "kind": "test", "status": "pass", "summary": "Tested", "source": "pytest"}
    recorded = completed("project_evidence_record", evidence, "b"*32)["evidence"]
    assert invoke("project_evidence_record", evidence, "b"*32)["data"]["deduplicated"]
    assert len((workspace / ".project-agent" / "EVIDENCE.jsonl").read_text(encoding="utf8").splitlines()) == 1
    completed("project_acceptance_set", {"title": "P32", "checks": CHECKS,
              "expected_state_revision": 2, "expected_contract_revision": 0})
    evaluation = completed("project_acceptance_evaluate", {
        "bindings": [{"check_id": "tests", "evidence_ids": [recorded["evidence_id"]]}],
        "expected_state_revision": 2, "expected_contract_revision": 1}, "c"*32)["evaluation"]
    assert evaluation["acceptance_status"] == "pass" and evaluation["verification_status"] == "unverified"
    assert local_tools.project_state_get()["state"]["lifecycle"] == "candidate"
    with pytest.raises(ValueError, match="changed since inspection"):
        invoke("project_state_update", {"expected_revision": 1, "current_phase": "stale"}, "d"*32)
    assert server.TASK_STORE.get("d"*32)["status"] == "failed"
    assert local_tools.project_state_get()["state"]["revision"] == 2


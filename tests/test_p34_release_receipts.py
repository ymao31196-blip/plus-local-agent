"""P34: real confirmation-gated release receipts and isolated Git crash probes."""
import asyncio
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from runtime.task_store import TaskStore
from tooling import local_tools

RID = "d" * 32


def git(cwd, *args, check=True):
    return subprocess.run(["git", *args], cwd=cwd, check=check, capture_output=True,
                          text=True, encoding="utf8").stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    import server
    work = tmp_path / "release"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "user.name", "PLA fixture")
    git(work, "config", "user.email", "fixture@example.invalid")
    (work / "file.txt").write_text("proof\n")
    git(work, "add", "file.txt")
    git(work, "commit", "-qm", "fixture")
    fetch = tmp_path / "fetch.git"
    push = tmp_path / "push.git"
    git(tmp_path, "init", "-q", "--bare", str(fetch))
    git(tmp_path, "init", "-q", "--bare", str(push))
    git(work, "remote", "add", "origin", str(fetch))
    git(work, "remote", "set-url", "--push", "origin", str(push))
    monkeypatch.setattr(local_tools, "PLA_ROOT", work)
    store = TaskStore(db_path=tmp_path / "tasks.sqlite3")
    monkeypatch.setattr(server, "TASK_STORE", store)
    yield work, fetch, push, git(work, "rev-parse", "HEAD"), store
    store.close()


def invoke(tool, args, *, confirmation="INVOKE", receipt=RID):
    import server
    all_args = dict(args)
    if receipt is not None:
        all_args["receipt_id"] = receipt
    return asyncio.run(server.CAPABILITY_BROKER.invoke("core." + tool, all_args,
        confirmation=confirmation))


def probe():
    import server
    return asyncio.run(server.CAPABILITY_BROKER.invoke("core.git_release_probe", {"task_id": RID}))["data"]


def args_for(tool, head):
    return {"tag": "v-test", "expected_head": head} if tool == "git_tag" else {
        "remote": "origin", "branch": "main", "expected_head": head}


def ref_for(tool):
    return "refs/tags/v-test" if tool == "git_tag" else "refs/heads/main"


def test_push_uses_pushurl_exact_refs_and_dedup(repo):
    work, fetch, push, head, store = repo
    assert invoke("git_tag", args_for("git_tag", head), receipt="e"*32)["data"]["status"] == "completed"
    request = {**args_for("git_push", head), "tags": ["v-test"]}
    result = invoke("git_push", request)
    assert result["data"]["verified_remote_refs"] == {"refs/heads/main": head, "refs/tags/v-test": head}
    assert result["meta"]["execution_receipt"]["task_id"] == RID
    assert git(push, "rev-parse", "refs/heads/main") == head
    assert git(push, "rev-parse", "refs/tags/v-test") == head
    assert not git(fetch, "show-ref", check=False)
    state = store.get(RID)
    assert state["status"] == "completed"
    assert state["git_release_recovery"]["state"] == "refs_verified"
    serialized = json.dumps(store.get(RID, cursor=0)).replace("\\\\", "\\").replace("\\", "/").casefold()
    assert str(push).replace("\\", "/").casefold() not in serialized
    assert probe()["matches_expected"] is True
    assert invoke("git_push", request)["data"]["deduplicated"]
    assert invoke("git_push", {**request, "tags": []})["data"]["error"]["type"] == "TaskRequestConflict"


@pytest.mark.parametrize("tool", ["git_tag", "git_push"])
def test_confirmation_and_receipt_admission(repo, tool):
    work, fetch, push, head, store = repo
    with pytest.raises(PermissionError, match="requires confirmation"):
        invoke(tool, args_for(tool, head), confirmation=None)
    assert store.get(RID)["error"]["type"] == "TaskNotFound"
    assert store.execute_synchronous({"tool": tool, "arguments": args_for(tool, head)}, RID)["error"]["type"] == "ValidationError"
    assert not git(push, "show-ref", check=False)
    assert not git(work, "tag", "--list")


@pytest.mark.parametrize("kind", ["mirror", "multiple", "annotated", "dirty", "stale"])
def test_release_preflight_rejects_unsafe_requests(repo, kind):
    work, fetch, push, head, store = repo
    request = args_for("git_push", head)
    if kind == "mirror":
        git(work, "config", "remote.origin.mirror", "true")
    elif kind == "multiple":
        git(work, "remote", "set-url", "--add", "--push", "origin", str(fetch))
    elif kind == "annotated":
        git(work, "tag", "-am", "not lightweight", "v-test")
        request["tags"] = ["v-test"]
    elif kind == "dirty":
        (work / "dirty.txt").write_text("dirty")
    else:
        request["expected_head"] = "0"*len(head)
    result = invoke("git_push", request)
    assert result["data"]["status"] == "error"
    assert store.get(RID)["git_release_recovery"]["state"] == "not_dispatched"
    assert not git(push, "show-ref", check=False)
    assert not git(fetch, "show-ref", check=False)


@pytest.mark.parametrize("tool", ["git_tag", "git_push"])
def test_database_failure_prevents_release_dispatch(repo, tool, monkeypatch):
    work, fetch, push, head, store = repo
    def unavailable():
        raise OSError("injected unavailable receipt store")
    monkeypatch.setattr(store, "_ensure", unavailable)
    result = invoke(tool, args_for(tool, head))
    assert result["data"]["request_submitted"] is False
    assert not git(push, "show-ref", check=False)
    assert not git(work, "tag", "--list")


CHILD = r'''
import asyncio, json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / "src"))
from tooling import local_tools
from runtime.task_store import TaskStore
import server
local_tools.PLA_ROOT = Path(sys.argv[1]).resolve()
server.TASK_STORE = TaskStore(db_path=sys.argv[2])
tool, args, point = sys.argv[3], json.loads(sys.argv[4]), sys.argv[5]
real_phase = local_tools._release_phase
def phase(name, **data):
    if point == "before_dispatch" and name == "dispatch":
        os._exit(37)
    real_phase(name, **data)
    if point == "after_verified" and name == "verified":
        os._exit(37)
local_tools._release_phase = phase
real = local_tools._git_run
def run(directory, args, **kwargs):
    if args[0] in {"push", "update-ref"}:
        # An independent SQLite reader sees durable identity before dispatch.
        import sqlite3
        with sqlite3.connect(sys.argv[2]) as db:
            assert db.execute("SELECT count(*) FROM task_sync_receipts WHERE task_id=?", ("d"*32,)).fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM task_git_release_phases WHERE task_id=? AND phase='dispatch'", ("d"*32,)).fetchone()[0] == 1
        result = real(directory, args, **kwargs)
        if point == "after_command":
            assert result.returncode == 0
            os._exit(37)
        return result
    return real(directory, args, **kwargs)
local_tools._git_run = run
asyncio.run(server.CAPABILITY_BROKER.invoke("core." + tool, {**args, "receipt_id":"d"*32}, confirmation="INVOKE"))
'''


@pytest.mark.parametrize("tool", ["git_tag", "git_push"])
@pytest.mark.parametrize("point,state,committed", [
    ("before_dispatch", "not_dispatched", False),
    ("after_command", "dispatch_uncertain", True),
    ("after_verified", "refs_verified", True),
])
def test_abrupt_exit_recovery(repo, tool, point, state, committed, monkeypatch):
    import server
    work, fetch, push, head, original = repo
    db = work.parent / "crash.sqlite3"
    args = args_for(tool, head)
    out = subprocess.run([sys.executable, "-c", CHILD, str(work), str(db), tool,
                          json.dumps(args), point], timeout=45)
    assert out.returncode == 37
    store = TaskStore(db_path=db)
    monkeypatch.setattr(server, "TASK_STORE", store)
    try:
        record = store.get(RID)
        assert record["status"] == "failed"
        assert record["git_release_recovery"]["state"] == state
        ref = ref_for(tool)
        observed = git(work if tool == "git_tag" else push, "show-ref", "--hash", "--verify", ref, check=False)
        assert (observed == head) == committed
        assert probe()["matches_expected"] is committed
        retry = invoke(tool, args)
        assert retry["data"]["deduplicated"]
        assert store.get(RID)["status"] == "failed"
        if tool == "git_push":
            git(work, "remote", "set-url", "--push", "origin", str(fetch))
            assert probe()["status"] == "blocked"
            assert not git(fetch, "show-ref", check=False)
    finally:
        store.close()


def test_remote_verify_failure_does_not_erase_successful_push(repo, monkeypatch):
    work, fetch, push, head, store = repo
    def fail(*args, **kwargs):
        raise RuntimeError("injected loss of remote verification")
    monkeypatch.setattr(local_tools, "_release_remote_refs", fail)
    result = invoke("git_push", args_for("git_push", head))
    assert result["data"]["status"] == "error"
    assert result["meta"]["execution_receipt"]["task_status"] == "failed"
    assert store.get(RID)["git_release_recovery"]["state"] == "command_returned_unverified"
    assert git(push, "rev-parse", "refs/heads/main") == head


def test_non_fast_forward_is_not_forced(repo):
    work, fetch, push, head, store = repo
    # Construct a distinct root commit with the same tree and set only the
    # isolated bare target; the confirmed push must not overwrite that ref.
    tree = git(work, "rev-parse", "HEAD^{tree}")
    distinct = git(work, "commit-tree", tree, "-m", "unrelated root")
    git(work, "push", "--no-verify", str(push), f"{distinct}:refs/heads/main")
    result = invoke("git_push", args_for("git_push", head))
    assert result["data"]["status"] == "error"
    assert git(push, "rev-parse", "refs/heads/main") == distinct
    assert store.get(RID)["git_release_recovery"]["state"] == "command_returned_unverified"
    assert probe()["matches_expected"] is False


def test_phases_not_evicted_with_observations(repo):
    work, fetch, push, head, store = repo
    assert invoke("git_tag", args_for("git_tag", head))["data"]["status"] == "completed"
    for i in range(270):
        store._observe(RID, "fixture_event", {"i": i})
    assert store.get(RID)["git_release_recovery"]["state"] == "refs_verified"
    assert probe()["matches_expected"] is True


@pytest.mark.parametrize("tool", ["git_tag", "git_push"])
def test_dispatch_checkpoint_failure_blocks_mutation(repo, tool, monkeypatch):
    from runtime import git_release_checkpoints
    work, fetch, push, head, store = repo
    original = git_release_checkpoints.record
    def fail_dispatch(db, task_id, data, now):
        if data["phase"] == "dispatch":
            raise OSError("injected dispatch checkpoint failure")
        return original(db, task_id, data, now)
    monkeypatch.setattr(git_release_checkpoints, "record", fail_dispatch)
    result = invoke(tool, args_for(tool, head))
    assert result["data"]["status"] == "error"
    state = store.get(RID)["git_release_recovery"]
    assert state["state"] == "not_dispatched"
    assert [p["phase"] for p in state["phases"]] == ["preflight"]
    assert not git(work, "tag", "--list")
    assert not git(push, "show-ref", check=False)

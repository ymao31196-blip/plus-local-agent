"""P31: synchronous receipt intent is durable before any native side effect."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Event

import pytest

from capabilities import native_capabilities as native
from runtime.conversation_activity import CURRENT_CONVERSATION_NUMBER
from runtime.runtime_context import CURRENT, INVOCATION_TRACE, InvocationTrace, observe
from runtime.task_store import TaskStore
from tooling import local_tools

RID = "a" * 32


def batch(*names):
    return {"actions": [{"tool": "write_text", "arguments": {"path": name, "content": name}}
                        for name in names], "stop_on_error": True}


def single(tool="run_process", **args):
    return {"tool": tool, "arguments": args}


def test_receipt_and_action_intent_committed_before_dispatch(tmp_path, monkeypatch):
    path = tmp_path / "tasks.db"
    calls = []
    def write(**kw):
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT status FROM tasks WHERE task_id=?", (RID,)).fetchone() == ("running",)
            assert db.execute("SELECT COUNT(*) FROM task_sync_receipts WHERE task_id=?", (RID,)).fetchone() == (1,)
            states = db.execute("SELECT state FROM task_action_checkpoints WHERE task_id=? ORDER BY action_index", (RID,)).fetchall()
            assert states == [("returned",)] * len(calls) + [("started",)]
        calls.append(kw["path"])
        assert CURRENT.get().task_id == RID
        return {"path": kw["path"]}
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "write_text", write)
    store = TaskStore(db_path=path)
    try:
        out = store.execute_synchronous(batch("a", "b"), RID)
        assert out["status"] == "completed" and out["actions_executed"] == 2
        assert set(out) == {"status", "actions_requested", "actions_executed", "results"}
        assert out.receipt["task_id"] == RID
        state = store.get(RID)
        assert state["synchronous_receipt"] and not state["retry_safe"]
        assert state["result"] == out
        assert state["batch_checkpoint"]["returned_indices"] == [0, 1]
        assert calls == ["a", "b"]
    finally:
        store.close()


@pytest.mark.parametrize("point", ["reserve", "before", "after"])
def test_storage_failure_stops_dispatch(monkeypatch, point):
    seen = []
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "write_text", lambda **kw: seen.append(kw) or {})
    store = TaskStore()
    def fail(*args, **kwargs):
        raise OSError("injected storage failure")
    try:
        if point == "reserve":
            monkeypatch.setattr(store, "_ensure", fail)
        elif point == "before":
            monkeypatch.setattr(store, "_before_action", fail)
        else:
            monkeypatch.setattr(store, "_after_action", fail)
        out = store.execute_synchronous(batch("a", "b"), RID)
        assert out["status"] == "error"
        assert len(seen) == int(point == "after")
        if point == "reserve":
            assert out["request_submitted"] is False
        else:
            progress = store.get(RID)["batch_checkpoint"]
            assert progress["not_started_indices"] == ([0, 1] if point == "before" else [1])
            assert progress["uncertain_indices"] == ([] if point == "before" else [0])
    finally:
        store.close()


def test_crash_after_second_action_effect_recovers_prefix_without_replay(tmp_path):
    path = tmp_path / "tasks.db"
    marker = tmp_path / "effects.txt"
    code = r'''
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'src'))
from runtime.task_store import TaskStore
from tooling import local_tools
def write(path, content):
    with open(sys.argv[2], 'a', encoding='utf8') as f:
        f.write(path + '\n')
    if path == 'b':
        os._exit(37)
    return {'effect': path}
local_tools.LOCAL_TOOL_FUNCTIONS['write_text'] = write
request = {'actions': [{'tool': 'write_text', 'arguments': {'path': n, 'content': n}} for n in 'abc'], 'stop_on_error': True}
TaskStore(db_path=sys.argv[1]).execute_synchronous(request, 'a'*32)
'''
    proc = subprocess.run([sys.executable, "-c", code, str(path), str(marker)], timeout=20)
    assert proc.returncode == 37 and marker.read_text().splitlines() == ["a", "b"]
    store = TaskStore(db_path=path)
    try:
        state = store.get(RID)
        assert state["status"] == "failed" and state["synchronous_receipt"]
        cp_state = state["batch_checkpoint"]
        assert cp_state["returned_indices"] == [0]
        assert cp_state["uncertain_indices"] == [1] and cp_state["not_started_indices"] == [2]
        assert state["result"]["results"][0]["result"] == {"effect": "a"}
        retry = store.execute_synchronous(batch("a", "b", "c"), RID)
        assert retry["status"] == "blocked" and retry["deduplicated"]
        assert marker.read_text().splitlines() == ["a", "b"]
    finally:
        store.close()


def test_crash_after_single_write_has_receipt_and_no_replay(tmp_path, monkeypatch):
    path, marker = tmp_path / "tasks.db", tmp_path / "effect.txt"
    code = r'''
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'src'))
from runtime.task_store import TaskStore
from tooling import local_tools
def write(path, content):
    Path(path).write_text(content)
    os._exit(37)
local_tools.LOCAL_TOOL_FUNCTIONS['write_text'] = write
TaskStore(db_path=sys.argv[1]).execute_synchronous({'tool':'write_text','arguments':{'path':sys.argv[2],'content':'private'}},'a'*32)
'''
    assert subprocess.run([sys.executable, "-c", code, str(path), str(marker)], timeout=20).returncode == 37
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "write_text", lambda **kw: pytest.fail("replayed"))
    store = TaskStore(db_path=path)
    try:
        state = store.get(RID)
        assert marker.read_text() == "private"
        assert state["status"] == "failed" and state["error"]["type"] == "TaskInterruptedByRestart"
        assert state["request"]["arguments_redacted"] and "content" not in state["request"]["arguments"]
        assert store.execute_synchronous(single("write_text", path=str(marker), content="private"), RID)["deduplicated"]
        assert store.execute_synchronous(single("write_text", path=str(marker), content="different"), RID)["error"]["type"] == "TaskRequestConflict"
    finally:
        store.close()


def test_concurrent_duplicate_does_not_wait_or_dispatch_again(monkeypatch):
    started, release = Event(), Event()
    calls = []
    def fake(**kw):
        calls.append(kw)
        started.set()
        assert release.wait(10)
        return {"returncode": 0}
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", fake)
    store = TaskStore(max_workers=1)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(store.execute_synchronous, single(program="python"), RID)
            assert started.wait(5)
            duplicate = pool.submit(store.execute_synchronous, single(program="python"), RID).result(2)
            assert duplicate["deduplicated"] and duplicate["task_status"] == "running"
            assert store.get(RID)["status"] == "running"
            release.set()
            assert first.result(5) == {"returncode": 0}
        assert len(calls) == 1
    finally:
        release.set()
        store.close()


def test_same_id_different_conversation_or_mode_conflicts(monkeypatch):
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", lambda **kw: {"returncode": 0})
    store = TaskStore()
    token = CURRENT_CONVERSATION_NUMBER.set(101)
    try:
        req = single(program="python")
        assert store.execute_synchronous(req, RID).receipt["task_status"] == "completed"
        assert store.submit(req, request_id=RID)["error"]["type"] == "TaskRequestConflict"
        assert store.execute_synchronous(req, RID)["deduplicated"]
        CURRENT_CONVERSATION_NUMBER.set(202)
        assert store.execute_synchronous(req, RID)["error"]["type"] == "TaskRequestConflict"
    finally:
        CURRENT_CONVERSATION_NUMBER.reset(token)
        store.close()


def test_direct_run_preserves_runner_identity_and_redacts_inputs(tmp_path, monkeypatch):
    path = tmp_path / "tasks.db"
    runner_id = "b"*32
    def fake(**kw):
        observe("execution_started", backend_preference="production_runner", execution_request_id=runner_id)
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT execution_request_id FROM task_execution_identities WHERE task_id=?", (RID,)).fetchone() == (runner_id,)
        return {"returncode": 0, "stdout": "done"}
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", fake)
    store = TaskStore(db_path=path)
    try:
        out = store.execute_synchronous(single(program="python", env={"secret": "private"}, stdin="private"), RID)
        assert out == {"returncode": 0, "stdout": "done"}
        state = store.get(RID)
        assert state["request"]["arguments"] == {"program": "python"}
        assert state["result"]["result"] == out
    finally:
        store.close()


def test_direct_exception_unchanged_but_receipt_retained(monkeypatch):
    def fake(**kw):
        raise PermissionError("denied")
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "write_text", fake)
    store = TaskStore()
    try:
        with pytest.raises(PermissionError, match="denied"):
            store.execute_synchronous(single("write_text", path="a", content="b"), RID)
        state = store.get(RID)
        assert state["status"] == "failed" and state["error"]["type"] == "PermissionError"
    finally:
        store.close()


def test_large_result_uses_same_predispatch_receipt(monkeypatch):
    calls = []
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "read_text", lambda **kw: calls.append(kw) or {"content": "X"*90000})
    store = TaskStore()
    try:
        out = store.execute_synchronous({"actions": [{"tool":"read_text", "arguments":{"path":"a"}}]}, RID)
        assert out["task_id"] == out.receipt["task_id"] == RID
        assert out["result_paging"]["item_count"] == 1
        assert store.get(RID)["batch_checkpoint"]["returned_indices"] == [0]
        assert store._db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == len(calls) == 1
    finally:
        store.close()


def test_broker_metadata_and_core_receipt_preserves_original_data(tmp_path, monkeypatch):
    import server
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    args = {"path": "sync.txt", "content": "data", "receipt_id": RID}
    out = asyncio.run(server.CAPABILITY_BROKER.invoke("core.write_text", args))
    assert not out["is_error"] and out["meta"]["execution_receipt"]["task_id"] == RID
    assert "receipt_id" not in out["data"] and (tmp_path / "sync.txt").read_text() == "data"
    state = asyncio.run(server.CAPABILITY_BROKER.invoke("runtime.task_result", {"task_id": RID}))
    assert state["data"]["result"]["result"] == out["data"]
    again = asyncio.run(server.CAPABILITY_BROKER.invoke("core.write_text", args))
    assert again["is_error"] and again["data"]["deduplicated"]
    assert (tmp_path / "sync.txt").read_text() == "data"


@pytest.mark.parametrize("name,args", [
    ("runtime.run_process", {"program":"python", "timeout":120}),
    ("runtime.run_process", {"program":"python", "request_id":"b"*32}),
    ("runtime.run_powershell", {"command":"Get-Process", "timeout":120}),
    ("runtime.execute_actions", {"actions":[{"tool":"read_text","arguments":{"path":"a"}}]*8}),
])
def test_receipt_id_rejects_background_route(name, args):
    import server
    with pytest.raises(ValueError, match="receipt_id requires"):
        asyncio.run(server.CAPABILITY_BROKER.invoke(name, {**args, "receipt_id": RID}))
    assert server.TASK_STORE._db is None


def test_generated_receipt_uses_broker_correlation_id(monkeypatch):
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", lambda **kw: {"returncode": 0})
    store = TaskStore()
    token = INVOCATION_TRACE.set(InvocationTrace(RID, None, "runtime.run_process"))
    try:
        out = store.execute_synchronous(single(program="python"))
        assert out.receipt["task_id"] == RID
        assert store.get(RID)["synchronous_receipt"]
    finally:
        INVOCATION_TRACE.reset(token)
        store.close()


def test_mcp_receipt_lookup_identical_via_both_public_paths(tmp_path, monkeypatch):
    import server
    from fastmcp import Client
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    async def run():
        async with Client(server.mcp) as client:
            async def call(name, args):
                result = await client.call_tool(name, args, meta={"openai/session": "receipt-owner-fixture"})
                assert not result.is_error, result
                return result.data
            described = await call("capability_describe", {"capability_id": "runtime.execute_actions"})
            assert "receipt_id" in described["input_schema"]["properties"]
            written = await call("capability_invoke", {"capability_id": "runtime.execute_actions", "arguments": {
                **batch("a.txt", "b.txt"), "receipt_id": RID}})
            assert written["data"]["status"] == "completed"
            assert written["meta"]["execution_receipt"]["task_id"] == RID
            top = await call("task_result", {"task_id": RID})
            routed = await call("capability_invoke", {"capability_id":"runtime.task_result", "arguments":{"task_id":RID}})
            assert top == routed["data"] and top["result"] == written["data"]
            assert top["batch_checkpoint"]["returned_indices"] == [0, 1]
    asyncio.run(run())


def test_direct_sync_runner_recovered_by_original_id_after_crash(tmp_path, monkeypatch):
    from execution import execution_runner_runtime as runner
    path = tmp_path / "tasks.db"
    code = r'''
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'src'))
from runtime.task_store import TaskStore
from runtime.runtime_context import observe
from tooling import local_tools
def run(**kw):
    observe('execution_started', backend_preference='production_runner', execution_request_id='b'*32)
    os._exit(37)
local_tools.LOCAL_TOOL_FUNCTIONS['run_process'] = run
TaskStore(db_path=sys.argv[1]).execute_synchronous({'tool':'run_process','arguments':{'program':'python','args':['-c','pass'],'root':'workspace'}},'a'*32)
'''
    assert subprocess.run([sys.executable, "-c", code, str(path)], timeout=20).returncode == 37
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    requests = []
    monkeypatch.setattr(runner, "execution_runner_result", lambda rid: requests.append(rid) or {
        "status": "completed", "returncode": 0, "runner": {"runner_instance_id": "test"},
        "stdout": {"content": "recovered", "original_length": 9, "truncated": False},
        "stderr": {"content": "", "original_length": 0, "truncated": False},})
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", lambda **kw: pytest.fail("replayed"))
    store = TaskStore(db_path=path)
    try:
        recovered = store.get(RID, wait_seconds=10)
        assert recovered["status"] == "completed" and recovered["synchronous_receipt"]
        assert recovered["result"]["result"]["stdout"] == "recovered"
        assert requests == ["b"*32]
    finally:
        store.close()


def test_large_edit_body_not_persisted_or_rejected(monkeypatch):
    calls = []
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "write_text", lambda **kw: calls.append(len(kw["content"])) or {"path": kw["path"]})
    store = TaskStore()
    try:
        req = single("write_text", path="large", content="Z"*1_100_000)
        assert store.execute_synchronous(req, RID) == {"path": "large"}
        assert calls == [1_100_000]
        assert len(store._db.execute("SELECT request FROM tasks WHERE task_id=?", (RID,)).fetchone()[0]) < 200
        assert store.execute_synchronous(req, RID)["deduplicated"]
    finally:
        store.close()


def test_workspace_database_guard_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "write_text", lambda **kw: pytest.fail("dispatched"))
    store = TaskStore(db_path=tmp_path / "tasks.db", require_outside_workspace=True)
    try:
        result = store.execute_synchronous(single("write_text", path="a", content="b"), RID)
        assert result["status"] == "error" and result["request_submitted"] is False
        assert "outside the user workspace" in result["error"]["message"]
        assert not (tmp_path / "tasks.db").exists()
    finally:
        store.close()


def test_direct_powershell_receipt_keeps_result_and_redacts_parameters(monkeypatch):
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_powershell", lambda **kw: {"returncode":0,"stdout":"done"})
    store = TaskStore()
    try:
        value = store.execute_synchronous(single("run_powershell", command="Get-Process", parameters={"Name":"private"}), RID)
        assert value == {"returncode":0,"stdout":"done"}
        assert store.get(RID)["request"]["arguments"] == {"command":"Get-Process"}
    finally:
        store.close()


def test_core_patch_and_changeset_receipts_are_synchronous(tmp_path, monkeypatch):
    import server
    from hashlib import sha256
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    p = tmp_path / "sample.txt"
    p.write_bytes(b"alpha\n")
    def call(capability_id, arguments):
        result = asyncio.run(server.CAPABILITY_BROKER.invoke(capability_id, arguments))
        assert not result["is_error"], result
        assert result["meta"]["execution_receipt"]["task_status"] == "completed"
        state = server.TASK_STORE.get(result["meta"]["execution_receipt"]["task_id"])
        assert state["result"]["result"] == result["data"]
        return state
    one = call("core.apply_patch", {"path":"sample.txt", "expected_sha256":sha256(p.read_bytes()).hexdigest(),
        "edits":[{"old":"alpha", "new":"beta"}], "receipt_id":RID})
    assert "edits" not in one["request"]["arguments"]
    two = call("core.apply_changeset", {"changes":[{"path":"sample.txt", "expected_sha256":sha256(p.read_bytes()).hexdigest(),
        "edits":[{"old":"beta","new":"gamma"}]}], "receipt_id":"b"*32})
    assert "edits" not in two["request"]["arguments"]["changes"][0]
    assert p.read_bytes() == b"gamma\n"

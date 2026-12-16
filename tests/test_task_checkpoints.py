"""P30: recovery identities outlive observations; interrupted batches never replay."""
import json
from pathlib import Path
import subprocess
import sys
import time
from threading import Event

import pytest

from execution import execution_runner_runtime as runner
from runtime import task_checkpoints as cp
from runtime.runtime_context import observe
from runtime.task_store import MAX_EVENTS, TaskStore
from tooling import local_tools

RID = "a" * 32
NOW = "2026-01-01T00:00:00+00:00"


def terminal(store, task_id):
    deadline = time.monotonic() + 15
    while True:
        out = store.get(task_id, wait_seconds=1)
        if out["status"] in {"completed", "failed", "cancelled", "error"}:
            return out
        assert time.monotonic() < deadline, out


def run_action():
    return {"tool": "run_process", "arguments": {"program": "python", "args": ["-c", "pass"], "root": "workspace"}}


def read_action(index):
    return {"tool": "read_text", "arguments": {"path": str(index)}}


def item(index, content="kept", ok=True):
    return {"index": index, **read_action(index), "ok": ok, "result": {"content": content},
            "error": None if ok else {"type": "ReadError", "message": "failed"}}


def identity(store, task_id, rid=RID, backend="production_runner"):
    store._event(task_id, "execution_started", {
        "execution_request_id": rid, "backend_preference": backend,
        "extra": "Y"*26000,
    })


def flood(store, task_id):
    for index in range(MAX_EVENTS+1):
        store._event(task_id, "process_output", {"index": index, "content": "observation"})


def seed(path, request, *, returned=(), active=None, runner_id=None, prune=False, cancel=False):
    store = TaskStore(db_path=path)
    try:
        assert store.initialize()["status"] == "ready"
        with store._lock, store._db:
            store._db.execute(
                "INSERT INTO tasks(task_id,status,created_at,request,cancel_requested,conversation_number) VALUES ('seed','running',?,?,?,-1)",
                (NOW, json.dumps(request), int(cancel)),
            )
            if "actions" in request:
                cp.register_batch(store._db, "seed", len(request["actions"]))
                for row in returned:
                    cp.begin_action(store._db, "seed", row["index"], NOW)
                    cp.return_action(store._db, "seed", row["index"], row, NOW)
                if active is not None:
                    cp.begin_action(store._db, "seed", active, NOW)
            if runner_id:
                identity(store, "seed", runner_id)
            if prune:
                flood(store, "seed")
                assert store._db.execute("SELECT COUNT(*) FROM events WHERE task_id='seed' AND kind='execution_started'").fetchone()[0] == 0
    finally:
        store.close()


def runner_response(status="completed", returncode=0):
    return {"status": status, "returncode": returncode, "runner": {"runner_instance_id": "test-runner"},
            "stdout": {"content": "RECOVERED", "original_length": 9, "truncated": False},
            "stderr": {"content": "", "original_length": 0, "truncated": False}}


def test_single_restart_after_execution_event_eviction(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    path = tmp_path / "tasks.sqlite3"
    seed(path, run_action(), runner_id=RID, prune=True)
    calls = []
    monkeypatch.setattr(runner, "execution_runner_result", lambda rid: calls.append(rid) or runner_response())
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", lambda **kw: pytest.fail("replay"))
    store = TaskStore(db_path=path)
    try:
        record = terminal(store, "seed")
        assert record["status"] == "completed"
        assert record["result"]["result"]["stdout"] == "RECOVERED"
        assert calls == [RID]
    finally:
        store.close()


def test_single_unavailable_runner_keeps_recovery_pointer(tmp_path, monkeypatch):
    path = tmp_path / "tasks.sqlite3"
    seed(path, run_action(), runner_id=RID, prune=True)
    monkeypatch.setattr(runner, "execution_runner_result", lambda rid: {"status": "error", "error_type": "NotFound"})
    store = TaskStore(db_path=path)
    try:
        record = terminal(store, "seed")
        assert record["status"] == "failed"
        assert record["execution_recovery"]["arguments"]["execution_request_id"] == RID
        assert record["execution_recovery"]["retry_safe"] is False
    finally:
        store.close()


def test_running_cancel_after_event_eviction(monkeypatch):
    ready, release = Event(), Event()
    forwarded = []
    def fake(**kw):
        observe("execution_started", backend_preference="production_runner", execution_request_id=RID)
        for _ in range(MAX_EVENTS+1):
            observe("stdout", content="observation")
        ready.set()
        assert release.wait(10)
        return {"returncode": 0, "production": {"status": "runner"}}
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", fake)
    monkeypatch.setattr(runner, "cancel_execution_runner_request",
                        lambda rid: forwarded.append(rid) or {"status": "already_terminal"})
    store = TaskStore()
    try:
        task_id = store.submit(run_action())["task_id"]
        assert ready.wait(10)
        assert store.get(task_id)["execution_recovery"]["arguments"]["execution_request_id"] == RID
        store.cancel(task_id)
        assert forwarded == [RID]
    finally:
        release.set()
        store.close()


def test_live_checkpoint_and_no_stale_runner_cancel(monkeypatch):
    ready, release = Event(), Event()
    calls, forwarded = [], []
    def fake_run(**kw):
        observe("execution_started", backend_preference="production_runner", execution_request_id=RID)
        calls.append("run")
        return {"returncode": 0, "execution_request_id": RID}
    def fake_read(**kw):
        calls.append("read")
        ready.set()
        assert release.wait(10)
        return {"content": "read"}
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", fake_run)
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "read_text", fake_read)
    monkeypatch.setattr(runner, "cancel_execution_runner_request", lambda rid: forwarded.append(rid) or {"status": "already_terminal"})
    store = TaskStore()
    try:
        task_id = store.submit({"actions": [run_action(), read_action(1), read_action(2)]})["task_id"]
        assert ready.wait(10)
        progress = store.get(task_id)["batch_checkpoint"]
        assert progress["state"] == "active"
        assert progress["returned_indices"] == [0]
        assert progress["started_unreturned_indices"] == [1]
        assert progress["not_started_indices"] == [2]
        store.cancel(task_id)
        assert forwarded == []
        release.set()
        record = terminal(store, task_id)
        assert record["status"] == "cancelled"
        assert calls == ["run", "read"]
        assert record["batch_checkpoint"]["returned_indices"] == [0, 1]
        assert record["batch_checkpoint"]["not_started_indices"] == [2]
    finally:
        release.set()
        store.close()


def test_real_abrupt_worker_process_exit_retains_prefix(tmp_path):
    db_path = tmp_path / "crash.sqlite3"
    marker = tmp_path / "actions.txt"
    src = Path(__file__).resolve().parents[1] / "src"
    code = r"""
import os,sys,time,pathlib
sys.path.insert(0,sys.argv[3])
from runtime.task_store import TaskStore
from tooling import local_tools
marker=pathlib.Path(sys.argv[2])
def fake(path):
    with marker.open("a", encoding="utf-8") as stream:
        stream.write(path+"\n")
    if path=="1":
        os._exit(37)
    return {"content":"result-"+path}
local_tools.LOCAL_TOOL_FUNCTIONS["read_text"]=fake
s=TaskStore(db_path=sys.argv[1])
s.submit({"actions":[{"tool":"read_text","arguments":{"path":str(i)}} for i in range(3)]}, request_id="c"*32)
time.sleep(15)
os._exit(99)
"""
    proc = subprocess.run([sys.executable, "-c", code, str(db_path), str(marker), str(src)],
                          capture_output=True, timeout=25)
    assert proc.returncode == 37, proc.stderr.decode(errors="replace")
    assert marker.read_text().splitlines() == ["0", "1"]
    store = TaskStore(db_path=db_path)
    try:
        record = terminal(store, "c"*32)
        assert record["status"] == "failed"
        assert record["error"]["type"] == "TaskInterruptedByRestart"
        assert record["result"]["results"][0]["result"]["content"] == "result-0"
        p = record["batch_checkpoint"]
        assert p["returned_indices"] == [0] and p["uncertain_indices"] == [1]
        assert p["not_started_indices"] == [2] and p["retry_safe"] is False
        assert marker.read_text().splitlines() == ["0", "1"]
        again = store.submit({"actions":[read_action(i) for i in range(3)]}, request_id="c"*32)
        assert again["deduplicated"] is True
        assert marker.read_text().splitlines() == ["0", "1"]
    finally:
        store.close()


@pytest.mark.parametrize("active_status,remaining,expected", [
    ("completed", True, "failed"),
    ("completed", False, "completed"),
    ("cancelled", True, "cancelled"),
    ("error", True, "failed"),
])
def test_recover_active_batch_runner_no_resubmit(tmp_path, monkeypatch, active_status, remaining, expected):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    path = tmp_path / "tasks.sqlite3"
    actions = [read_action(0), run_action()] + ([read_action(2)] if remaining else [])
    seed(path, {"actions": actions}, returned=[item(0)], active=1, runner_id=RID, prune=True)
    calls = []
    monkeypatch.setattr(runner, "execution_runner_result", lambda rid: calls.append(rid) or runner_response(active_status))
    for tool in ("read_text", "run_process"):
        monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, tool, lambda **kw: pytest.fail("replay"))
    store = TaskStore(db_path=path)
    try:
        record = terminal(store, "seed")
        assert record["status"] == expected, record
        assert calls == [RID]
        p = record["batch_checkpoint"]
        assert p["not_started_indices"] == ([2] if remaining else [])
        assert record["result"]["results"][0]["result"]["content"] == "kept"
        if active_status == "error":
            assert p["returned_indices"] == [0] and p["uncertain_indices"] == [1]
            assert p["recovery_queries"][0]["arguments"]["execution_request_id"] == RID
        else:
            assert p["returned_indices"] == [0, 1] and p["uncertain_indices"] == []
            assert record["result"]["results"][1]["result"]["execution_request_id"] == RID
    finally:
        store.close()


@pytest.mark.parametrize("returned,stop_on_error,expected,err", [
    ([item(0), item(1)], True, "completed", None),
    ([item(0, ok=False)], True, "failed", "TaskExecutionError"),
    ([item(0, ok=False)], False, "failed", "TaskInterruptedByRestart"),
    ([], True, "failed", "TaskInterruptedByRestart"),
])
def test_reconcile_checkpoint_only_terminal_state(tmp_path, returned, stop_on_error, expected, err):
    path = tmp_path / "tasks.sqlite3"
    seed(path, {"actions": [read_action(0), read_action(1)], "stop_on_error": stop_on_error}, returned=returned)
    store = TaskStore(db_path=path)
    try:
        record = terminal(store, "seed")
        assert record["status"] == expected
        assert (record["error"]["type"] if record["error"] else None) == err
        assert record["batch_checkpoint"]["returned_indices"] == list(range(len(returned)))
        assert record["batch_checkpoint"]["not_started_indices"] == list(range(len(returned), 2))
        assert record["result"]["actions_executed"] == len(returned)
    finally:
        store.close()


def test_checkpoint_omissions_and_paging_survive_restart(tmp_path):
    path = tmp_path / "tasks.sqlite3"
    request = {"actions": [read_action(i) for i in range(100)]}
    row = item(0, "X"*130000)
    row["result"]["execution_request_id"] = RID
    seed(path, request, returned=[row])
    store = TaskStore(db_path=path)
    try:
        record = terminal(store, "seed")
        assert record["status"] == "failed"
        assert record["batch_checkpoint"]["truncated_checkpoint_indices"] == [0]
        assert record["result_paging"]["truncated_items"] == 1
        page = store.get("seed", result_offset=0)["result_page"]["items"][0]
        assert page["payload_truncated"] and "result.content" in page["omitted_fields"]
        assert page["original_length"] > 130000
        assert page["payload"]["result"]["execution_request_id"] == RID
        assert store._db.execute("SELECT payload FROM task_action_checkpoints WHERE task_id='seed'").fetchone()[0] is None
    finally:
        store.close()


@pytest.mark.parametrize("fail_stage", ["before", "after"])
def test_checkpoint_storage_failure_stops_dispatch(monkeypatch, fail_stage):
    calls = []
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "read_text", lambda path: calls.append(path) or {"content": path})
    store = TaskStore()
    try:
        assert store.initialize()["status"] == "ready"
        if fail_stage == "before":
            sql = "CREATE TRIGGER fail_checkpoint BEFORE INSERT ON task_action_checkpoints WHEN NEW.action_index=1 BEGIN SELECT RAISE(ABORT,'test checkpoint failure'); END"
        else:
            sql = "CREATE TRIGGER fail_checkpoint BEFORE UPDATE ON task_action_checkpoints WHEN OLD.state='started' AND NEW.state='returned' AND NEW.action_index=1 BEGIN SELECT RAISE(ABORT,'test checkpoint failure'); END"
        with store._db:
            store._db.execute(sql)
        task_id = store.submit({"actions": [read_action(i) for i in range(3)]})["task_id"]
        record = terminal(store, task_id)
        assert record["status"] == "failed"
        assert record["result"]["actions_executed"] == 1
        assert record["batch_checkpoint"]["returned_indices"] == [0]
        if fail_stage == "before":
            assert calls == ["0"]
            assert record["batch_checkpoint"]["not_started_indices"] == [1, 2]
            assert record["batch_checkpoint"]["uncertain_indices"] == []
        else:
            assert calls == ["0", "1"]
            assert record["batch_checkpoint"]["not_started_indices"] == [2]
            assert record["batch_checkpoint"]["uncertain_indices"] == [1]
    finally:
        store.close()


def test_legacy_batch_never_guesses_action_from_event(tmp_path, monkeypatch):
    path = tmp_path / "legacy.sqlite3"
    store = TaskStore(db_path=path)
    assert store.initialize()["status"] == "ready"
    with store._db:
        store._db.execute("INSERT INTO tasks(task_id,status,created_at,request,conversation_number) VALUES ('legacy','running',?,?,-1)",
                          (NOW, json.dumps({"actions": [run_action(), run_action()]})))
        store._db.execute("INSERT INTO events(task_id,kind,created_at,data) VALUES ('legacy','execution_started',?,?)",
                          (NOW, json.dumps({"execution_request_id": RID, "backend_preference": "production_runner"})))
    store.close()
    monkeypatch.setattr(runner, "execution_runner_result", lambda rid: pytest.fail("legacy guessed action"))
    reopened = TaskStore(db_path=path)
    try:
        record = terminal(reopened, "legacy")
        assert record["status"] == "failed"
        assert record["batch_checkpoint"]["state"] == "legacy_unavailable"
        assert record["result"] is None
    finally:
        reopened.close()


def test_batch_recovery_reforwards_cancel_intent_after_prune(tmp_path, monkeypatch):
    path = tmp_path / "cancel.sqlite3"
    seed(path, {"actions": [read_action(0), run_action(), read_action(2)]},
         returned=[item(0)], active=1, runner_id=RID, prune=True, cancel=True)
    calls = []
    monkeypatch.setattr(runner, "cancel_execution_runner_request",
                        lambda rid: calls.append(("cancel", rid)) or {"status": "cancellation_requested"})
    monkeypatch.setattr(runner, "execution_runner_result",
                        lambda rid: calls.append(("query", rid)) or runner_response("cancelled"))
    store = TaskStore(db_path=path)
    try:
        record = terminal(store, "seed")
        assert record["status"] == "cancelled"
        assert calls == [("cancel", RID), ("query", RID)]
        assert record["batch_checkpoint"]["confirmed_cancelled_indices"] == [1]
        assert record["batch_checkpoint"]["not_started_indices"] == [2]
    finally:
        store.close()


def test_second_restart_preserves_committed_runner_cancellation(tmp_path):
    path = tmp_path / "cancelled-checkpoint.sqlite3"
    cancelled = runner.cancelled_runner_result(RID, runner_response("cancelled"))
    row = {"index": 1, **run_action(), "ok": False, "result": cancelled, "error": cancelled["error"]}
    seed(path, {"actions": [read_action(0), run_action(), read_action(2)]}, returned=[item(0), row])
    store = TaskStore(db_path=path)
    try:
        record = terminal(store, "seed")
        assert record["status"] == "cancelled"
        assert record["error"]["type"] == "TaskCancelled"
        assert record["batch_checkpoint"]["confirmed_cancelled_indices"] == [1]
        assert record["batch_checkpoint"]["not_started_indices"] == [2]
    finally:
        store.close()


def test_terminal_write_failure_preserves_checkpoints_for_next_owner(tmp_path, monkeypatch):
    path = tmp_path / "lost-owner.sqlite3"
    calls = []
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "read_text",
                        lambda path: calls.append(path) or {"content": path})
    store = TaskStore(db_path=path)
    try:
        def fail_finish(*args, **kwargs):
            raise OSError("simulated terminal storage unavailable")
        monkeypatch.setattr(store, "_finish", fail_finish)
        task_id = store.submit({"actions": [read_action(0), read_action(1)]})["task_id"]
        record = terminal(store, task_id)
        assert record["status"] == "error"
        assert record["batch_checkpoint"]["state"] == "owner_lost"
        assert record["batch_checkpoint"]["returned_indices"] == [0, 1]
        assert calls == ["0", "1"]
    finally:
        store.close()
    reopened = TaskStore(db_path=path)
    try:
        record = terminal(reopened, task_id)
        assert record["status"] == "completed"
        assert [r["result"]["content"] for r in record["result"]["results"]] == ["0", "1"]
        assert calls == ["0", "1"]
    finally:
        reopened.close()


def test_returned_indeterminate_is_not_confused_with_verified_outcome(monkeypatch):
    calls = []
    def fake(**kw):
        observe("execution_started", backend_preference="production_runner", execution_request_id=RID)
        calls.append("run")
        return {"status": "error", "execution_state": "indeterminate", "execution_request_id": RID,
                "retry_safe": False, "error": {"type": "RunnerExecutionIndeterminate", "message": "unknown"}}
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", fake)
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "read_text",
                        lambda path: calls.append(path) or {"content": path})
    store = TaskStore()
    try:
        task_id = store.submit({"actions": [run_action(), read_action(1)], "stop_on_error": False})["task_id"]
        record = terminal(store, task_id)
        assert record["status"] == "failed"
        assert record["error"]["type"] == "RunnerExecutionIndeterminate"
        p = record["batch_checkpoint"]
        assert p["returned_indices"] == [0, 1] and p["uncertain_indices"] == [0]
        assert p["started_unreturned_indices"] == []
        assert p["recovery_queries"][0]["arguments"]["execution_request_id"] == RID
        assert calls == ["run", "1"]
    finally:
        store.close()

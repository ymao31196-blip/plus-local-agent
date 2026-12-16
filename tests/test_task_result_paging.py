"""P29 — durable structured large results, paging, and no replay."""
import asyncio
import json
import time
from threading import Event

import pytest

from runtime.task_store import TaskStore
from runtime import task_result_projection as projection
from capabilities import native_capabilities as native
from tooling import local_tools


def terminal(store, task_id):
    deadline = time.monotonic() + 25
    while True:
        row = store.get(task_id, wait_seconds=1)
        if row["status"] in {"completed", "failed", "cancelled", "error"}:
            return row
        assert time.monotonic() < deadline


def pages(store, task_id):
    offset = 0
    result = []
    while offset is not None:
        state = store.get(task_id, result_offset=offset, result_limit=20)
        assert state["status"] != "error", state
        page = state["result_page"]
        assert page["status"] == "ready"
        assert len(projection.dumps(page)) <= projection.MAX_PAGE_CHARS
        result.extend(page["items"])
        offset = page["next_offset"]
    return result


def chunks(store, task_id, index):
    offset = 0
    parts = []
    while offset is not None:
        state = store.get(task_id, result_item=index, result_chunk_offset=offset)
        chunk = state["result_chunk"]
        assert chunk["status"] == "ready"
        assert len(chunk["content"]) <= projection.MAX_CHUNK_CHARS
        parts.append(chunk["content"])
        offset = chunk["next_offset"]
    return json.loads("".join(parts))


def seed(store, task_id, result, status="completed"):
    assert store.initialize()["status"] == "ready"
    with store._lock, store._db:
        store._db.execute(
            "INSERT INTO tasks(task_id,status,created_at,request,conversation_number) VALUES (?,?,?,?,-1)",
            (task_id, status, "now", "{}"),
        )
        store._finish(task_id, status, result, None)


def action(i, text="X"*25000):
    return {"index": i, "tool": "run_process", "arguments": {"program": "python"},
            "ok": i != 0,
            "result": {"stdout": text, "returncode": 7 if i == 0 else 0,
                       "execution_request_id": "a"*32 if i == 0 else "b"*32,
                       "retry_safe": False, "recovery": {"capability_id": "runtime.execution_runner_result",
                           "arguments": {"execution_request_id": "a"*32}}},
            "error": {"type": "ProcessExitError", "message": "early failure"} if i == 0 else None}


def test_large_actual_batch_preserved_across_restart(tmp_path, monkeypatch):
    calls = []
    def fake(program, args):
        i = int(args[0])
        calls.append(i)
        return action(i)["result"]

    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", fake)
    path = tmp_path / "tasks.sqlite3"
    store = TaskStore(db_path=path)
    try:
        submitted = store.submit({"actions": [
            {"tool": "run_process", "arguments": {"program": "python", "args": [str(i)]}}
            for i in range(100)], "stop_on_error": False})
        task_id = submitted["task_id"]
        state = terminal(store, task_id)
        assert state["status"] == "failed", state
        assert state["result"]["actions_executed"] == 100
        assert state["result"]["results"][0]["ok"] is False
        assert state["result"]["results"][0]["result"]["execution_request_id"] == "a"*32
        assert state["result_paging"]["truncated_items"] == 0
        assert state["result_paging"]["original_length"] > 2_000_000
        assert len(projection.dumps(state["result"])) <= projection.INLINE_RESULT_CHARS
        assert calls == list(range(100))
    finally:
        store.close()
    restored = TaskStore(db_path=path)
    try:
        rows = pages(restored, task_id)
        assert [row["item_index"] for row in rows] == list(range(100))
        assert rows[0]["payload"]["result"]["stdout"] == "X"*25000
        assert rows[0]["payload"]["result"]["returncode"] == 7
        assert rows[0]["payload"]["result"]["recovery"]["arguments"]["execution_request_id"] == "a"*32
        assert all(not row["payload_truncated"] for row in rows)
        assert calls == list(range(100))
    finally:
        restored.close()


def test_large_single_item_chunks_reassemble_exact_json(tmp_path):
    payload = {"tool": "read_text", "ok": True, "error": None,
               "result": {"content": "界"*90000 + "\n\\\"quote", "sha256": "a"*64}}
    store = TaskStore(db_path=tmp_path / "tasks.sqlite3")
    try:
        seed(store, "one", payload)
        state = store.get("one")
        assert state["result_paging"]["item_count"] == 1
        page = pages(store, "one")
        assert page[0]["payload_deferred"] is True
        assert page[0]["payload_truncated"] is False
        assert chunks(store, "one", 0) == payload
    finally:
        store.close()


def test_per_item_and_aggregate_retention_quota_preserves_diagnostics():
    rows = [action(i, "Z"*130000) for i in range(100)]
    summary, meta, retained = projection.prepare_result({
        "status": "partial", "actions_requested": 100, "actions_executed": 100, "results": rows,
    })
    assert len(summary) <= projection.INLINE_RESULT_CHARS
    assert meta["retained_length"] <= projection.MAX_TASK_ITEM_CHARS
    assert meta["truncated_items"] == 100
    assert len(retained) == 100
    assert all(len(row["payload"]) <= projection.MAX_ITEM_CHARS for row in retained)
    first = json.loads(retained[0]["payload"])
    assert first["result"]["execution_request_id"] == "a"*32
    assert first["result"]["recovery"] == rows[0]["result"]["recovery"]
    assert first["error"]["type"] == "ProcessExitError"
    assert "result.stdout" in retained[0]["omitted_fields"]


def test_old_inline_and_irrecoverable_tail_are_distinguished():
    store = TaskStore()
    try:
        assert store.initialize()["status"] == "ready"
        old = {"tool": "read_text", "ok": True, "result": {"content": "old"*40000}, "error": None}
        tail = {"content": "lost tail", "encoding": "json_tail", "truncated": True, "original_length": 3000000}
        with store._lock, store._db:
            for task_id, result in (("old", old), ("tail", tail)):
                store._db.execute("INSERT INTO tasks(task_id,status,created_at,request,result,conversation_number) VALUES (?,?,?,?,?,-1)",
                                  (task_id, "completed", "now", "{}", json.dumps(result)))
        assert store.get("old")["result_paging"]["mode"] == "inline_legacy_paged"
        assert chunks(store, "old", 0) == old
        assert store.get("tail")["result_paging"]["recoverable"] is False
        assert store.get("tail", result_offset=0)["result_page"]["reason"] == "legacy_json_tail"
    finally:
        store.close()


def test_large_progress_events_keep_recovery_id_and_cursor_order():
    store = TaskStore()
    try:
        seed(store, "events", {"tool": "read_text", "ok": True, "result": {}, "error": None})
        with store._lock, store._db:
            for i in range(8):
                store._event("events", "execution_started", {
                    "execution_request_id": format(i, "032x"), "backend_preference": "production_runner",
                    "content": "\\\"\n界"*10000,
                })
        cursor = 0
        seen = []
        while True:
            row = store.get("events", cursor=cursor)
            assert len(projection.dumps(row["events"])) <= projection.MAX_PAGE_CHARS + 2
            for event in row["events"]:
                if event["type"] == "execution_started":
                    assert event["data"]["payload_projection"]["truncated"]
                    assert event["data"]["backend_preference"] == "production_runner"
                    seen.append(event["data"]["execution_request_id"])
            cursor = row["next_cursor"]
            if not row["has_more"]:
                break
        assert seen == [format(i, "032x") for i in range(8)]
        lengths = store._db.execute("SELECT length(data) FROM events").fetchall()
        assert all(row[0] <= projection.MAX_EVENT_CHARS for row in lengths)
    finally:
        store.close()


@pytest.mark.parametrize("invalid", [
    {"result_offset": -1}, {"result_limit": 0}, {"result_limit": 21}, {"result_item": True},
    {"cursor": 0, "result_offset": 0}, {"result_offset": 0, "result_item": 0},
    {"result_chunk_offset": 1}, {"result_item": 1}, {"result_offset": 2},
    {"result_item": 0, "result_chunk_offset": 100000},
])
def test_page_parameter_validation(invalid):
    store = TaskStore()
    try:
        seed(store, "tiny", {"tool": "read_text", "ok": True, "result": {"content": "small"}, "error": None})
        out = store.get("tiny", **invalid)
        assert out["status"] == "error" and out["error"]["type"] == "ValidationError"
    finally:
        store.close()


def test_running_page_not_ready_then_small_result_unchanged(monkeypatch):
    release = Event()
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "read_text",
                        lambda **kwargs: release.wait(5) and {"content": "small"})
    store = TaskStore()
    try:
        submitted = store.submit({"tool": "read_text", "arguments": {"path": "synthetic"}})
        task_id = submitted["task_id"]
        assert store.get(task_id, result_offset=0)["result_page"]["status"] == "not_ready"
        release.set()
        row = terminal(store, task_id)
        assert row["status"] == "completed" and "result_paging" not in row
        assert pages(store, task_id)[0]["payload"] == row["result"]
    finally:
        release.set()
        store.close()


class Broker:
    def __init__(self):
        self.handlers = {}
    def register_internal_handler(self, name, handler):
        self.handlers[name] = handler


def test_unexpected_large_sync_result_retained_not_replayed(monkeypatch):
    calls = []
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "read_text",
                        lambda **kw: calls.append(kw) or {"content": "x"*90000})
    store = TaskStore()
    try:
        broker = Broker()
        native.register_native_runtime_handlers(broker, lambda: store)
        result = asyncio.run(broker.handlers["runtime.execute_actions"]({
            "actions": [{"tool": "read_text", "arguments": {"path": "synthetic"}}],
        }))
        assert result["status"] == "completed" and result["execution_complete"]
        assert result["actions_executed"] == 1
        assert result["result_paging"]["item_count"] == 1
        assert result["retry_safe"] is False and len(calls) == 1
        task_id = result["task_id"]
        state = asyncio.run(broker.handlers["runtime.task_result"]({"task_id": task_id, "result_offset": 0}))
        assert state["status"] == "completed"
        assert state["result_page"]["items"][0]["payload_deferred"]
        assert chunks(store, task_id, 0)["result"]["content"] == "x"*90000
        assert len(calls) == 1
    finally:
        store.close()


def test_large_synchronous_failure_keeps_error_outcome(monkeypatch):
    calls = []
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process",
                        lambda **kw: calls.append(kw) or {
                            "stdout": "X"*90000, "returncode": 7, "retry_safe": False,
                        })
    store = TaskStore()
    try:
        broker = Broker()
        native.register_native_runtime_handlers(broker, lambda: store)
        result = asyncio.run(broker.handlers["runtime.execute_actions"]({
            "actions": [{"tool": "run_process", "arguments": {"program": "python", "timeout": 1}}],
        }))
        assert result["status"] == "error" and result["task_status"] == "failed"
        assert result["execution_complete"] and result["retry_safe"] is False
        assert result["results"][0]["result"]["returncode"] == 7
        assert terminal(store, result["task_id"])["status"] == "failed"
        assert len(calls) == 1
    finally:
        store.close()


def test_summary_budget_keeps_recovery_identity_with_long_errors():
    rows = [action(i, "x"*800) for i in range(100)]
    for row in rows:
        row["error"] = {"type": "ProcessExitError", "message": "\\n"*1000}
        row["result"].update(execution_state="indeterminate", status="failed", timeout=True,
                             output_capture={"status": "incomplete", "issues": {"stderr": "pipe_read_failed"}},
                             stdout_original_length=50000, stdout_truncated=True)
    summary, meta, _ = projection.prepare_result({
        "status": "partial", "actions_requested": 100, "actions_executed": 100, "results": rows,
    })
    assert len(summary) <= projection.INLINE_RESULT_CHARS
    for row in json.loads(summary)["results"]:
        assert row["result"]["execution_request_id"] in {"a"*32, "b"*32}
        assert "recovery" in row["result"] and "returncode" in row["result"]
        assert row["result"]["retry_safe"] is False
        assert row["error"]["type"] == "ProcessExitError"


def test_retention_failure_does_not_reexecute(monkeypatch):
    calls = []
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "read_text",
                        lambda **kw: calls.append(kw) or {"content": "x"*90000})
    store = TaskStore()
    try:
        def failed(*args, **kwargs):
            raise OSError("simulated storage failure")
        monkeypatch.setattr(store, "_finish", failed)
        broker = Broker()
        native.register_native_runtime_handlers(broker, lambda: store)
        out = asyncio.run(broker.handlers["runtime.execute_actions"]({
            "actions": [{"tool": "read_text", "arguments": {"path": "synthetic"}}],
        }))
        assert out["status"] == "partial" and out["action_status"] == "completed"
        assert out["error"]["type"] == "TaskResultRetentionError" and out["retry_safe"] is False
        assert len(calls) == 1
    finally:
        store.close()


def test_atomic_retention_rollback():
    store = TaskStore()
    try:
        assert store.initialize()["status"] == "ready"
        store._db.execute("CREATE TRIGGER fail_items BEFORE INSERT ON task_result_items BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        result = {"status": "completed", "actions_requested": 1, "actions_executed": 1,
                  "results": [action(1, "x"*90000)]}
        with pytest.raises(Exception, match="test failure"):
            store.retain_completed_batch({"actions": []}, result)
        for table in ("tasks", "task_result_pages", "task_result_items", "events"):
            assert store._db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0] == 0
    finally:
        store.close()


def test_durable_routing_for_large_input_and_count():
    small = {"tool": "write_text", "arguments": {"path": "x", "content": "a"}}
    assert not native.requires_durable_execution("execute_actions", {"actions": [small]})
    assert native.requires_durable_execution("execute_actions", {"actions": [small]*8})
    assert native.requires_durable_execution("execute_actions", {"actions": [
        {**small, "arguments": {"content": "x"*20000}}]})

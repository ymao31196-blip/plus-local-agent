"""P2: native-to-component compatibility and security regression."""
import asyncio
import hashlib

import pytest

from capabilities.capability_broker import CapabilityBroker, _semantic_result_status
from capabilities.capability_registry import CapabilityRegistry
from capabilities.component_index import ComponentIndex
from capabilities.core_capabilities import register_core_transaction_capabilities
from capabilities.native_capabilities import (
    native_core_descriptors, native_runtime_descriptors, register_native_runtime_handlers,
)
from mcp_runtime.mcp_client_manager import MCPClientManager
from runtime.task_store import TaskStore
from tooling import local_tools
from tooling.internal_tool_executor import ACTION_LOCAL_TOOLS, EXECUTABLE_LOCAL_TOOLS
from transactions.transaction_runtime import ActionTransactionStore


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    registry = CapabilityRegistry()
    broker = CapabilityBroker(registry, MCPClientManager(registry))
    tasks = TaskStore()
    tx = ActionTransactionStore()
    register_core_transaction_capabilities(registry, broker, tx)
    registry.register_provider("runtime", native_runtime_descriptors())
    register_native_runtime_handlers(broker, lambda: tasks)
    try:
        yield registry, broker, tasks
    finally:
        tasks.close()
        tx.close()


def call(runtime, name, args):
    return asyncio.run(runtime[1].invoke(name, args))


def test_all_16_migrated_tools_registered_and_grouped(runtime):
    registry = runtime[0]
    expected = {x.id for x in (*native_core_descriptors(), *native_runtime_descriptors())}
    assert len(expected) == 16
    index = ComponentIndex(registry)
    discovered = set()
    for group in ("core.files", "core.git", "runtime.process", "runtime.tasks"):
        discovered |= {x["id"] for x in index.expand(group)["capabilities"]}
    assert expected <= discovered
    assert "runtime.process" in {x["component_id"] for x in index.search("Python计算")["components"]}
    assert "runtime.tasks" in {x["component_id"] for x in index.search("查询后台任务状态")["components"]}
    assert registry.describe("core.list_directory")["output_schema"]["type"] == "array"
    assert registry.describe("runtime.run_process")["input_schema"]["properties"]["backend"]["default"] == "default"


def test_file_operations_share_native_results_and_hashes(runtime, tmp_path):
    written = call(runtime, "core.write_text", {"path": "a.txt", "content": "hello\n"})
    assert not written["is_error"]
    assert call(runtime, "core.list_directory", {})["data"] == local_tools.list_directory()
    read = call(runtime, "core.read_text", {"path": "a.txt"})["data"]
    assert read == local_tools.read_text("a.txt")
    edited = call(runtime, "core.replace_text", {"path": "a.txt", "old": "hello", "new": "world", "expected_sha256": read["sha256"]})
    assert not edited["is_error"]
    assert (tmp_path / "a.txt").read_text() == "world\n"
    with pytest.raises(Exception):
        call(runtime, "core.write_text", {"path": "a.txt", "content": "bad", "expected_sha256": read["sha256"]})
    assert (tmp_path / "a.txt").read_text() == "world\n"


def test_path_and_schema_checks(runtime, tmp_path):
    with pytest.raises(Exception):
        call(runtime, "core.read_text", {"path": "../outside.txt"})
    with pytest.raises(Exception):
        call(runtime, "core.write_text", {"path": "x.txt", "content": "no", "unexpected": True})
    assert not (tmp_path / "x.txt").exists()
    with pytest.raises(Exception):
        call(runtime, "runtime.run_process", {"program": "powershell.exe"})
    with pytest.raises(Exception):
        call(runtime, "runtime.run_powershell", {"command": "Invoke-Expression", "parameters": {"Command": "echo no"}})


def test_steering_is_preserved_for_git_and_service_mutation(runtime):
    git = call(runtime, "runtime.run_process", {"program": "git", "args": ["status"], "root": "pla"})
    assert git["is_error"] and git["status"] == "failed"
    assert git["data"]["status"] == "blocked"
    assert git["data"]["suggested_capabilities"][0]["name"] == "core.git_status"
    ps = call(runtime, "runtime.run_powershell", {"command": "Stop-Service", "parameters": {"Name": "ExampleSvc"}})
    assert ps["is_error"] and ps["data"]["status"] == "blocked"


def test_nonzero_process_exit_is_failed_with_native_data(runtime, monkeypatch):
    expected = {"returncode": 3, "stdout": "sample", "stderr": "failed"}
    seen = []
    def fake(**kwargs):
        seen.append(kwargs)
        return expected
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", fake)
    out = call(runtime, "runtime.run_process", {"program": "python", "args": None, "backend": "in_process"})
    assert seen == [{"program": "python", "args": None, "backend": "in_process", "timeout": 90}]
    assert out["data"] == expected
    assert out["is_error"] and out["status"] == "failed"


def test_runner_indeterminate_through_broker_preserves_recovery_id(runtime, monkeypatch):
    from execution.execution_runner_runtime import RunnerExecutionIndeterminate
    request_id = "b" * 32
    seen = []
    def fake(**kwargs):
        seen.append(kwargs)
        raise RunnerExecutionIndeterminate(request_id, "private detail")
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", fake)
    out = call(runtime, "runtime.run_process", {"program": "python"})
    assert out["is_error"] and out["status"] == "failed"
    assert len(seen) == 1
    assert out["data"]["retry_safe"] is False
    assert out["data"]["recovery"] == {
        "capability_id": "runtime.execution_runner_result",
        "arguments": {"execution_request_id": request_id},
    }


def test_partial_search_is_not_complete_through_broker(runtime, monkeypatch):
    monkeypatch.setattr(local_tools, "SEARCH_TIMEOUT_SECONDS", 0)
    monkeypatch.setattr(local_tools.shutil, "which", lambda _: None)
    out = call(runtime, "core.search_text", {"query": "needle"})
    assert out["is_error"] and out["status"] == "failed"
    assert out["data"]["status"] == "partial"
    assert out["data"]["incomplete_reason"] == "deadline"


def test_changeset_failure_remains_structured(runtime, tmp_path):
    p = tmp_path / "a.txt"
    p.write_text("a\n", encoding="utf-8")
    out = call(runtime, "core.apply_changeset", {"changes": [{"path": "a.txt", "expected_sha256": "0"*64,
            "patch": "--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-a\n+b\n"}]})
    assert out["is_error"]
    assert out["data"]["status"] != "completed"
    assert p.read_text() == "a\n"



def test_structured_file_edits_through_broker(runtime, tmp_path):
    first = tmp_path / "a.txt"
    second = tmp_path / "b.txt"
    first.write_bytes(b"a\r\n")
    second.write_bytes(b"b\r\n")
    a_hash = hashlib.sha256(first.read_bytes()).hexdigest()
    b_hash = hashlib.sha256(second.read_bytes()).hexdigest()
    out = call(runtime, "core.apply_changeset", {"changes": [
        {"path": "a.txt", "expected_sha256": a_hash, "edits": [{"old": "a", "new": "aa"}]},
        {"path": "b.txt", "expected_sha256": b_hash, "patch": "@@ -1 +1 @@\n-b\n+bb\n"},
    ]})
    assert not out["is_error"] and out["data"]["files_applied"] == 2
    assert first.read_bytes() == b"aa\r\n" and second.read_bytes() == b"bb\r\n"
    out = call(runtime, "core.apply_patch", {"path": "a.txt",
        "expected_sha256": hashlib.sha256(first.read_bytes()).hexdigest(),
        "edits": [{"old": "aa", "new": "aaa"}]})
    assert not out["is_error"] and first.read_bytes() == b"aaa\r\n"
    out = call(runtime, "core.apply_patch", {"path": "b.txt", "patch": "@@ -1 +1 @@\n-bb\n+bbb\n"})
    assert not out["is_error"] and second.read_bytes() == b"bbb\r\n"


def test_structured_edit_broker_rejects_patch_and_edits(runtime, tmp_path):
    path = tmp_path / "a.txt"
    path.write_bytes(b"a\n")
    with pytest.raises(Exception):
        call(runtime, "core.apply_patch", {"path": "a.txt", "patch": "invalid",
            "expected_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "edits": [{"old": "a", "new": "b"}]})
    assert path.read_bytes() == b"a\n"
def test_batch_uses_existing_allowlist_and_failure_result(runtime, tmp_path):
    out = call(runtime, "runtime.execute_actions", {"actions": [
        {"tool": "write_text", "arguments": {"path": "a.txt", "content": "yes"}},
        {"tool": "read_text", "arguments": {"path": "missing.txt"}},
        {"tool": "write_text", "arguments": {"path": "never.txt", "content": "no"}},
    ]})
    assert out["is_error"] and out["data"]["status"] == "partial"
    assert out["data"]["actions_executed"] == 2
    assert not (tmp_path / "never.txt").exists()
    schema = runtime[0].describe("runtime.execute_actions")["input_schema"]
    assert set(schema["properties"]["actions"]["items"]["properties"]["tool"]["enum"]) == ACTION_LOCAL_TOOLS
    with pytest.raises(Exception):
        call(runtime, "runtime.execute_actions", {"actions": [{"tool": "apply_patch", "arguments": {}}]})


def test_task_submit_poll_and_cancel_same_store(runtime, tmp_path):
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    submitted = call(runtime, "runtime.submit_task", {"tool": "read_text", "arguments": {"path": "a.txt"}})
    task_id = submitted["data"]["task_id"]
    state = call(runtime, "runtime.task_result", {"task_id": task_id, "wait_seconds": 5})
    assert not state["is_error"] and state["data"]["status"] == "completed"
    assert runtime[2].get(task_id)["status"] == state["data"]["status"]
    cancelled = call(runtime, "runtime.cancel_task", {"task_id": task_id})
    assert not cancelled["is_error"] and cancelled["data"]["status"] == "completed"
    bad = call(runtime, "runtime.task_result", {"task_id": "not-found"})
    assert bad["is_error"]
    with pytest.raises(Exception):
        call(runtime, "runtime.submit_task", {"tool": "runtime.submit_task", "arguments": {}})
    with pytest.raises(Exception):
        call(runtime, "runtime.submit_task", {"tool": "read_text", "arguments": {}, "actions": [{"tool": "read_text", "arguments": {}}]})


def test_failed_task_is_valid_observation(runtime):
    submitted = call(runtime, "runtime.submit_task", {"tool": "read_text", "arguments": {"path": "missing.txt"}})
    state = call(runtime, "runtime.task_result", {"task_id": submitted["data"]["task_id"], "wait_seconds": 5})
    assert state["data"]["status"] == "failed"
    assert state["is_error"] is False
    assert _semantic_result_status(state) == "completed"


def test_long_process_returns_before_child_exits_and_retains_result(runtime, monkeypatch):
    from threading import Event

    started, release = Event(), Event()
    seen = []

    def fake(**kwargs):
        seen.append(kwargs)
        started.set()
        assert release.wait(10)
        return {"returncode": 0, "stdout": "long result", "stderr": ""}

    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", fake)
    try:
        out = call(runtime, "runtime.run_process", {"program": "python", "timeout": 290})
        assert out["status"] == "accepted" and not out["is_error"]
        data = out["data"]
        assert data["execution_complete"] is False and data["retry_safe"] is False
        assert data["next"]["capability_id"] == "runtime.task_result"
        task_id = data["task_id"]
        assert started.wait(3)
        state = runtime[2].get(task_id, cursor=0)
        assert state["status"] == "running"
        queued = next(e for e in state["events"] if e["type"] == "task_queued")
        assert queued["data"]["submission_trace"]["capability_id"] == "runtime.run_process"
        release.set()
        state = call(runtime, "runtime.task_result", {"task_id": task_id, "wait_seconds": 5})
        assert state["data"]["status"] == "completed"
        assert state["data"]["result"]["result"]["stdout"] == "long result"
        assert seen == [{"program": "python", "timeout": 290}]
    finally:
        release.set()


def test_process_request_id_deduplicates_without_replay(runtime, monkeypatch):
    seen = []

    def fake(**kwargs):
        seen.append(kwargs)
        return {"returncode": 7, "stdout": "", "stderr": "failure"}

    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", fake)
    request_id = "a" * 32
    args = {"program": "python", "request_id": request_id, "timeout": 30}
    first = call(runtime, "runtime.run_process", args)
    assert first["status"] == "accepted"
    assert first["data"]["task_id"] == request_id
    state = runtime[2].get(request_id, wait_seconds=5)
    assert state["status"] == "failed"
    assert state["result"]["result"]["returncode"] == 7
    again = call(runtime, "runtime.run_process", dict(reversed(list(args.items()))))
    assert again["status"] == "accepted"
    assert again["data"]["task_status"] == "failed"
    assert again["data"]["execution_complete"] is True
    assert again["data"]["deduplicated"] is True
    conflict = call(runtime, "runtime.run_process", {**args, "args": ["different"]})
    assert conflict["is_error"] and conflict["data"]["error"]["type"] == "TaskRequestConflict"
    assert len(seen) == 1


def test_background_request_id_respects_default_timeout(runtime, monkeypatch):
    seen = []
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process",
                        lambda **kw: seen.append(kw) or {"returncode": 0})
    out = call(runtime, "runtime.run_process", {"program": "python", "request_id": "b" * 32})
    assert out["status"] == "accepted"
    assert runtime[2].get("b" * 32, wait_seconds=5)["status"] == "completed"
    assert seen == [{"program": "python", "timeout": 90}]


def test_long_powershell_is_durable(runtime, monkeypatch):
    seen = []
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_powershell",
                        lambda **kw: seen.append(kw) or {"returncode": 0})
    out = call(runtime, "runtime.run_powershell", {"command": "Get-Process", "timeout": 150})
    assert out["status"] == "accepted"
    assert runtime[2].get(out["data"]["task_id"], wait_seconds=5)["status"] == "completed"
    assert seen == [{"command": "Get-Process", "timeout": 150}]


def test_batch_budget_is_checked_before_execution(runtime, monkeypatch):
    seen = []
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process",
                        lambda **kw: seen.append(kw) or {"returncode": 0})
    out = call(runtime, "runtime.execute_actions", {"actions": [
        {"tool": "run_process", "arguments": {"program": "python", "timeout": 40}},
        {"tool": "run_process", "arguments": {"program": "python", "timeout": 40}},
    ]})
    assert out["status"] == "accepted"
    state = runtime[2].get(out["data"]["task_id"], wait_seconds=5)
    assert state["status"] == "completed"
    assert state["result"]["actions_executed"] == 2
    assert len(seen) == 2


@pytest.mark.parametrize("name,arguments", [
    ("runtime.run_process", {"program": "python", "timeout": 120}),
    ("runtime.run_powershell", {"command": "Get-Process", "timeout": 120}),
    ("runtime.execute_actions", {"actions": [
        {"tool": "run_process", "arguments": {"program": "python", "timeout": 120}},
    ]}),
    ("runtime.submit_task", {"tool": "read_text", "arguments": {"path": "a.txt"}}),
])
def test_background_handoff_cannot_complete_transaction(runtime, name, arguments):
    with pytest.raises(ValueError, match="cannot complete a transaction step"):
        asyncio.run(runtime[1].invoke(name, arguments, transaction_context=True))
    assert runtime[2]._db is None


@pytest.mark.parametrize("bad", ["", "X" * 32, "f" * 31, "f" * 33, "../invalid"])
def test_invalid_request_id_is_rejected_before_worker(runtime, bad):
    with pytest.raises(ValueError):
        call(runtime, "runtime.run_process", {"program": "python", "request_id": bad})
    assert runtime[2]._db is None


def test_submit_task_idempotency_across_store_reopen(tmp_path, monkeypatch):
    seen = []

    def fake(**kwargs):
        seen.append(kwargs)
        return {"sample": "value"}

    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "read_text", fake)
    request_id = "c" * 32
    request = {"tool": "read_text", "arguments": {"path": "a.txt"}}
    db = tmp_path / "idempotency.sqlite3"
    first = TaskStore(db_path=db)
    try:
        assert first.submit(request, request_id=request_id)["task_id"] == request_id
        assert first.get(request_id, wait_seconds=5)["status"] == "completed"
    finally:
        first.close()
    second = TaskStore(db_path=db)
    try:
        recovered = second.submit(request, request_id=request_id)
        assert recovered["deduplicated"] and recovered["task_status"] == "completed"
        assert len(seen) == 1
    finally:
        second.close()


def test_concurrent_duplicate_submissions_start_only_one_worker(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    seen, release = [], Event()
    request_id = "d" * 32
    request = {"tool": "read_text", "arguments": {"path": "sample.txt"}}

    def fake(**kwargs):
        seen.append(kwargs)
        assert release.wait(10)
        return {"sample": "value"}

    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "read_text", fake)
    store = TaskStore()
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(lambda _: store.submit(request, request_id=request_id), range(8)))
        assert {row["task_id"] for row in responses} == {request_id}
        assert sum(row.get("deduplicated", False) for row in responses) == 7
        release.set()
        assert store.get(request_id, wait_seconds=5)["status"] == "completed"
        assert len(seen) == 1
    finally:
        release.set()
        store.close()


def test_request_id_conflict_between_conversations(runtime, tmp_path):
    from runtime.conversation_activity import CURRENT_CONVERSATION_NUMBER

    (tmp_path / "a.txt").write_text("hello")
    args = {"tool": "read_text", "arguments": {"path": "a.txt"}, "request_id": "e" * 32}
    token = CURRENT_CONVERSATION_NUMBER.set(101)
    try:
        out = call(runtime, "runtime.submit_task", args)
        assert out["data"]["task_id"] == args["request_id"]
    finally:
        CURRENT_CONVERSATION_NUMBER.reset(token)
    token = CURRENT_CONVERSATION_NUMBER.set(102)
    try:
        conflict = call(runtime, "runtime.submit_task", args)
        assert conflict["is_error"] and conflict["data"]["error"]["type"] == "TaskRequestConflict"
    finally:
        CURRENT_CONVERSATION_NUMBER.reset(token)


def test_worker_submission_failure_not_reported_as_queued(runtime, monkeypatch):
    def unavailable(*args, **kwargs):
        raise RuntimeError("test worker unavailable")

    monkeypatch.setattr(runtime[2]._workers, "submit", unavailable)
    request_id = "f" * 32
    out = call(runtime, "runtime.run_process", {"program": "python", "request_id": request_id})
    assert out["is_error"] and out["data"]["error"]["type"] == "TaskWorkerUnavailable"
    assert out["data"]["task_id"] == request_id
    assert runtime[2].get(request_id)["status"] == "failed"


def test_real_background_process_returns_stdout(runtime):
    import sys

    out = call(runtime, "runtime.run_process", {
        "program": sys.executable, "args": ["-c", "import time; time.sleep(0.2); print('DURABLE_REAL_OK')"],
        "timeout": 290, "backend": "in_process",
    })
    assert out["status"] == "accepted"
    state = runtime[2].get(out["data"]["task_id"], wait_seconds=10)
    assert state["status"] == "completed"
    assert state["result"]["result"]["returncode"] == 0
    assert "DURABLE_REAL_OK" in state["result"]["result"]["stdout"]


def test_background_process_preserves_specialized_capability_steering(runtime):
    out = call(runtime, "runtime.run_process", {
        "program": "git", "args": ["status"], "root": "pla", "timeout": 290,
    })
    assert out["status"] == "accepted"
    state = runtime[2].get(out["data"]["task_id"], wait_seconds=5)
    assert state["status"] == "failed"
    result = state["result"]["result"]
    assert result["status"] == "blocked"
    assert result["suggested_capabilities"][0]["name"] == "core.git_status"

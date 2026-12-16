"""Production-path ownership regression with only synthetic isolated data."""
import asyncio
import sqlite3
from pathlib import Path

import pytest
from fastmcp import Client, FastMCP

from runtime import conversation_activity as conv
from runtime.conversation_middleware import AutoConversationMiddleware
from runtime.event_runtime import EventStore
from runtime.ownership import CURRENT_EXECUTION_OWNER, LOCAL_OWNER
from runtime.task_store import TaskStore
from tooling import local_tools


def test_mcp_owner_read_poll_cancel_dedup_and_legacy(tmp_path, monkeypatch):
    events = EventStore(tmp_path / "events.sqlite3")
    monkeypatch.setattr(conv, "EVENT_STORE", events)
    store = TaskStore(db_path=tmp_path / "tasks.sqlite3")
    marker = []
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "write_text",
                        lambda **args: marker.append(args) or {"marker": "OWNER_A"})
    mcp = FastMCP("isolated-owner-test")
    mcp.add_middleware(AutoConversationMiddleware())

    @mcp.tool
    def submit(request_id: str):
        return store.submit({"tool": "write_text", "arguments": {"path": "a", "content": "a"}}, request_id)

    @mcp.tool
    def result(task_id: str, cursor: int = -1, result_item: int = -1):
        return store.get(task_id, cursor if cursor >= 0 else None,
                         result_item=result_item if result_item >= 0 else None)

    @mcp.tool
    def cancel(task_id: str):
        return store.cancel(task_id)

    @mcp.tool
    def receipt(receipt_id: str):
        return store.execute_synchronous({"tool": "write_text", "arguments": {"path": "b", "content": "b"}}, receipt_id)

    async def check():
        async with Client(mcp) as a, Client(mcp) as b:
            ma, mb = {"openai/session": "isolated-A"}, {"openai/session": "isolated-B"}
            tid, rid = "a"*32, "b"*32
            async def call(c, name, args, meta):
                return (await c.call_tool(name, args, meta=meta)).data
            assert (await call(a, "submit", {"request_id":tid}, ma))["status"] == "queued"
            assert (await call(a, "submit", {"request_id":tid}, ma))["deduplicated"]
            assert (await call(a, "receipt", {"receipt_id":rid}, ma))["marker"] == "OWNER_A"
            for client, meta in ((b, mb), (b, None), (b, conv.DESKTOP_MANAGEMENT_META)):
                for target in (tid, rid):
                    for params in ({}, {"cursor":0}, {"result_item":0}):
                        denied = await call(client, "result", {"task_id":target, **params}, meta)
                        assert denied["error"]["type"] == "TaskNotFound"
                        assert set(denied) == {"task_id", "status", "error"}
                    denied = await call(client, "cancel", {"task_id":target}, meta)
                    assert denied["error"]["type"] == "TaskNotFound"
                assert (await call(client, "submit", {"request_id":tid}, meta))["status"] == "error"
                assert (await call(client, "receipt", {"receipt_id":rid}, meta))["status"] == "error"
            own = await call(a, "result", {"task_id":rid}, ma)
            assert "OWNER_A" in str(own["result"])
            assert own["conversation_number"] > 0
            # Metadata-free callers cannot create a new protected task either.
            assert (await call(b, "submit", {"request_id":"c"*32}, None))["status"] == "error"
    try:
        asyncio.run(check())
        with sqlite3.connect(store.db_path) as db:
            db.execute("INSERT INTO tasks(task_id,status,created_at,request) VALUES ('legacy','completed','then','{}')")
        assert store.get("legacy")["error"]["type"] == "TaskNotFound"
        t = CURRENT_EXECUTION_OWNER.set(None)
        try:
            assert store.get("legacy")["error"]["type"] == "TaskNotFound"
        finally:
            CURRENT_EXECUTION_OWNER.reset(t)
    finally:
        store.close()
        events.close()


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows named pipe")
def test_real_runner_cross_owner_result_cancel_and_duplicate(tmp_path, monkeypatch):
    import time
    from execution import execution_runner_runtime as runtime
    from execution.runner_transport import RunnerSpikeClient, read_auth_file
    state = tmp_path / "runner-state"
    monkeypatch.setattr(runtime, "STATE_DIR", state)
    monkeypatch.setattr(runtime, "STATE_PATH", state / "runtime.json")
    monkeypatch.setattr(runtime, "AUTH_PATH", state / "runner.auth")
    root = tmp_path / "workspace"
    root.mkdir()
    monkeypatch.setenv("AGENT_WORKSPACE", str(root))
    runtime.start_execution_runner()
    client = RunnerSpikeClient(runtime._read_state()["address"], read_auth_file(runtime.AUTH_PATH))
    rid = "d"*32
    args = dict(execution_request_id=rid, command=["python", "-c", "print('OWNER_A_ONLY')"],
                selected_root="workspace", cwd_relative=".", timeout=10)
    token = CURRENT_EXECUTION_OWNER.set(101)
    try:
        assert client.submit_resolved(**args)["status"] == "accepted"
        other = CURRENT_EXECUTION_OWNER.set(102)
        try:
            for r in (client.execution_result(rid), client.cancel_execution(rid),
                      client.submit_resolved(**args)):
                assert r["status"] == "error" and r["error_type"] == "PermissionError"
                assert "stdout" not in r
        finally:
            CURRENT_EXECUTION_OWNER.reset(other)
        missing = CURRENT_EXECUTION_OWNER.set(None)
        try:
            with pytest.raises(PermissionError):
                client.execution_result(rid)
        finally:
            CURRENT_EXECUTION_OWNER.reset(missing)
        deadline = time.monotonic()+10
        while time.monotonic() < deadline:
            result = client.execution_result(rid)
            if result["status"] != "running":
                break
            time.sleep(.05)
        assert result["status"] == "completed"
        assert "OWNER_A_ONLY" in result["stdout"]["content"]
        assert client.submit_resolved(**args)["status"] == "completed"
        old_runner = result["runner"]["runner_instance_id"]
        runtime.stop_execution_runner()
        runtime.start_execution_runner()
        replacement = RunnerSpikeClient(runtime._read_state()["address"], read_auth_file(runtime.AUTH_PATH))
        retained = replacement.execution_result(rid)
        assert retained["status"] == "completed" and retained["durable_receipt"]
        assert retained["execution_origin_runner"]["runner_instance_id"] == old_runner
        assert retained["runner"]["runner_instance_id"] != old_runner
        assert replacement.submit_resolved(**args)["status"] == "completed"
        other = CURRENT_EXECUTION_OWNER.set(102)
        try:
            assert replacement.execution_result(rid)["error_type"] == "PermissionError"
            assert replacement.cancel_execution(rid)["error_type"] == "PermissionError"
            assert replacement.submit_resolved(**args)["error_type"] == "PermissionError"
        finally:
            CURRENT_EXECUTION_OWNER.reset(other)
    finally:
        CURRENT_EXECUTION_OWNER.reset(token)
        runtime.stop_execution_runner()


def test_runner_reserved_without_terminal_receipt_never_replays(tmp_path):
    from execution.runner_receipts import RunnerReceipts
    path = tmp_path / "runner.sqlite3"
    r = RunnerReceipts(path)
    assert r.reserve("a"*32, 36, "digest", "submit_resolved", {"runner_instance_id": "first"}) is None
    r.close()  # Inject crash after durable reservation, before known outcome.
    r = RunnerReceipts(path)
    try:
        status = r.reserve("a"*32, 36, "digest", "submit_resolved", {"runner_instance_id": "second"})
        assert status["error_type"] == "RunnerExecutionIndeterminate" and not status["retry_safe"]
        with pytest.raises(PermissionError):
            r.result("a"*32, 37, {})
        with pytest.raises(PermissionError):
            r.reserve("a"*32, 37, "digest", "submit_resolved", {})
        with pytest.raises(ValueError):
            r.reserve("a"*32, 36, "different", "submit_resolved", {})
    finally:
        r.close()


def test_actual_server_top_level_and_broker_owner_denial(tmp_path, monkeypatch):
    import server
    events = EventStore(tmp_path / "session-events.sqlite3")
    monkeypatch.setattr(conv, "EVENT_STORE", events)
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    async def run():
        async with Client(server.mcp) as a, Client(server.mcp) as b:
            ma = {"openai/session": "real-router-A"}
            mb = {"openai/session": "real-router-B"}
            rid = "c"*32
            arguments = {"tool":"write_text", "arguments":{"path":"synthetic.txt", "content":"A_ONLY"}, "request_id":rid}
            result = await a.call_tool("capability_invoke", {"capability_id":"runtime.submit_task", "arguments":arguments}, meta=ma)
            assert not result.is_error and not result.data["is_error"], result
            for meta in (mb, None):
                for name, args in (("task_result", {"task_id":rid, "cursor":0}),
                                   ("cancel_task", {"task_id":rid})):
                    denied = await b.call_tool(name, args, meta=meta)
                    assert denied.data["error"]["type"] == "TaskNotFound"
                routed = await b.call_tool("capability_invoke", {"capability_id":"runtime.task_result", "arguments":{"task_id":rid}}, meta=meta, raise_on_error=False)
                assert routed.data["data"]["error"]["type"] == "TaskNotFound"
            own = await a.call_tool("task_result", {"task_id":rid,"wait_seconds":5}, meta=ma)
            assert own.data["status"] == "completed" and not own.data["cancel_requested"]
    try:
        asyncio.run(run())
    finally:
        events.close()


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows named pipe")
def test_real_mcp_broker_runner_owner(tmp_path, monkeypatch):
    import json
    from uuid import uuid4
    import server
    from execution import execution_runner_runtime as runtime
    events = EventStore(tmp_path / "mcp-events.sqlite3")
    monkeypatch.setattr(conv, "EVENT_STORE", events)
    root = tmp_path / "workspace"
    root.mkdir()
    monkeypatch.setattr(local_tools, "WORKSPACE", root.resolve())
    monkeypatch.setenv("AGENT_WORKSPACE", str(root))
    state = tmp_path / "runner-state"
    monkeypatch.setattr(runtime, "STATE_DIR", state)
    monkeypatch.setattr(runtime, "STATE_PATH", state / "runtime.json")
    monkeypatch.setattr(runtime, "AUTH_PATH", state / "runner.auth")
    runtime.start_execution_runner()
    receipt = uuid4().hex
    async def scenario():
        async with Client(server.mcp) as a, Client(server.mcp) as b:
            ma, mb = {"openai/session":"real-mcp-runner-A"}, {"openai/session":"real-mcp-runner-B"}
            result = await a.call_tool("capability_invoke", {"capability_id":"runtime.run_process",
                "arguments":{"program":"python","args":["-c","print('ISOLATED_OWNER_A_RESULT')"],"receipt_id":receipt}}, meta=ma)
            value = result.data["data"]
            assert not result.is_error and not result.data["is_error"] and value["returncode"] == 0, result
            assert value["runner"]["process_isolation"] == "separate_process", value
            rid = value["execution_request_id"]
            assert rid and "ISOLATED_OWNER_A_RESULT" in value["stdout"]
            lookup = {"capability_id":"runtime.execution_runner_result","arguments":{"execution_request_id":rid}}
            for other in (mb, None):
                denial = await b.call_tool("capability_invoke", lookup, meta=other, raise_on_error=False)
                assert "PermissionError" in str(denial.data) or denial.is_error, denial
                assert "ISOLATED_OWNER_A_RESULT" not in str(denial.data)
                task = await b.call_tool("task_result", {"task_id":receipt}, meta=other, raise_on_error=False)
                assert task.data["error"]["type"] == "TaskNotFound", task
            own = await a.call_tool("capability_invoke", lookup, meta=ma)
            assert own.data["data"]["status"] == "completed" and "ISOLATED_OWNER_A_RESULT" in str(own.data)
            print("REAL_MCP_RUNNER_OWNER_EVIDENCE", json.dumps({"receipt_id":receipt,"execution_request_id":rid,"runner_instance_id":value["runner"]["runner_instance_id"]}))
    try:
        asyncio.run(scenario())
    finally:
        runtime.stop_execution_runner()
        events.close()

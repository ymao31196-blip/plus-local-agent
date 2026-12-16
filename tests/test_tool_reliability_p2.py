"""Cross-capability reliability regressions (no real service or user data mutations)."""
import asyncio
from threading import Event
from types import SimpleNamespace

import pytest
from fastmcp import FastMCP

from capabilities.capability_broker import CapabilityBroker
from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from mcp_runtime.mcp_client_manager import MCPClientManager, ProviderBusyError
from runtime.event_runtime import EventStore
from runtime.failure_diagnostics import exception_diagnostic, failure_projection
from runtime import task_store as tasks
from tooling.internal_tool_executor import LocalToolResult
from execution.execution_runner_runtime import RunnerExecutionIndeterminate, runner_failure_result
from browser.browser_download import _parse_helper_result


def local_broker(capability_id, store, *, data=None, schema=None, enabled=True):
    provider, remote = capability_id.split(".", 1)
    registry = CapabilityRegistry()
    registry.register_provider(provider, [CapabilityDescriptor(
        id=capability_id, provider_id=provider, remote_name=remote,
        title=remote, description=remote, input_schema=schema or {"type": "object"},
    )], enabled=enabled)
    broker = CapabilityBroker(registry, None, event_store=store)
    broker.register_internal_handler(capability_id, lambda args: data)
    return broker


@pytest.mark.parametrize("data", [
    {"status": "failed"}, {"status": "partial"},
    {"status": "cancelled"}, {"ok": False}, {"success": False, "error": "bad"},
    {"timeout": True},
])
def test_semantic_failure_return_and_audit_agree(tmp_path, data):
    store = EventStore(tmp_path / "events.sqlite3")
    try:
        broker = local_broker("fixture.action", store, data=data)
        result = asyncio.run(broker.invoke("fixture.action", {}))
        assert result["status"] == "failed" and result["is_error"]
        assert result["data"] == data
        events = store.query(capability_id="fixture.action")["events"]
        assert events[-1]["event_type"] == "capability.failed"
        assert events[-1]["payload"]["is_error"] is True
    finally:
        store.close()


@pytest.mark.parametrize("capability_id", [
    "runtime.task_result", "runtime.cancel_task", "runtime.execution_runner_result",
    "runtime.restart_status", "runtime.desktop_install_status",
    "windows.service_control_status", "core.transaction_get", "core.capability_route",
    "windows.service_control_preflight", "runtime.lifecycle_status",
    "runtime.browser_status", "computer.status",
    "software-migration.elevation_broker_status",
    "software-migration.elevated_install_status",
    "software-migration.elevated_uninstall_status",
])
def test_terminal_state_observation_is_not_failure(capability_id, tmp_path):
    store = EventStore(tmp_path / "events.sqlite3")
    try:
        broker = local_broker(capability_id, store, data={"status": "failed", "ok": False})
        result = asyncio.run(broker.invoke(capability_id, {}))
        assert result["status"] == "completed" and not result["is_error"]
        assert result["data"]["status"] == "failed"
        event = store.query(capability_id=capability_id)["events"][-1]
        assert event["event_type"] == "capability.succeeded"
        assert event["payload"]["observed_status"] == "failed"
    finally:
        store.close()


@pytest.mark.parametrize("capability_id,data,protocol_error,expected_failed", [
    ("software-migration.elevation_broker_status", {"status": "not_ready", "state": "missing"}, False, False),
    ("software-migration.elevated_install_status", {"status": "failed", "returncode": 7}, False, False),
    ("software-migration.elevated_uninstall_status", {"status": "timeout"}, False, False),
    ("computer.status", {"status": "not_ready"}, False, False),
    ("software-migration.elevation_broker_status", {"status": "error"}, False, True),
    ("software-migration.elevation_broker_status", {"status": "not_ready"}, True, True),
    ("software-migration.execute_elevated_winget_install", {"status": "not_ready"}, False, True),
    ("software-migration.execute_elevated_winget_uninstall", {"status": "not_ready"}, False, True),
    ("software-migration.elevation_broker_status", {"status": "PRIVATE_CUSTOM_STATE"}, False, False),
])
def test_external_observation_and_action_failure_are_distinct(
    tmp_path, capability_id, data, protocol_error, expected_failed,
):
    store = EventStore(tmp_path / "events.sqlite3")
    provider, remote = capability_id.split(".", 1)
    registry = CapabilityRegistry()
    registry.register_provider(provider, [CapabilityDescriptor(
        id=capability_id, provider_id=provider, remote_name=remote,
        title=remote, description=remote, input_schema={"type": "object"},
    )])
    class Manager:
        async def call_tool(self, provider, remote, args):
            return SimpleNamespace(data=data, structured_content=None,
                                   content=[], is_error=protocol_error, meta={})
    try:
        broker = CapabilityBroker(registry, Manager(), event_store=store)
        result = asyncio.run(broker.invoke(capability_id, {}))
        assert result["is_error"] is expected_failed
        assert result["status"] == ("failed" if expected_failed else "completed")
        assert result["data"] == data
        event = store.query(capability_id=capability_id)["events"][-1]
        assert event["event_type"] == ("capability.failed" if expected_failed else "capability.succeeded")
        assert event["payload"]["is_error"] is expected_failed
        if not expected_failed and data["status"] != "PRIVATE_CUSTOM_STATE":
            assert event["payload"]["observed_status"] == data["status"]
        else:
            assert "observed_status" not in event["payload"]
        assert "PRIVATE_CUSTOM_STATE" not in str(event)
    finally:
        store.close()


def test_preflight_rejections_are_logged_without_arguments(tmp_path):
    store = EventStore(tmp_path / "events.sqlite3")
    try:
        broker = local_broker("fixture.action", store, schema={
            "type": "object", "properties": {"count": {"type": "integer"}},
            "required": ["count"], "additionalProperties": False,
        })
        seen = []
        broker._internal_handlers["fixture.action"] = lambda args: seen.append(args)
        with pytest.raises(ValueError, match="Invalid arguments"):
            asyncio.run(broker.invoke("fixture.action", {"count": "PRIVATE_VALUE"}))
        events = store.query(capability_id="fixture.action")["events"]
        assert len(events) == 1 and events[0]["event_type"] == "capability.failed"
        payload = events[0]["payload"]
        assert payload["failure_class"] == "validation_error"
        assert payload["failure_stage"] == "preflight"
        assert failure_projection(payload)["failure_stage"] == "preflight"
        assert "PRIVATE_VALUE" not in str(events)
        assert seen == []
    finally:
        store.close()


def test_unavailable_known_capability_is_not_provider_invocation(tmp_path):
    store = EventStore(tmp_path / "events.sqlite3")
    try:
        broker = local_broker("fixture.action", store, enabled=False)
        with pytest.raises(ValueError, match="unavailable"):
            asyncio.run(broker.invoke("fixture.action", {}))
        payload = store.query(capability_id="fixture.action")["events"][-1]["payload"]
        assert payload["failure_class"] == "dependency_error"
        assert payload["failure_detail"] == "capability_unavailable"
    finally:
        store.close()


def test_mcp_protocol_error_is_returned_not_replayed(tmp_path):
    mcp = FastMCP("p2-test")
    seen = []
    @mcp.tool
    def reject() -> str:
        seen.append(1)
        raise RuntimeError("business rejected")
    async def scenario():
        registry = CapabilityRegistry()
        manager = MCPClientManager(registry)
        manager.add_provider("fixture", mcp)
        await manager.discover_provider("fixture")
        broker = CapabilityBroker(registry, manager)
        out = await broker.invoke("fixture.reject", {}, confirmation="INVOKE")
        assert out["is_error"] and out["status"] == "failed"
        assert "business rejected" in str(out["content"])
        assert manager.provider_status("fixture")["state"] == "ready"
        assert registry.describe("fixture.reject")["available"]
    asyncio.run(scenario())
    assert seen == [1]


def test_persistent_queue_timeout_keeps_provider_and_active_call(monkeypatch):
    mcp = FastMCP("p2-queue")
    @mcp.tool
    def ok() -> str:
        return "ok"
    async def scenario():
        registry = CapabilityRegistry()
        manager = MCPClientManager(registry, invoke_timeout=0.06)
        manager.add_provider("fixture", mcp, persistent_session=True)
        await manager.discover_provider("fixture")
        lock = manager._persistent_locks["fixture"]
        drop = []
        async def forbidden(pid):
            drop.append(pid)
        monkeypatch.setattr(manager, "_drop_persistent_client", forbidden)
        async with lock:
            with pytest.raises(ProviderBusyError, match="not submitted") as error:
                await manager.call_tool("fixture", "ok", {})
        assert exception_diagnostic(error.value) == {
            "failure_class": "timeout", "failure_detail": "provider_queue_timeout"}
        assert not drop
        assert manager.provider_status("fixture")["state"] == "ready"
        assert registry.describe("fixture.ok")["available"]
        # Restore real cleanup and verify the original provider is usable.
        monkeypatch.undo()
        manager._invoke_timeouts["fixture"] = 5
        result = await manager.call_tool("fixture", "ok", {})
        assert not result.is_error
        await manager.close_provider_session("fixture")
    asyncio.run(scenario())


def test_cancelled_broker_invocation_has_terminal_audit(tmp_path):
    store = EventStore(tmp_path / "events.sqlite3")
    try:
        broker = local_broker("fixture.action", store)
        async def cancel(_args):
            raise asyncio.CancelledError()
        broker._internal_handlers["fixture.action"] = cancel
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(broker.invoke("fixture.action", {}))
        events = store.query(capability_id="fixture.action")["events"]
        assert [e["event_type"] for e in events] == ["capability.before_invoke", "capability.failed"]
        assert events[-1]["payload"]["failure_class"] == "cancelled"
    finally:
        store.close()


def test_managed_output_business_failure_preserves_error_without_import(tmp_path, monkeypatch):
    from tooling import local_tools
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    registry = CapabilityRegistry()
    registry.register_provider("fixture", [CapabilityDescriptor(
        id="fixture.make", provider_id="fixture", remote_name="make",
        title="Make", description="Make", input_schema={"type":"object"},
        artifact_outputs=True, artifact_contract={
            "transport":"local_path", "inputs":[], "outputs":[],
            "output_paths":{"output_path":{"filename":"result.txt"}},
        },
    )])
    class Manager:
        async def call_tool(self, provider, remote, args):
            assert "output_path" in args
            return SimpleNamespace(data={"status":"error","message":"provider failed"},
                                   structured_content=None,
                                   content=[{"type":"text","text":"provider failed"}],
                                   is_error=False, meta={})
    result = asyncio.run(CapabilityBroker(registry, Manager()).invoke("fixture.make", {}))
    assert result["status"] == "failed" and result["is_error"]
    assert result["artifacts"] == []
    assert result["content"][0]["text"] == "provider failed"


def test_browser_helper_does_not_parse_protocol_error_as_metadata():
    with pytest.raises(ValueError, match="helper failed"):
        _parse_helper_result(SimpleNamespace(is_error=True, content=[]))


def test_indeterminate_runner_is_not_confirmed_cancellation(monkeypatch):
    entered, release = Event(), Event()
    request_id = "f"*32
    def fake(tool, args):
        entered.set()
        assert release.wait(5)
        result = runner_failure_result(RunnerExecutionIndeterminate(request_id, "lost reply"))
        return LocalToolResult(tool, False, result, result["error"])
    monkeypatch.setattr(tasks, "execute_local_tool", fake)
    store = tasks.TaskStore()
    try:
        task_id = store.submit({"tool":"run_process","arguments":{"program":"python"}})["task_id"]
        assert entered.wait(5)
        assert store.cancel(task_id)["cancel_requested"]
        release.set()
        record = store.get(task_id, wait_seconds=5)
        assert record["status"] == "failed"
        assert record["cancel_requested"]
        assert record["result"]["result"]["execution_request_id"] == request_id
        assert record["result"]["result"]["retry_safe"] is False
        assert record["error"]["type"] == "RunnerExecutionIndeterminate"
    finally:
        release.set()
        store.close()



def test_late_cancel_does_not_override_completed_runner_result(monkeypatch):
    entered, release = Event(), Event()
    def fake(tool, args):
        entered.set()
        assert release.wait(5)
        return LocalToolResult(tool, True, {"returncode": 0, "production": {"status": "runner"}})
    monkeypatch.setattr(tasks, "execute_local_tool", fake)
    store = tasks.TaskStore()
    try:
        task_id = store.submit({"tool":"run_process","arguments":{"program":"python"}})["task_id"]
        assert entered.wait(5)
        assert store.cancel(task_id)["cancel_requested"]
        release.set()
        record = store.get(task_id, wait_seconds=5)
        assert record["status"] == "completed"
        assert record["cancel_requested"] is True
        assert record["error"] is None
    finally:
        release.set()
        store.close()


@pytest.mark.parametrize("timestamp", ["2026-11-27T12:00:00", "2099-01-01T00:00:00+00:00"])
def test_lifecycle_corrupt_or_future_timestamp_is_not_ready(tmp_path, monkeypatch, timestamp):
    import json
    from runtime import runtime_lifecycle
    path = tmp_path / "broker_status.json"
    path.write_text(json.dumps({"state":"running","pid":123,"updated_at":timestamp}), encoding="utf-8")
    monkeypatch.setattr(runtime_lifecycle, "BROKER_STATUS", path)
    monkeypatch.setattr(runtime_lifecycle, "_pid_alive", lambda pid: True)
    value = runtime_lifecycle._broker_snapshot()
    assert value["stale"] and not value["ready"]

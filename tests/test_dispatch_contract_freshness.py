"""P26: reviewed contracts cannot drift before remote dispatch."""
import asyncio
from dataclasses import replace

import pytest
from fastmcp import FastMCP

from capabilities.capability_broker import CapabilityBroker
from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from mcp_runtime import mcp_client_manager as manager_module
from mcp_runtime.mcp_client_manager import MCPClientManager, APPROVED_CONTRACT
from runtime.event_runtime import EventStore
from runtime.failure_diagnostics import result_diagnostic, failure_projection


async def ready_provider(provider="demo", persistent=False):
    calls = []
    mcp = FastMCP("dispatch-test")

    @mcp.tool
    def echo(value: str, output: str = "") -> dict:
        calls.append((value, output))
        return {"echo": value}

    registry = CapabilityRegistry()
    manager = MCPClientManager(registry, invoke_timeout=5)
    manager.add_provider(provider, mcp, persistent_session=persistent)
    assert (await manager.discover_provider(provider))["state"] == "ready"
    return registry, manager, calls


def assert_conflict(result):
    assert result["status"] == "failed" and result["is_error"]
    assert result["artifacts"] == []
    data = result["data"]
    assert data["error"]["type"] == "ProviderContractChanged"
    assert data["request_submitted"] is False
    assert data["execution_complete"] is False
    assert data["retry_safe"] is False
    assert data["retry_after_rediscovery"] is True
    expected = {"failure_class": "validation_error", "failure_detail": "provider_contract_changed"}
    assert result_diagnostic(result) == expected
    assert failure_projection(expected) == expected


@pytest.mark.parametrize("mutation", ["schema", "policy", "remote", "removed", "disabled", "same", "unrelated"])
def test_queued_dispatch_uses_reviewed_contract(monkeypatch, tmp_path, mutation):
    async def scenario():
        registry, manager, calls = await ready_provider()
        original = registry._capabilities["demo.echo"]
        store = EventStore(tmp_path / "events.sqlite3")
        broker = CapabilityBroker(registry, manager, event_store=store)
        lock = manager._persistent_locks["demo"]
        entered = asyncio.Event()
        original_call = manager.call_tool

        async def queued(*args, **kwargs):
            entered.set()
            return await original_call(*args, **kwargs)

        monkeypatch.setattr(manager, "call_tool", queued)
        try:
            await lock.acquire()
            task = asyncio.create_task(broker.invoke("demo.echo", {"value": "hello"}, confirmation="INVOKE"))
            try:
                await asyncio.wait_for(entered.wait(), 2)
                if mutation == "schema":
                    changed_schema = {"type": "object", "properties": {"value": {"type": "string"}}}
                    registry.register_provider("demo", [replace(original, input_schema=changed_schema)])
                elif mutation == "policy":
                    registry.register_provider("demo", [replace(original, risk_level="destructive", requires_transaction=True)])
                elif mutation == "remote":
                    registry.register_provider("demo", [replace(original, remote_name="other")])
                elif mutation == "removed":
                    registry.remove_provider("demo")
                elif mutation == "disabled":
                    registry.set_provider_enabled("demo", False)
                elif mutation == "same":
                    registry.register_provider("demo", [replace(original)])
                else:
                    registry.register_provider("other", [replace(original, id="other.echo", provider_id="other")])
            finally:
                lock.release()
            result = await asyncio.wait_for(task, 5)
            if mutation in {"same", "unrelated"}:
                assert result["status"] == "completed"
                assert calls == [("hello", "")]
            else:
                assert_conflict(result)
                assert calls == []
                failed = store.query(event_types=["capability.failed"])["events"]
                assert len(failed) == 1
                assert failed[0]["payload"]["failure_detail"] == "provider_contract_changed"
                assert manager.provider_status("demo")["state"] == "ready"
                registry.register_provider("demo", [original])
                recovered = await broker.invoke("demo.echo", {"value": "new"}, confirmation="INVOKE")
                assert recovered["status"] == "completed" and calls == [("new", "")]
            assert APPROVED_CONTRACT.get() is None
        finally:
            store.close()
            await manager.close_all_persistent_sessions()

    asyncio.run(scenario())


def test_gate_cannot_authorize_replacement_contract(tmp_path):
    async def scenario():
        registry, manager, calls = await ready_provider()
        original = registry._capabilities["demo.echo"]

        class Gate:
            def evaluate(self, context):
                registry.register_provider("demo", [replace(original, tags=("changed",))])
                return {"decision": "allow"}

        broker = CapabilityBroker(registry, manager, gate_hooks=Gate())
        try:
            assert_conflict(await broker.invoke("demo.echo", {"value": "hello"}, confirmation="INVOKE"))
            assert calls == []
            assert APPROVED_CONTRACT.get() is None
        finally:
            await manager.close_all_persistent_sessions()

    asyncio.run(scenario())


@pytest.mark.parametrize("persistent", [False, True])
def test_contract_rechecked_after_connection_await(monkeypatch, persistent):
    async def scenario():
        registry, manager, calls = await ready_provider(persistent=persistent)
        original = registry._capabilities["demo.echo"]
        started = asyncio.Event()
        resume = asyncio.Event()

        class Connection:
            async def __aenter__(self):
                started.set()
                await resume.wait()
                return self
            async def __aexit__(self, *_):
                return False
            async def call_tool(self, *_args, **_kwargs):
                calls.append("remote called")
                raise AssertionError("stale request reached provider")

        connection = Connection()
        if persistent:
            async def delayed_client(_provider):
                return await connection.__aenter__()
            monkeypatch.setattr(manager, "_ensure_persistent_client", delayed_client)
        else:
            monkeypatch.setattr(manager_module, "Client", lambda *_args, **_kwargs: connection)
        try:
            broker = CapabilityBroker(registry, manager)
            task = asyncio.create_task(broker.invoke("demo.echo", {"value": "hello"}, confirmation="INVOKE"))
            await asyncio.wait_for(started.wait(), 2)
            registry.register_provider("demo", [replace(original, risk_level="destructive")])
            resume.set()
            assert_conflict(await asyncio.wait_for(task, 5))
            assert calls == []
            assert manager.provider_status("demo")["state"] == "ready"
        finally:
            resume.set()
            await manager.close_all_persistent_sessions()

    asyncio.run(scenario())


def test_artifact_preparation_is_cleaned_on_queued_contract_change(monkeypatch, tmp_path):
    from tooling import local_tools

    async def scenario():
        registry, manager, calls = await ready_provider()
        monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path)
        original = replace(registry._capabilities["demo.echo"], artifact_contract={
            "transport": "local_path", "output_paths": {"output": {"filename": "echo.txt"}},
        })
        registry.register_provider("demo", [original])
        broker = CapabilityBroker(registry, manager)
        lock = manager._persistent_locks["demo"]
        entered = asyncio.Event()
        original_call = manager.call_tool
        staged = []
        async def queued(provider, name, arguments):
            from pathlib import Path
            staged.append(Path(arguments["output"]).parent)
            assert staged[0].is_dir()
            entered.set()
            return await original_call(provider, name, arguments)
        monkeypatch.setattr(manager, "call_tool", queued)
        try:
            await lock.acquire()
            task = asyncio.create_task(broker.invoke("demo.echo", {"value": "hello"}, confirmation="INVOKE"))
            try:
                await asyncio.wait_for(entered.wait(), 2)
                registry.register_provider("demo", [replace(original, artifact_contract={
                    "transport": "local_path", "output_paths": {"output": {"filename": "changed.txt"}},
                })])
            finally:
                lock.release()
            assert_conflict(await asyncio.wait_for(task, 5))
            assert calls == []
            assert staged and not staged[0].exists()
        finally:
            await manager.close_all_persistent_sessions()

    asyncio.run(scenario())


def test_queue_timeout_checks_freshness_before_marking_retry_safe(monkeypatch):
    async def scenario():
        registry, manager, calls = await ready_provider()
        original = registry._capabilities["demo.echo"]
        manager._invoke_timeouts["demo"] = 0.1
        broker = CapabilityBroker(registry, manager)
        lock = manager._persistent_locks["demo"]
        entered = asyncio.Event()
        original_call = manager.call_tool
        async def queued(*args, **kwargs):
            entered.set()
            return await original_call(*args, **kwargs)
        monkeypatch.setattr(manager, "call_tool", queued)
        try:
            await lock.acquire()
            try:
                task = asyncio.create_task(broker.invoke("demo.echo", {"value": "hello"}, confirmation="INVOKE"))
                await asyncio.wait_for(entered.wait(), 2)
                registry.register_provider("demo", [replace(original, risk_level="destructive")])
                assert_conflict(await asyncio.wait_for(task, 5))
            finally:
                lock.release()
            assert calls == []
        finally:
            await manager.close_all_persistent_sessions()
    asyncio.run(scenario())


def test_browser_download_helper_never_dispatches_stale_contract(monkeypatch):
    from browser.browser_download import PROVIDER_ID, REMOTE_HELPER_TOOL, browser_download_descriptor

    async def scenario():
        registry, manager, calls = await ready_provider(provider=PROVIDER_ID)
        descriptor = browser_download_descriptor()
        registry.register_provider(PROVIDER_ID, [descriptor])
        broker = CapabilityBroker(registry, manager)
        lock = manager._persistent_locks[PROVIDER_ID]
        entered = asyncio.Event()
        original_call = manager.call_tool
        async def queued(provider, name, arguments):
            assert name == REMOTE_HELPER_TOOL
            entered.set()
            return await original_call(provider, name, arguments)
        async def forbidden_recovery():
            raise AssertionError("contract conflict must not recover or restart browser")
        monkeypatch.setattr(manager, "call_tool", queued)
        monkeypatch.setattr(broker, "_restore_browser_provider_after_failure", forbidden_recovery)
        try:
            await lock.acquire()
            task = asyncio.create_task(broker.invoke("browser.download", {"target": "f2e172"}))
            try:
                await asyncio.wait_for(entered.wait(), 2)
                registry.register_provider(PROVIDER_ID, [replace(descriptor, requires_confirmation=True)])
            finally:
                lock.release()
            assert_conflict(await asyncio.wait_for(task, 5))
            assert calls == []
        finally:
            await manager.close_all_persistent_sessions()

    asyncio.run(scenario())

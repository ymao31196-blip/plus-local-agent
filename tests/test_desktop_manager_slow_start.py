"""Controlled Manager entry-point tests; never launch or inspect host services."""
import asyncio
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from desktop_runtime import manager as manager_module
from desktop_runtime.manager import Manager


@pytest.fixture
def launch(tmp_path, monkeypatch):
    manager = Manager(tmp_path / "data", tmp_path / "resources")
    manager.config.value["browser_enabled"] = False
    clock = SimpleNamespace(now=0.0)
    def advance(seconds):
        clock.now += seconds
    monkeypatch.setattr(manager_module, "time", SimpleNamespace(
        monotonic=lambda: clock.now, sleep=advance, time=lambda: clock.now))
    monkeypatch.setattr(manager, "_component_operation_gate", nullcontext)
    monkeypatch.setattr(manager, "_runtime_launch", lambda: (["unused"], {}))
    monkeypatch.setattr(manager, "_ensure_execution_runner", Mock())
    monkeypatch.setattr(manager, "_free_port", Mock())
    monkeypatch.setattr(manager, "_start_pet_if_selected", Mock())
    monkeypatch.setattr(manager._lifecycle_supervisor, "start", Mock())
    process = SimpleNamespace(pid=124, returncode=None)
    process.poll = lambda: process.returncode
    def spawn(role, command, env):
        manager.children[role] = process
        return process
    monkeypatch.setattr(manager, "_spawn", spawn)
    monkeypatch.setattr(manager, "_probe", AsyncMock(return_value=True))
    monkeypatch.setattr(manager, "_management_mcp", AsyncMock(return_value={"data": {"providers": []}}))
    return manager, clock, process


def test_ready_before_127s_optional_start_remains_ready(launch):
    manager, clock, process = launch
    # Advance only Manager's monotonic clock. No real sockets, handlers or sleep.
    def slow_start():
        assert manager._probe.await_count == 1
        clock.now += 127.625
        engine.child = process
        engine.ready = {"port": 48765}
    engine = SimpleNamespace(child=None, start=slow_start)
    manager.mode_engine = engine
    result = manager.dispatch("start", {})
    assert result["runtime"] == "ready" and result["mode_engine"]["state"] == "ready"
    assert result["component_observations"]["providers"] == "observed"
    assert manager.children["runtime"] is process and process.poll() is None
    assert any("mode-engine-verify-and-start complete (127.62s)" in x for x in manager.logs)


def test_post_ready_status_error_is_not_mislabeled_or_teardown(launch, monkeypatch):
    manager, clock, process = launch
    sentinel = Mock(side_effect=RuntimeError("status fixture"))
    monkeypatch.setattr(manager, "status", sentinel)
    monkeypatch.setattr(manager, "stop", Mock())
    with pytest.raises(RuntimeError, match="status fixture"):
        manager.dispatch("start", {})
    manager.stop.assert_not_called()
    sentinel.assert_called_once()
    assert manager._probe.await_count == 1
    assert manager.children["runtime"] is process
    assert any("startup-status failed: RuntimeError" in x for x in manager.logs)
    assert not any("status fixture" in x for x in manager.logs)


def test_genuinely_failing_mcp_is_not_ready(launch, monkeypatch):
    manager, clock, process = launch
    async def reject(verify=False):
        process.returncode = 1
        raise RuntimeError("test")
    monkeypatch.setattr(manager, "_probe", reject)
    monkeypatch.setattr(manager, "stop", Mock())
    with pytest.raises(RuntimeError, match="failed to become MCP-ready"):
        manager.dispatch("start", {})
    manager.stop.assert_called_once()
    manager._lifecycle_supervisor.start.assert_not_called()


def test_optional_probe_budget_does_not_change_runtime_evidence(launch, monkeypatch):
    manager, clock, process = launch
    manager.config.value["browser_enabled"] = True
    manager.children["runtime"] = process
    cancelled = []
    async def slow(*args, **kwargs):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(True)
    def bounded(probe):
        return Manager._status_observation(probe, timeout=0.01)
    monkeypatch.setattr(manager, "_status_observation", bounded)
    monkeypatch.setattr(manager, "_browser_probe", slow)
    monkeypatch.setattr(manager, "_management_mcp", slow)
    result = manager.dispatch("status", {})
    assert cancelled == [True, True]
    assert result["runtime"] == "ready"
    assert result["browser"] == "starting_or_unavailable"
    assert result["skills"]["state"] == "not_observed"
    assert result["component_observations"] == {"browser": "timed_out", "providers": "timed_out"}
    assert not result["last_error"] and not result["local_mcp_verified"]


def test_provider_error_distinct_from_no_provider(launch, monkeypatch):
    manager, clock, process = launch
    manager.children["runtime"] = process
    monkeypatch.setattr(manager, "_management_mcp", AsyncMock(side_effect=ValueError("private fixture")))
    result = manager.dispatch("status", {})
    assert result["component_observations"]["providers"] == "failed"
    assert result["skills"]["state"] == "not_observed"
    assert result["runtime"] == "ready" and "private fixture" not in str(result)
    monkeypatch.setattr(manager, "_management_mcp", AsyncMock(return_value={"data": {"providers": []}}))
    result = manager.dispatch("status", {})
    assert result["component_observations"]["providers"] == "observed"
    assert result["skills"]["state"] == "not_connected"

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from desktop_runtime.lifecycle_supervisor import DesktopLifecycleSupervisor
from desktop_runtime.manager import Manager


class FakeProcess:
    def __init__(self, pid, returncode=None):
        self.pid = pid
        self.returncode = returncode

    def poll(self):
        return self.returncode


def _wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("Timed out waiting for expected lifecycle state")


def _queue_request(supervisor, request_id, *, expected_pid=1234, requested_by="runtime.restart_http"):
    created = datetime.now(timezone.utc)
    request = {
        "schema_version": 1,
        "request_id": request_id,
        "kind": "restart_http",
        "created_at": created.isoformat(),
        "not_before": (created + timedelta(milliseconds=150)).isoformat(),
        "expected_http_pid": expected_pid,
        "requested_by": requested_by,
    }
    status = {
        "schema_version": 1,
        "request_id": request_id,
        "kind": "restart_http",
        "state": "queued",
        "created_at": created.isoformat(),
        "updated_at": created.isoformat(),
        "expected_http_pid": expected_pid,
        "not_before": request["not_before"],
    }
    request_path = supervisor.state_dir / f"{request_id}.request.json"
    status_path = supervisor.state_dir / f"{request_id}.status.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    status_path.write_text(json.dumps(status), encoding="utf-8")
    return status_path, request_path


def test_desktop_supervisor_processes_durable_request_and_maintains_heartbeat(tmp_path):
    calls = []
    data_root = tmp_path / "data"
    supervisor = DesktopLifecycleSupervisor(
        data_root,
        lambda request, heartbeat: (
            calls.append(request["expected_http_pid"]),
            heartbeat(),
            {
                "old_pid": request["expected_http_pid"],
                "new_pid": 5678,
                "tunnel_pid": 9999,
                "tunnel_listening": True,
            },
        )[-1],
    )

    supervisor.start()
    broker_status = json.loads(
        (data_root / "state/lifecycle/broker_status.json").read_text(encoding="utf-8")
    )
    assert broker_status["state"] == "running"
    assert broker_status["pid"] == os.getpid()

    request_id = "a" * 32
    status_path, request_path = _queue_request(supervisor, request_id)
    completed = _wait_for(
        lambda: (
            value
            if (value := json.loads(status_path.read_text(encoding="utf-8"))).get("state")
            == "completed"
            else None
        )
    )

    assert calls == [1234]
    assert completed["result"] == {
        "old_pid": 1234,
        "new_pid": 5678,
        "tunnel_pid": 9999,
        "tunnel_listening": True,
    }
    assert not request_path.exists()

    supervisor.stop()
    stopped = json.loads(
        (data_root / "state/lifecycle/broker_status.json").read_text(encoding="utf-8")
    )
    assert stopped["state"] == "stopped"


def test_desktop_supervisor_rejects_unapproved_request_source(tmp_path):
    calls = []
    supervisor = DesktopLifecycleSupervisor(
        tmp_path / "data",
        lambda request, heartbeat: calls.append(request),
    )
    supervisor.start()
    status_path, request_path = _queue_request(
        supervisor,
        "b" * 32,
        requested_by="untrusted.source",
    )

    failed = _wait_for(
        lambda: (
            value
            if (value := json.loads(status_path.read_text(encoding="utf-8"))).get("state")
            == "failed"
            else None
        )
    )

    assert failed["exception_type"] == "ValueError"
    assert calls == []
    assert not request_path.exists()
    supervisor.stop()


def test_manager_restart_requires_exact_owned_runtime_pid(tmp_path, monkeypatch):
    manager = Manager(tmp_path / "data", tmp_path / "resources")
    old_process = FakeProcess(1234)
    manager.children["runtime"] = old_process
    terminated = []
    monkeypatch.setattr(
        "desktop_runtime.manager.terminate_owned_process_tree",
        lambda process: terminated.append(process),
    )

    with pytest.raises(RuntimeError, match="does not match"):
        manager._restart_runtime_for_lifecycle_request(
            {"expected_http_pid": 5678},
            lambda: None,
        )

    assert manager.children["runtime"] is old_process
    assert old_process.poll() is None
    assert terminated == []


def test_manager_restart_relaunches_http_and_preserves_tunnel(tmp_path, monkeypatch):
    manager = Manager(tmp_path / "data", tmp_path / "resources")
    old_process = FakeProcess(1234)
    tunnel_process = FakeProcess(9999)
    runner_process = FakeProcess(7777)
    new_process = FakeProcess(5678)
    manager.children["runtime"] = old_process
    manager.children["tunnel"] = tunnel_process
    manager.children["runner"] = runner_process
    terminated = []
    heartbeats = []

    def terminate(process):
        terminated.append(process.pid)
        process.returncode = 0

    def spawn(role, command, env):
        assert role == "runtime"
        manager.children[role] = new_process
        return new_process

    async def probe():
        return True

    monkeypatch.setattr("desktop_runtime.manager.terminate_owned_process_tree", terminate)
    monkeypatch.setattr(manager, "_runtime_launch", lambda: (["pla-runtime.exe", "runtime"], {}))
    monkeypatch.setattr(manager, "_spawn", spawn)
    monkeypatch.setattr(manager, "_probe", probe)
    monkeypatch.setattr(manager, "_start_pet_if_selected", lambda: True)
    monkeypatch.setattr(manager, "_port_listening", lambda port: port == manager.config.value["health_port"])

    result = manager._restart_runtime_for_lifecycle_request(
        {"expected_http_pid": 1234},
        lambda: heartbeats.append(True),
    )

    assert terminated == [1234]
    assert manager.children["runtime"] is new_process
    assert manager.children["tunnel"] is tunnel_process
    assert manager.children["runner"] is runner_process
    assert runner_process.poll() is None
    assert result == {
        "old_pid": 1234,
        "new_pid": 5678,
        "tunnel_pid": 9999,
        "tunnel_listening": True,
    }
    assert heartbeats == [True]
    assert manager.runtime_started_at is not None


def test_manager_refuses_http_restart_if_owned_runner_is_missing(tmp_path, monkeypatch):
    manager = Manager(tmp_path / "data", tmp_path / "resources")
    old_process = FakeProcess(1234)
    manager.children["runtime"] = old_process
    terminated = []
    monkeypatch.setattr("desktop_runtime.manager.terminate_owned_process_tree", terminated.append)
    with pytest.raises(RuntimeError, match="Execution Runner is not running"):
        manager._restart_runtime_for_lifecycle_request(
            {"expected_http_pid": 1234}, lambda: None,
        )
    assert terminated == []
    assert manager.children["runtime"] is old_process


def test_desktop_runner_capabilities_cannot_change_manager_ownership(monkeypatch):
    from execution import execution_runner_capabilities as caps
    monkeypatch.setenv("PLA_DESKTOP_RUNTIME", "1")
    monkeypatch.setattr(caps, "execution_runner_status", lambda: {"production_ready": True})
    monkeypatch.setattr(caps, "start_execution_runner", lambda: pytest.fail("must not launch from HTTP"))
    monkeypatch.setattr(caps, "stop_execution_runner", lambda: pytest.fail("must not stop from HTTP"))
    assert caps._start_runner_capability()["status"] == "already_running"
    with pytest.raises(RuntimeError, match="Desktop Manager owns"):
        caps._stop_runner_capability()
    monkeypatch.setattr(caps, "execution_runner_status", lambda: {"production_ready": False})
    with pytest.raises(RuntimeError, match="Desktop Manager owns"):
        caps._start_runner_capability()


def test_manager_starts_and_stops_supervisor_with_runtime(tmp_path, monkeypatch):
    manager = Manager(tmp_path / "data", tmp_path / "resources")
    process = FakeProcess(4321)
    manager.children["runtime"] = process
    runner = FakeProcess(7654)
    manager.children["runner"] = runner
    monkeypatch.setattr(manager, "status", lambda: {"runtime": "ready"})
    monkeypatch.setattr(
        "desktop_runtime.manager.terminate_owned_process_tree",
        lambda child: setattr(child, "returncode", 0),
    )

    assert manager.start() == {"runtime": "ready"}
    broker_status_path = manager.config.root / "state/lifecycle/broker_status.json"
    running = json.loads(broker_status_path.read_text(encoding="utf-8"))
    assert running["state"] == "running"
    assert running["pid"] == os.getpid()

    manager.stop()
    assert runner.poll() is not None
    assert "runner" not in manager.children
    stopped = json.loads(broker_status_path.read_text(encoding="utf-8"))
    assert stopped["state"] == "stopped"

    
def test_supervisor_concurrent_start_is_idempotent_and_requests_are_serial(tmp_path):
    from threading import Lock, Thread

    calls = []
    active = 0
    max_active = 0
    guard = Lock()

    def restart(request, heartbeat):
        nonlocal active, max_active
        with guard:
            active += 1
            max_active = max(max_active, active)
        calls.append(request["request_id"])
        time.sleep(0.08)
        heartbeat()
        with guard:
            active -= 1
        return {"old_pid": request["expected_http_pid"], "new_pid": 5678}

    supervisor = DesktopLifecycleSupervisor(tmp_path / "data", restart)
    starters = [Thread(target=supervisor.start) for _ in range(16)]
    for thread in starters:
        thread.start()
    for thread in starters:
        thread.join(timeout=2)
        assert not thread.is_alive()

    first_id, second_id = "c" * 32, "d" * 32
    first_status, _ = _queue_request(supervisor, first_id)
    second_status, _ = _queue_request(supervisor, second_id)

    for status_path in (first_status, second_status):
        _wait_for(
            lambda path=status_path: (
                value
                if (value := json.loads(path.read_text(encoding="utf-8"))).get("state")
                == "completed"
                else None
            )
        )

    assert sorted(calls) == sorted([first_id, second_id])
    assert max_active == 1
    supervisor.stop()


def test_supervisor_stop_waits_for_inflight_restart_before_reporting_stopped(tmp_path):
    from threading import Event, Thread

    entered = Event()
    release = Event()
    supervisor = DesktopLifecycleSupervisor(
        tmp_path / "data",
        lambda request, heartbeat: (
            entered.set(),
            release.wait(timeout=5),
            {"old_pid": request["expected_http_pid"], "new_pid": 5678},
        )[-1],
    )
    supervisor.start()
    request_id = "e" * 32
    status_path, _ = _queue_request(supervisor, request_id)
    assert entered.wait(timeout=5)

    stopper = Thread(target=supervisor.stop)
    stopper.start()
    assert supervisor._stop_event.wait(timeout=2)
    broker_status = json.loads(
        (supervisor.state_dir / "broker_status.json").read_text(encoding="utf-8")
    )
    assert broker_status["state"] == "running"
    assert broker_status["current_request_id"] == request_id

    release.set()
    stopper.join(timeout=5)
    assert not stopper.is_alive()
    completed = json.loads(status_path.read_text(encoding="utf-8"))
    stopped = json.loads(
        (supervisor.state_dir / "broker_status.json").read_text(encoding="utf-8")
    )
    assert completed["state"] == "completed"
    assert stopped["state"] == "stopped"



def test_atomic_write_retries_transient_replace_denial(tmp_path, monkeypatch):
    from desktop_runtime import config

    original_replace = config.os.replace
    attempts = 0

    def transient_replace(source, destination):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise PermissionError("temporary Windows file-sharing violation")
        return original_replace(source, destination)

    monkeypatch.setattr(config.os, "replace", transient_replace)
    target = tmp_path / "status.json"
    config.atomic_write(target, b'{"state":"completed"}')

    assert attempts == 3
    assert target.read_bytes() == b'{"state":"completed"}'

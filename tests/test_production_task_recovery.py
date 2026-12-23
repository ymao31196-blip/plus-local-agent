import json
from pathlib import Path
import sqlite3
import sys
import time

import pytest

from execution import execution_runner_runtime as runner_runtime
from tooling import local_tools
from runtime.task_store import TaskStore


def _redirect_runner_state(tmp_path: Path, monkeypatch) -> None:
    state_dir = tmp_path / "runner-state"
    monkeypatch.setattr(runner_runtime, "STATE_DIR", state_dir)
    monkeypatch.setattr(runner_runtime, "STATE_PATH", state_dir / "runtime.json")
    monkeypatch.setattr(runner_runtime, "AUTH_PATH", state_dir / "runner.auth")


def _prepare_db(path: Path) -> None:
    store = TaskStore(db_path=path)
    assert store.initialize()["status"] == "ready"
    store.close()


def test_running_production_task_recovers_from_runner_ledger(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv("AGENT_WORKSPACE", str(workspace.resolve()))
    monkeypatch.setattr(local_tools, "WORKSPACE", workspace.resolve())
    _redirect_runner_state(tmp_path, monkeypatch)
    started = runner_runtime.start_execution_runner()
    request_id = "4" * 32
    task_id = "recover-task"
    db_path = tmp_path / "tasks.sqlite3"
    try:
        state = runner_runtime._read_state()
        client = runner_runtime._client_from_state(state)
        submitted = client.submit_resolved(
            execution_request_id=request_id,
            command=[
                sys.executable,
                "-c",
                "import time; time.sleep(0.35); print('RECOVERED_TASK_OK')",
            ],
            selected_root="workspace",
            cwd_relative=".",
            timeout=10,
        )
        assert submitted["status"] in {"accepted", "running", "completed"}

        _prepare_db(db_path)
        request = {
            "tool": "run_process",
            "arguments": {
                "program": sys.executable,
                "args": [
                    "-c",
                    "import time; time.sleep(0.35); print('RECOVERED_TASK_OK')",
                ],
                "root": "workspace",
            },
        }
        now = "2026-01-01T00:00:00+00:00"
        with sqlite3.connect(db_path) as db:
            db.execute(
                "INSERT INTO tasks(task_id,status,created_at,started_at,request,conversation_number) "
                "VALUES (?, 'running', ?, ?, ?, -1)",
                (task_id, now, now, json.dumps(request)),
            )
            db.execute(
                "INSERT INTO events(task_id,kind,created_at,data) VALUES (?, ?, ?, ?)",
                (
                    task_id,
                    "execution_started",
                    now,
                    json.dumps(
                        {
                            "backend_preference": "production_runner",
                            "execution_request_id": request_id,
                            "runner": started["runner"],
                        }
                    ),
                ),
            )

        recovered = TaskStore(db_path=db_path)
        try:
            assert recovered.initialize()["status"] == "ready"
            deadline = time.monotonic() + 10
            record = recovered.get(task_id, cursor=0, wait_seconds=1)
            while record["status"] not in {"completed", "failed", "cancelled"}:
                assert time.monotonic() < deadline
                record = recovered.get(task_id, cursor=0, wait_seconds=1)
            assert record["status"] == "completed", record
            terminal = recovered.get(task_id)
            assert terminal["result"]["ok"] is True
            result = terminal["result"]["result"]
            assert result["stdout"] == "RECOVERED_TASK_OK\n"
            assert result["execution_request_id"] == request_id
            assert result["production"]["status"] == "recovered_after_http_restart"
            assert result["runner"]["runner_instance_id"] == started["runner"]["runner_instance_id"]
            events = record["events"]
            assert any(event["type"] == "task_recovery_queued" for event in events)
            assert any(event["type"] == "task_recovery_started" for event in events)
            assert any(event["type"] == "execution_recovered_after_restart" for event in events)
        finally:
            recovered.close()
    finally:
        stopped = runner_runtime.stop_execution_runner()
        if stopped.get("status") == "stop_pending":
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                try:
                    terminal = runner_runtime.execution_runner_result(request_id)
                except Exception:
                    terminal = {"status": "error"}
                if terminal.get("status") != "running":
                    break
                time.sleep(0.05)
            runner_runtime.stop_execution_runner()


def _seed_recovery_record(db_path, *, cancel_requested=False, status="running"):
    _prepare_db(db_path)
    task_id, request_id = "seed-recovery", "a" * 32
    request = {"tool": "run_process", "arguments": {
        "program": "python", "args": ["-c", "print('must not replay')"], "root": "workspace",
    }}
    now = "2026-01-01T00:00:00+00:00"
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO tasks(task_id,status,created_at,started_at,request,cancel_requested,conversation_number) "
            "VALUES (?, ?, ?, ?, ?, ?, -1)",
            (task_id, status, now, now, json.dumps(request), int(cancel_requested)),
        )
        if status == "running":
            db.execute(
                "INSERT INTO events(task_id,kind,created_at,data) VALUES (?, ?, ?, ?)",
                (task_id, "execution_started", now, json.dumps({
                    "backend_preference": "production_runner", "execution_request_id": request_id,
                })),
            )
    return task_id, request_id


def _terminal_record(store, task_id):
    assert store.initialize()["status"] == "ready"
    deadline = time.monotonic() + 5
    record = store.get(task_id, cursor=0, wait_seconds=1)
    while record["status"] not in {"completed", "failed", "cancelled"}:
        assert time.monotonic() < deadline, record
        record = store.get(task_id, cursor=0, wait_seconds=1)
    return store.get(task_id), record["events"]


@pytest.mark.parametrize(
    "runner_response,expected_status,expected_error",
    [
        ({"status": "completed", "returncode": 7}, "failed", "ProcessExitError"),
        ({"status": "completed", "timeout": True}, "failed", "ProcessTimeout"),
        ({"status": "cancelled"}, "cancelled", "TaskCancelled"),
    ],
)
def test_recovered_terminal_outcomes_keep_normal_task_semantics(
    tmp_path, monkeypatch, runner_response, expected_status, expected_error
):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    db_path = tmp_path / "tasks.sqlite3"
    task_id, request_id = _seed_recovery_record(db_path)
    response = {**runner_response, "runner": {"runner_instance_id": "test-runner"}}
    monkeypatch.setattr(runner_runtime, "execution_runner_result", lambda rid: response)
    store = TaskStore(db_path=db_path)
    try:
        record, events = _terminal_record(store, task_id)
        assert record["status"] == expected_status, record
        assert record["result"]["ok"] is False
        assert record["result"]["error"]["type"] == expected_error
        assert record["error"]["type"] == (
            "TaskCancelled" if expected_status == "cancelled" else "TaskExecutionError"
        )
        assert any(event["type"] == "execution_recovered_after_restart" for event in events)
    finally:
        store.close()


def test_recovery_preserves_runner_output_truncation_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    db_path = tmp_path / "tasks.sqlite3"
    task_id, request_id = _seed_recovery_record(db_path)
    monkeypatch.setattr(runner_runtime, "execution_runner_result", lambda rid: {
        "status": "completed", "returncode": 0, "runner": {"runner_instance_id": "test-runner"},
        "stdout": {"content": "X" * 20000, "original_length": 25001, "truncated": True},
        "stderr": {"content": "Y" * 100, "original_length": 1000, "truncated": True},
    })
    store = TaskStore(db_path=db_path)
    try:
        record, _ = _terminal_record(store, task_id)
        assert record["status"] == "completed", record
        result = record["result"]["result"]
        assert len(result["stdout"]) == 20000
        assert result["stdout_truncated"] is True
        assert result["stdout_original_length"] == 25001
        assert len(result["stderr"]) == 100
        assert result["stderr_truncated"] is True
        assert result["stderr_original_length"] == 1000
    finally:
        store.close()


@pytest.mark.parametrize("terminal_status", ["cancelled", "completed"])
def test_recovery_reforwards_persisted_cancel_intent(tmp_path, monkeypatch, terminal_status):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    db_path = tmp_path / "tasks.sqlite3"
    task_id, request_id = _seed_recovery_record(db_path, cancel_requested=True)
    calls = []
    def forward(rid):
        calls.append(("cancel", rid))
        return {"status": "cancellation_requested" if terminal_status == "cancelled" else "already_terminal"}
    def result(rid):
        calls.append(("result", rid))
        return {"status": terminal_status, "returncode": 0, "runner": {"runner_instance_id": "test-runner"},
                "stdout": {"content": "retained output", "original_length": 15, "truncated": False},
                "stderr": {"content": "", "original_length": 0, "truncated": False}}
    monkeypatch.setattr(runner_runtime, "cancel_execution_runner_request", forward)
    monkeypatch.setattr(runner_runtime, "execution_runner_result", result)
    store = TaskStore(db_path=db_path)
    try:
        record, events = _terminal_record(store, task_id)
        assert calls == [("cancel", request_id), ("result", request_id)]
        assert record["status"] == terminal_status
        assert record["cancel_requested"] is True
        if terminal_status == "cancelled":
            assert record["error"]["type"] == "TaskCancelled"
        else:
            assert record["error"] is None
        assert record["result"]["ok"] is (terminal_status == "completed")
        assert record["result"]["result"]["stdout"] == "retained output"
        assert any(event["type"] == "execution_cancellation_forwarded" for event in events)
    finally:
        store.close()


def test_recovery_does_not_claim_unconfirmed_cancellation(tmp_path, monkeypatch):
    db_path = tmp_path / "tasks.sqlite3"
    task_id, request_id = _seed_recovery_record(db_path, cancel_requested=True)
    monkeypatch.setattr(runner_runtime, "cancel_execution_runner_request", lambda rid: {
        "status": "error", "error_type": "KeyError",
    })
    monkeypatch.setattr(runner_runtime, "execution_runner_result", lambda rid: pytest.fail("no acknowledgement"))
    store = TaskStore(db_path=db_path)
    try:
        record, events = _terminal_record(store, task_id)
        assert record["status"] == "failed"
        assert record["cancel_requested"] is True
        assert "did not acknowledge" in record["error"]["message"]
        assert any(event["type"] == "execution_cancellation_forward_failed" for event in events)
    finally:
        store.close()


def test_queued_cancel_intent_is_never_replayed(tmp_path):
    db_path = tmp_path / "tasks.sqlite3"
    task_id, _ = _seed_recovery_record(db_path, cancel_requested=True, status="queued")
    store = TaskStore(db_path=db_path)
    try:
        record, _ = _terminal_record(store, task_id)
        assert record["status"] == "cancelled"
        assert record["error"]["type"] == "TaskCancelled"
    finally:
        store.close()


def test_nonproduction_running_task_keeps_no_replay_restart_policy(tmp_path):
    db_path = tmp_path / "tasks.sqlite3"
    _prepare_db(db_path)
    task_id = "legacy-running-task"
    request = {
        "tool": "run_process",
        "arguments": {"program": "python", "args": ["-c", "print('x')"]},
    }
    now = "2026-01-01T00:00:00+00:00"
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO tasks(task_id,status,created_at,started_at,request,conversation_number) "
            "VALUES (?, 'running', ?, ?, ?, -1)",
            (task_id, now, now, json.dumps(request)),
        )
        db.execute(
            "INSERT INTO events(task_id,kind,created_at,data) VALUES (?, ?, ?, ?)",
            (
                task_id,
                "execution_started",
                now,
                json.dumps(
                    {
                        "backend_preference": "default",
                        "execution_request_id": "5" * 32,
                    }
                ),
            ),
        )
    store = TaskStore(db_path=db_path)
    try:
        assert store.initialize()["status"] == "ready"
        record = store.get(task_id)
        assert record["status"] == "failed"
        assert record["error"]["type"] == "TaskInterruptedByRestart"
    finally:
        store.close()

"""Lifecycle supervisor for PLA's production out-of-process Execution Runner.

The independent Runner owns default generic one-shot execution after Phase S.
Legacy candidate/shadow/canary entry points remain available for compatibility,
diagnostics, and parity testing; they do not redefine the production default.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from threading import RLock
import time
from typing import Any
from uuid import uuid4

from execution.runner_transport import (
    RunnerSpikeClient,
    SPIKE_PROTOCOL_VERSION,
    make_pipe_address,
    read_auth_file,
    start_detached_runner,
    wait_for_runner_state,
    write_auth_file,
)
from execution.runner_process_identity import identity_matches, query_process_identity
from runtime.paths import state_root
from runtime.runtime_context import TaskCancelled


PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATE_DIR = state_root() / "execution_runner"
STATE_PATH = STATE_DIR / "runtime.json"
AUTH_PATH = STATE_DIR / "runner.auth"
_LOCK = RLock()


class RunnerUnavailableBeforeSubmit(RuntimeError):
    """The production Runner was unavailable before any execution was submitted."""

    def __init__(self, message: str, runner: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.runner = dict(runner or {})


class RunnerExecutionIndeterminate(RuntimeError):
    """A request may have been accepted; callers must not blindly execute it again."""

    def __init__(
        self,
        execution_request_id: str,
        message: str,
        runner: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(f"{message}; execution_request_id={execution_request_id}")
        self.execution_request_id = execution_request_id
        self.runner = dict(runner or {})

class RunnerExecutionCancelled(TaskCancelled):
    """Verified cancellation with the retained output of the original execution."""

    def __init__(self, execution_request_id: str, response: dict[str, Any]):
        super().__init__(f"Production execution cancelled; execution_request_id={execution_request_id}")
        self.execution_request_id = execution_request_id
        self.response = dict(response)


def cancelled_runner_result(execution_request_id: str, response: dict[str, Any]) -> dict[str, Any]:
    from execution.execution_backend import runner_output_text
    from execution.process_controller import output_capture_info

    stdout = runner_output_text(response.get("stdout"))
    stderr = runner_output_text(response.get("stderr"))
    result = {
        "status": "cancelled", "execution_state": "cancelled",
        "execution_request_id": execution_request_id, "retry_safe": False,
        "runner": response.get("runner", {}),
        "output_capture": output_capture_info(stdout, stderr),
        "error": {"type": "TaskCancelled", "message":
                  f"Production execution cancelled; execution_request_id={execution_request_id}"},
    }
    for name, value in (("stdout", stdout), ("stderr", stderr)):
        result[name] = str(value)
        result[name + "_original_length"] = value.original_length
        result[name + "_truncated"] = value.original_length > len(value)
    return result


class RunnerRequestFailed(RuntimeError):
    """Runner returned an explicit request failure, not a lost acknowledgement."""

    def __init__(self, execution_request_id: str, phase: str,
                 response: dict[str, Any]) -> None:
        self.execution_request_id = execution_request_id
        self.phase = phase
        error_type = response.get("error_type")
        self.remote_error_type = error_type if error_type in (
            "FileNotFoundError", "PermissionError", "ValueError", "TypeError",
            "OSError", "RuntimeError", "TimeoutError", "UnicodeDecodeError",
        ) else "Unknown"
        super().__init__(str(response.get("message") or self.remote_error_type)[:1000])


def runner_failure_result(exc: BaseException) -> dict[str, Any] | None:
    """Expose a known Runner failure as observation, without replay or fallback."""
    if isinstance(exc, RunnerExecutionCancelled):
        return cancelled_runner_result(exc.execution_request_id, exc.response)
    if isinstance(exc, RunnerExecutionIndeterminate):
        return {
            "status": "error", "execution_state": "indeterminate",
            "execution_request_id": exc.execution_request_id, "retry_safe": False,
            "error": {"type": "RunnerExecutionIndeterminate",
                      "message": "Execution may have started; inspect the retained Runner result before retrying."},
            "recovery": {"capability_id": "runtime.execution_runner_result",
                         "arguments": {"execution_request_id": exc.execution_request_id}},
        }
    if isinstance(exc, RunnerRequestFailed):
        return {
            "status": "error", "execution_state": "failed",
            "execution_request_id": exc.execution_request_id, "retry_safe": False,
            "runner_phase": exc.phase,
            "error": {"type": "RunnerRequestFailed", "message": str(exc),
                      "remote_error_type": exc.remote_error_type},
        }
    return None



def _read_state() -> dict[str, Any]:
    try:
        payload = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _remove(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def _client_from_state(state: dict[str, Any]) -> RunnerSpikeClient:
    address = state.get("address")
    if not isinstance(address, str) or not address:
        raise RuntimeError("execution runner state has no pipe address")
    return RunnerSpikeClient(address, read_auth_file(AUTH_PATH))


_RUNNER_FIELDS = (
    "runner_instance_id",
    "backend",
    "protocol_version",
    "process_id",
    "process_creation_time_100ns",
    "process_image_path",
    "process_isolation",
    "scope",
)


def _runner_from_state(state: dict[str, Any]) -> dict[str, Any]:
    return {key: state.get(key) for key in _RUNNER_FIELDS if state.get(key) is not None}


def _validate_response_identity(
    state: dict[str, Any], runner: dict[str, Any] | None,
) -> dict[str, Any]:
    if state.get("protocol_version") != SPIKE_PROTOCOL_VERSION:
        raise RuntimeError("runner state protocol version is incompatible")
    actual = query_process_identity(state.get("process_id"))
    if not identity_matches(state, actual):
        raise RuntimeError("runner process identity no longer matches durable state")
    if not isinstance(runner, dict):
        raise RuntimeError("runner response omitted identity metadata")
    for key in (
        "runner_instance_id",
        "protocol_version",
        "process_id",
        "process_creation_time_100ns",
    ):
        if runner.get(key) != state.get(key):
            raise RuntimeError(f"runner response identity mismatch: {key}")
    return runner


def _validate_ready_identity(state: dict[str, Any], response: dict[str, Any]) -> dict[str, Any]:
    runner = response.get("runner") if isinstance(response, dict) else None
    if response.get("status") != "ok":
        raise RuntimeError("runner ping returned an invalid response")
    return _validate_response_identity(state, runner)


def execution_runner_status() -> dict[str, Any]:
    with _LOCK:
        state = _read_state()
        if not state:
            return {
                "state": "stopped",
                "running": False,
                "reachable": False,
                "default_backend": True,
                "candidate": True,
                "production_ready": False,
            }

        runner_state = _runner_from_state(state)
        if state.get("status") != "ready":
            return {
                "state": str(state.get("status") or "stopped"),
                "running": False,
                "reachable": False,
                "default_backend": True,
                "candidate": True,
                "production_ready": False,
                "runner": runner_state,
            }

        actual = query_process_identity(state.get("process_id"))
        identity_ok = identity_matches(state, actual)
        protocol_ok = state.get("protocol_version") == SPIKE_PROTOCOL_VERSION
        if not identity_ok or not protocol_ok:
            return {
                "state": "stale_dead_or_reused",
                "running": False,
                "reachable": False,
                "default_backend": True,
                "candidate": True,
                "production_ready": False,
                "recovery_required": False,
                "health": {
                    "process_identity_match": identity_ok,
                    "protocol_compatible": protocol_ok,
                    "ping_identity_match": False,
                },
                "runner": runner_state,
            }

        try:
            response = _client_from_state(state).ping()
            runner = _validate_ready_identity(state, response)
            return {
                "state": "running",
                "running": True,
                "reachable": True,
                "default_backend": True,
                "candidate": True,
                "production_ready": True,
                "recovery_required": False,
                "health": {
                    "process_identity_match": True,
                    "protocol_compatible": True,
                    "ping_identity_match": True,
                    "workload": response.get("workload", {}),
                },
                "runner": runner,
            }
        except Exception as exc:
            return {
                "state": "stale_live",
                "running": False,
                "reachable": False,
                "default_backend": True,
                "candidate": True,
                "production_ready": False,
                "recovery_required": True,
                "health": {
                    "process_identity_match": True,
                    "protocol_compatible": True,
                    "ping_identity_match": False,
                },
                "runner": runner_state,
                "error_type": type(exc).__name__,
            }


def start_execution_runner() -> dict[str, Any]:
    with _LOCK:
        current = execution_runner_status()
        if current.get("running"):
            return {"status": "already_running", **current}
        if current.get("recovery_required"):
            raise RuntimeError(
                "existing Execution Runner process is still alive but unreachable; "
                "refusing to overwrite ownership state"
            )

        STATE_DIR.mkdir(parents=True, exist_ok=True)
        _remove(STATE_PATH)
        _remove(AUTH_PATH)
        write_auth_file(AUTH_PATH)
        try:
            os.chmod(AUTH_PATH, 0o600)
        except OSError:
            pass
        address = make_pipe_address()
        start_detached_runner(
            address=address,
            auth_file=AUTH_PATH,
            state_file=STATE_PATH,
        )
        state = wait_for_runner_state(STATE_PATH, timeout=10)
        response = _client_from_state(state).ping()
        runner = _validate_ready_identity(state, response)
        return {
            "status": "started",
            "state": "running",
            "running": True,
            "reachable": True,
            "default_backend": True,
            "candidate": True,
            "production_ready": True,
            "recovery_required": False,
            "health": {
                "process_identity_match": True,
                "protocol_compatible": True,
                "ping_identity_match": True,
            },
            "runner": runner,
        }


def stop_execution_runner() -> dict[str, Any]:
    with _LOCK:
        state = _read_state()
        current_status = execution_runner_status()
        if current_status.get("state") == "stale_dead_or_reused":
            _remove(AUTH_PATH)
            _remove(STATE_PATH)
            return {
                "status": "stale_state_cleaned",
                "state": "stopped",
                "running": False,
                "reachable": False,
                "default_backend": True,
                "candidate": True,
                "production_ready": False,
            }
        if current_status.get("state") == "stale_live":
            return {
                "status": "stop_failed",
                "state": "stale_live",
                "running": False,
                "reachable": False,
                "default_backend": True,
                "candidate": True,
                "production_ready": False,
                "recovery_required": True,
                "runner": current_status.get("runner", {}),
            }
        if state.get("status") != "ready":
            _remove(AUTH_PATH)
            return {
                "status": "already_stopped",
                "state": str(state.get("status") or "stopped"),
                "running": False,
                "default_backend": True,
                "candidate": True,
                "production_ready": False,
            }
        try:
            response = _client_from_state(state).shutdown()
        except Exception as exc:
            return {
                "status": "stop_failed",
                "state": "stale",
                "running": False,
                "default_backend": True,
                "candidate": True,
                "error_type": type(exc).__name__,
                "message": str(exc)[:1000],
            }

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            current = _read_state()
            if current.get("status") == "stopped":
                _remove(AUTH_PATH)
                return {
                    "status": "stopped",
                    "state": "stopped",
                    "running": False,
                    "reachable": False,
                    "default_backend": True,
                    "candidate": True,
                    "production_ready": False,
                    "runner": response.get("runner", {}),
                }
            time.sleep(0.05)
        return {
            "status": "stop_pending",
            "state": "stopping",
            "running": False,
            "default_backend": True,
            "candidate": True,
        }


def execution_runner_probe() -> dict[str, Any]:
    """Run the production Runner's fixed harmless probe operation."""

    state = _read_state()
    if state.get("status") != "ready":
        raise RuntimeError("execution runner is not running")
    response = _client_from_state(state).probe()
    _validate_response_identity(state, response.get("runner"))
    return response


def _runner_state_matches(expected: dict[str, Any], current: dict[str, Any]) -> bool:
    if current.get("status") != "ready":
        return False
    for key in (
        "runner_instance_id",
        "protocol_version",
        "process_id",
        "process_creation_time_100ns",
        "process_image_path",
    ):
        if current.get(key) != expected.get(key):
            return False
    actual = query_process_identity(current.get("process_id"))
    return identity_matches(current, actual)


def _production_ready_state() -> tuple[dict[str, Any], dict[str, Any]]:
    status = execution_runner_status()
    runner = status.get("runner") if isinstance(status.get("runner"), dict) else {}
    if not status.get("production_ready"):
        raise RunnerUnavailableBeforeSubmit(
            "production execution runner is unavailable before submission",
            runner,
        )
    state = _read_state()
    _validate_response_identity(state, runner)
    return state, dict(runner)


def run_production_oneshot(
    *,
    command: list[str],
    selected_root: str,
    cwd_relative: str,
    timeout: int,
    env_overrides: dict[str, str] | None = None,
    stdin: str | None = None,
    execution_request_id: str | None = None,
) -> dict[str, Any]:
    """Run one production one-shot with request-id recovery and no blind replay.

    Before the first submit, unavailability is reported as safely recoverable by the
    caller. Once a submit may have crossed the pipe, retries reuse the exact same
    request id and are allowed only against the exact same Runner identity. If that
    identity disappears or cannot be queried, the result is indeterminate rather
    than executing the command again elsewhere.
    """

    from runtime.ownership import require_execution_owner
    require_execution_owner()
    request_id = execution_request_id or uuid4().hex
    state, runner = _production_ready_state()
    submit_response: dict[str, Any] | None = None
    send_attempted = False
    last_submit_error: Exception | None = None

    for attempt in range(2):
        current = _read_state()
        if not _runner_state_matches(state, current):
            if not send_attempted:
                raise RunnerUnavailableBeforeSubmit(
                    "production execution runner changed before submission",
                    runner,
                )
            raise RunnerExecutionIndeterminate(
                request_id,
                "production Runner identity changed after submission may have started",
                runner,
            )
        try:
            client = _client_from_state(current)
            send_attempted = True
            response = client.submit_resolved(
                execution_request_id=request_id,
                command=command,
                selected_root=selected_root,
                cwd_relative=cwd_relative,
                timeout=timeout,
                env_overrides=env_overrides,
                stdin=stdin,
            )
            _validate_response_identity(state, response.get("runner"))
            submit_response = response
            break
        except Exception as exc:
            last_submit_error = exc
            if attempt == 0:
                time.sleep(0.05)
                continue

    if submit_response is None:
        raise RunnerExecutionIndeterminate(
            request_id,
            "production Runner submit acknowledgement could not be recovered: "
            + type(last_submit_error).__name__,
            runner,
        )

    status = submit_response.get("status")
    if status == "error":
        raise RunnerRequestFailed(request_id, "submit", submit_response)
    if status == "completed":
        return submit_response
    if status == "cancelled":
        raise RunnerExecutionCancelled(request_id, submit_response)
    if status not in {"accepted", "running"}:
        raise RunnerExecutionIndeterminate(request_id, "production Runner returned an invalid submit response", runner)

    deadline = time.monotonic() + timeout + 10
    last_poll_error: Exception | None = None
    while time.monotonic() < deadline:
        current = _read_state()
        if not _runner_state_matches(state, current):
            raise RunnerExecutionIndeterminate(
                request_id,
                "production Runner identity changed while execution result was pending",
                runner,
            )
        try:
            response = _client_from_state(current).execution_result(request_id)
            _validate_response_identity(state, response.get("runner"))
        except Exception as exc:
            last_poll_error = exc
            time.sleep(0.05)
            continue

        result_status = response.get("status")
        if result_status == "running":
            time.sleep(0.05)
            continue
        if result_status == "completed":
            return response
        if result_status == "cancelled":
            raise RunnerExecutionCancelled(request_id, response)
        if result_status == "error":
            if response.get("error_type") in {"KeyError", "PermissionError"}:
                raise RunnerExecutionIndeterminate(
                    request_id,
                    "production Runner lost the accepted execution request",
                    runner,
                )
            raise RunnerRequestFailed(request_id, "result", response)
        raise RunnerExecutionIndeterminate(request_id, "production Runner returned an invalid result response", runner)

    raise RunnerExecutionIndeterminate(
        request_id,
        "production Runner result polling exceeded bounded deadline"
        + (f" after {type(last_poll_error).__name__}" if last_poll_error else ""),
        runner,
    )


def run_candidate_oneshot(
    *,
    command: list[str],
    selected_root: str,
    cwd_relative: str,
    timeout: int,
    env_overrides: dict[str, str] | None = None,
    stdin: str | None = None,
    execution_request_id: str | None = None,
) -> dict[str, Any]:
    """Run one resolved text-mode request through the opt-in candidate Runner."""

    state = _read_state()
    if state.get("status") != "ready":
        raise RuntimeError("candidate execution runner is not running")
    client = _client_from_state(state)
    response = client.run_resolved(
        command=command,
        selected_root=selected_root,
        cwd_relative=cwd_relative,
        timeout=timeout,
        env_overrides=env_overrides,
        stdin=stdin,
        execution_request_id=execution_request_id,
    )
    _validate_response_identity(state, response.get("runner"))
    if response.get("status") == "error":
        raise RuntimeError(
            "candidate execution runner rejected request: "
            + str(response.get("message") or response.get("error_type") or "unknown error")
        )
    if response.get("status") != "completed":
        raise RuntimeError("candidate execution runner returned an invalid response")
    return response


def execution_runner_result(execution_request_id: str) -> dict[str, Any]:
    """Read one retained production Runner result without re-executing the command."""

    state = _read_state()
    if state.get("status") != "ready":
        raise RuntimeError("execution runner is not running")
    response = _client_from_state(state).execution_result(execution_request_id)
    _validate_response_identity(state, response.get("runner"))
    return response


def sandbox_submit(spec):
    """Submit only to the verified separate Runner. Never retry via host backend."""
    from execution.sandbox_execution import validate_spec, require_sandbox_enabled
    if os.environ.get("PLA_DESKTOP_RUNTIME") != "1":
        raise ValueError("Sandbox execution requires PLA Desktop")
    require_sandbox_enabled()
    request_id = spec.get("request_id")
    spec = validate_spec({k:v for k,v in spec.items() if k != "request_id"})
    return _sandbox_submit_validated(spec, "submit_sandbox", request_id)


def sandbox_project_submit(spec):
    from execution.sandbox_execution import require_sandbox_enabled
    from execution.sandbox_project import validate_project_spec
    if os.environ.get("PLA_DESKTOP_RUNTIME") != "1":
        raise ValueError("Project sandbox requires PLA Desktop")
    require_sandbox_enabled()
    request_id = spec.get("request_id")
    spec = validate_project_spec({k:v for k,v in spec.items() if k != "request_id"})
    response = _sandbox_submit_validated(spec, "submit_sandbox_project", request_id)
    payload = {
        "action":spec["action"], "project_id":spec.get("project_id", response["execution_request_id"]),
        "status":response["status"]}
    if spec["action"] == "run":
        import hashlib
        payload["command_sha256"] = hashlib.sha256(spec["cmd"].encode("utf-8")).hexdigest()
    elif spec["action"] == "publish":
        payload.update(generation=spec["generation"], paths=spec["paths"])
    event_id = _project_event("sandbox.project_submitted", response["execution_request_id"], payload)
    return {**response, "event_id":event_id}


def _project_event(name, subject, payload):
    # EventStore is owned by the Control Plane; the separate Runner never
    # opens its database or competes for the exclusive ownership lock.
    from runtime.runtime_context import current_trace
    from runtime.event_runtime import EVENT_STORE
    trace = {k:v for k,v in current_trace().items() if k in {
        "correlation_id", "causation_id", "capability_id", "task_id", "transaction_id"} and isinstance(v,str)}
    try:
        return EVENT_STORE.emit(name, source="execution_runner", subject=subject,
                                provider_id="runtime", payload=payload, **trace).get("event_id")
    except Exception:
        # The generation manifest remains the durable execution evidence.
        return None


def _sandbox_submit_validated(spec, operation, request_id=None):
    from runtime.runtime_context import current_trace
    from runtime.ownership import require_execution_owner
    owner = require_execution_owner()
    import re
    if request_id is not None and (not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{32}", request_id)):
        raise ValueError("request_id must be 32 lowercase hexadecimal characters")
    state, runner = _production_ready_state()
    request_id = request_id or uuid4().hex
    if not _runner_state_matches(state, _read_state()):
        raise RunnerUnavailableBeforeSubmit("Runner changed before sandbox submission", runner)
    try:
        response = _client_from_state(state).request({"op": operation, "protocol_version": SPIKE_PROTOCOL_VERSION,
            "execution_request_id": request_id, "sandbox_spec": spec, "trace": current_trace(),
            "conversation_number": owner})
        _validate_response_identity(state, response.get("runner"))
    except Exception:
        return {"status": "indeterminate", "execution_request_id": request_id, "retry_safe": False,
                "message": "Sandbox submit may have arrived; query status or retry the exact same owner-bound request ID and arguments; never create a new ID for uncertain work", "host_fallback": False}
    return {**response, "execution_request_id": request_id, "retry_safe": False, "host_fallback": False, "sandbox_mode": "windows_appcontainer_requested"}


def _bounded_observe(state, request, *, wait_seconds=0, has_output=None):
    if isinstance(wait_seconds, bool) or not isinstance(wait_seconds, (int, float)) or not 0 <= wait_seconds <= 10:
        raise ValueError("wait_seconds must be between 0 and 10")
    deadline = time.monotonic() + wait_seconds
    while True:
        current = _read_state()
        if not _runner_state_matches(state, current):
            raise RuntimeError("Runner changed during observation; query original receipt")
        response = _client_from_state(current).request(request)
        _validate_response_identity(state, response.get("runner"))
        if (response.get("status") != "running" or (has_output and has_output(response))
                or time.monotonic() >= deadline):
            return response
        time.sleep(min(0.15, max(0, deadline - time.monotonic())))


def sandbox_project_call(operation, arguments):
    from runtime.ownership import require_execution_owner
    if operation not in {"sandbox_project_poll", "sandbox_project_status", "sandbox_project_close", "sandbox_project_input", "sandbox_project_recover"}:
        raise ValueError("Unknown project observation operation")
    state, _ = _production_ready_state()
    wait_seconds = arguments.get("wait_seconds", 0)
    request = {**{k:v for k,v in arguments.items() if k != "wait_seconds"}, "op": operation,
        "protocol_version": SPIKE_PROTOCOL_VERSION, "conversation_number": require_execution_owner()}
    def has_output(response):
        streams = response.get("incremental_output", {})
        return any(streams.get(channel, {}).get("cursor", 0) > arguments.get(channel + "_cursor", 0)
                   or streams.get(channel, {}).get("truncated_before") for channel in ("stdout", "stderr"))
    if operation == "sandbox_project_poll":
        response = _bounded_observe(state, request, wait_seconds=wait_seconds, has_output=has_output)
    else:
        response = _client_from_state(state).request(request)
        _validate_response_identity(state, response.get("runner"))
    if operation == "sandbox_project_poll" and response.get("status") != "running":
        import hashlib
        receipt = response.get("receipt", {})
        evidence = {
            "project_id":response.get("project_id"), "generation":response.get("generation"),
            "status":response.get("status"), "host_workspace_modified":response.get("host_workspace_modified",False),
            "receipt_sha256":hashlib.sha256(json.dumps(receipt,sort_keys=True).encode()).hexdigest()}
        if receipt:
            evidence.update(publication_status=receipt.get("status"), generation=receipt.get("generation"),
                            changes=receipt.get("changes", []))
        response["event_id"] = _project_event("sandbox.project_observed", arguments["execution_request_id"], evidence)
    return {**response, "retry_safe": False, "host_fallback": False}


def sandbox_observe(execution_request_id, *, cancel=False, wait_seconds=0):
    from runtime.ownership import require_execution_owner
    state, _runner = _production_ready_state()
    request = {"op": "sandbox_cancel" if cancel else "sandbox_result",
        "protocol_version": SPIKE_PROTOCOL_VERSION, "execution_request_id": execution_request_id,
        "conversation_number": require_execution_owner()}
    if cancel:
        response = _client_from_state(state).request(request)
        _validate_response_identity(state, response.get("runner"))
    else:
        response = _bounded_observe(state, request, wait_seconds=wait_seconds)
    return {**response, "retry_safe": False, "host_fallback": False}


def cancel_execution_runner_request(execution_request_id: str) -> dict[str, Any]:
    """Cancel one Runner-owned execution by exact request id; never accepts a PID."""

    state = _read_state()
    if state.get("status") != "ready":
        raise RuntimeError("execution runner is not running")
    response = _client_from_state(state).cancel_execution(execution_request_id)
    _validate_response_identity(state, response.get("runner"))
    return response


def candidate_execution_result(execution_request_id: str) -> dict[str, Any]:
    """Backward-compatible alias for execution_runner_result."""

    return execution_runner_result(execution_request_id)

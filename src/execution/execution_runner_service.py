"""Standalone process for the out-of-process Execution Runner transport spike."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Lock
from uuid import uuid4

from multiprocessing.connection import Listener

SOURCE_ROOT = Path(__file__).resolve().parents[1]

from execution.runner_transport import (
    MAX_MESSAGE_BYTES,
    SPIKE_PROTOCOL_VERSION,
    _decode,
    _encode,
    read_auth_file,
)
from execution.command_semantics import classify_command
from execution.execution_program_policy import require_allowed_program, validate_env_overrides
from execution.semantic_execution_policy import SPECIALIZED_GIT_ACTIONS, evaluate_semantic_execution
from host.workspace_manager import build_root_policy, load_workspace_roots
from execution.runner_process_identity import current_process_identity
from runtime.runtime_context import terminate_owned_process_tree
from execution.process_controller import controlled_run
from execution.runner_receipts import RunnerReceipts


PROJECT_ROOT = Path(os.environ.get("AGENT_PLA_ROOT", str(SOURCE_ROOT.parent))).resolve()
WORKSPACE_ROOT = Path(
    os.environ.get("AGENT_WORKSPACE", str(PROJECT_ROOT / "workspace"))
).resolve()
MAX_OUTPUT_CHARACTERS = 20_000
MAX_ARGS = 128
MAX_ARG_CHARACTERS = 32_768
MAX_STDIN_CHARACTERS = 100_000


def _runner_mutex_name(state_file: Path) -> str:
    """Bind ownership to the durable state location, not just the source tree.

    Production uses its fixed state file; isolated tests use distinct state files.
    The same state file always resolves to the same OS mutex.
    """
    normalized = str(state_file.resolve()).casefold()
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]
    return f"Local\\PLAExecutionRunner-{digest}"


def _acquire_runner_mutex(state_file: Path):
    if os.name != "nt":
        return None
    import ctypes

    ERROR_ALREADY_EXISTS = 183
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.CreateMutexW(None, False, _runner_mutex_name(state_file))
    if not handle:
        raise OSError(ctypes.get_last_error(), "CreateMutexW failed")
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        raise RuntimeError("another PLA Execution Runner instance already owns the runtime mutex")
    return handle


def _release_runner_mutex(handle) -> None:
    if handle is None or os.name != "nt":
        return
    import ctypes

    ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(handle)


def _truncate(value: str) -> dict[str, object]:
    original_length = getattr(value, "original_length", len(value))
    record = {
        "content": str(value[-MAX_OUTPUT_CHARACTERS:]),
        "truncated": original_length > min(len(value), MAX_OUTPUT_CHARACTERS),
        "original_length": original_length,
    }
    if getattr(value, "capture_issue", None):
        record["capture_issue"] = value.capture_issue
    return record


def _workspace_config_path() -> Path:
    configured = os.environ.get("AGENT_WORKSPACES_CONFIG")
    if configured:
        return Path(configured).expanduser().resolve()
    return (PROJECT_ROOT / "config" / "workspaces.local.yaml").resolve()


def _resolve_cwd(selected_root: str, cwd_relative: str) -> Path:
    if not isinstance(selected_root, str) or not selected_root:
        raise ValueError("selected_root must be a non-empty string")
    if not isinstance(cwd_relative, str) or not cwd_relative:
        raise ValueError("cwd_relative must be a non-empty string")
    configured_roots = {}
    if selected_root.casefold() not in {"workspace", "pla"}:
        configured_roots = load_workspace_roots(_workspace_config_path(), PROJECT_ROOT)
    policy = build_root_policy(WORKSPACE_ROOT, PROJECT_ROOT, configured_roots)
    resolved = policy.resolve(selected_root, cwd_relative, "execute")
    if not resolved.target.exists() or not resolved.target.is_dir():
        raise ValueError("resolved cwd must be an existing directory")
    return resolved.target


def _runner_info(runner_instance_id: str) -> dict[str, object]:
    identity = current_process_identity()
    return {
        "runner_instance_id": runner_instance_id,
        "backend": "named_pipe_candidate",
        "protocol_version": SPIKE_PROTOCOL_VERSION,
        "process_id": identity["process_id"],
        "process_creation_time_100ns": identity["creation_time_100ns"],
        "process_image_path": identity["image_path"],
        "process_isolation": "separate_process",
        "scope": "opt_in_text_oneshot",
    }


def _validate_request(request: dict[str, object]) -> None:
    if request.get("protocol_version") != SPIKE_PROTOCOL_VERSION:
        raise ValueError("runner protocol version mismatch")


def _probe(runner: dict[str, object]) -> dict[str, object]:
    """Run one fixed harmless child-process probe; caller supplies no command."""

    script = (
        "import os; "
        "print('PLA_EXECUTION_RUNNER_PROBE_OK', flush=True); "
        "print(os.getpid(), flush=True)"
    )
    completed = subprocess.run(
        [os.environ.get("PLA_EXECUTION_PYTHON", sys.executable), "-c", script],
        cwd=Path(__file__).resolve().parents[2],
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
        check=False,
    )
    child_pid = None
    lines = completed.stdout.splitlines()
    if len(lines) >= 2:
        try:
            child_pid = int(lines[-1])
        except ValueError:
            child_pid = None
    return {
        "status": "completed",
        "returncode": completed.returncode,
        "stdout": _truncate(completed.stdout),
        "stderr": _truncate(completed.stderr),
        "child_pid": child_pid,
        "runner": runner,
    }


def _run_resolved(
    request: dict[str, object],
    runner: dict[str, object],
    record: dict[str, object] | None = None,
) -> dict[str, object]:
    command = request.get("command")
    if (
        not isinstance(command, list)
        or not command
        or len(command) > MAX_ARGS
        or not command[0]
        or any(
            not isinstance(item, str)
            or "\x00" in item
            or len(item) > MAX_ARG_CHARACTERS
            for item in command
        )
    ):
        raise ValueError("command must contain 1-128 bounded string arguments")
    require_allowed_program(command[0])

    selected_root = request.get("selected_root")
    cwd_relative = request.get("cwd_relative")
    cwd = _resolve_cwd(selected_root, cwd_relative)

    timeout = request.get("timeout")
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 300:
        raise ValueError("timeout must be an integer from 1 to 300")
    stdin = request.get("stdin")
    if stdin is not None and (
        not isinstance(stdin, str) or len(stdin) > MAX_STDIN_CHARACTERS
    ):
        raise ValueError("stdin must be null or a bounded string")
    env_overrides = validate_env_overrides(request.get("env_overrides"))

    semantic = classify_command(command[0], command[1:])
    if evaluate_semantic_execution(semantic) is not None:
        raise ValueError("execution runner rejects commands requiring semantic confirmation")
    if semantic.domain == "git" and semantic.action in SPECIALIZED_GIT_ACTIONS:
        raise ValueError("execution runner rejects Git actions with specialized capabilities")
    if selected_root == "pla" and semantic.domain == "git":
        raise ValueError("execution runner rejects Git commands against the PLA source root")

    lock = record.get("lock") if isinstance(record, dict) else None
    if lock is not None:
        with lock:
            if record.get("cancel_requested"):
                return {
                    "status": "cancelled",
                    "stdout": _truncate(""),
                    "stderr": _truncate(""),
                    "semantic": semantic.to_dict(),
                    "runner": runner,
                }

    child_env = os.environ.copy()
    child_env.update(env_overrides)
    def register_process(process):
        if lock is not None:
            with lock:
                record["process"] = process
                if record.get("cancel_requested") and process.poll() is None:
                    terminate_owned_process_tree(process)

    try:
        timed_out = False
        try:
            completed = controlled_run(
                command, cwd=cwd, env=child_env, timeout=timeout, input=stdin,
                text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                on_spawn=register_process,
            )
            stdout, stderr = completed.stdout, completed.stderr
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            stdout, stderr = exc.stdout, exc.stderr
        result = {
            "status": "completed",
            "stdout": _truncate(stdout),
            "stderr": _truncate(stderr),
            "semantic": semantic.to_dict(),
            "runner": runner,
        }
        if isinstance(record, dict) and record.get("cancel_requested"):
            result["status"] = "cancelled"
        elif timed_out:
            result["timeout"] = True
        else:
            result["returncode"] = completed.returncode
        return result
    finally:
        if lock is not None:
            with lock:
                record["process"] = None


MAX_EXECUTION_LEDGER = 256
MAX_ACTIVE_EXECUTIONS = 16


def _execution_request_id(value: object) -> str:
    if not isinstance(value, str) or len(value) != 32:
        raise ValueError("execution_request_id must be a 32-character hexadecimal string")
    try:
        int(value, 16)
    except ValueError as exc:
        raise ValueError("execution_request_id must be hexadecimal") from exc
    return value.lower()


def _conversation_owner(request):
    from runtime.ownership import valid_owner
    owner = request.get("conversation_number")
    if not valid_owner(owner):
        raise PermissionError("Authenticated execution owner required")
    return owner


def _check_execution_owner(request, record):
    from runtime.ownership import owner_matches
    if not owner_matches(record.get("conversation_number"), request.get("conversation_number")):
        raise PermissionError("Execution unavailable")


def _execution_fingerprint(request: dict[str, object]) -> str:
    if request.get("op") in {"submit_sandbox", "submit_sandbox_project"}:
        payload = {"op": request.get("op"), "sandbox_spec": request.get("sandbox_spec")}
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()
    payload = {
        key: request.get(key)
        for key in (
            "command",
            "selected_root",
            "cwd_relative",
            "timeout",
            "env_overrides",
            "stdin",
        )
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _collect_execution(
    request_id: str,
    record: dict[str, object],
    runner: dict[str, object],
) -> dict[str, object]:
    cached = record.get("result")
    if isinstance(cached, dict):
        return cached
    future = record["future"]
    if not future.done():
        return {
            "status": "running",
            "execution_request_id": request_id,
            "runner": runner,
        }
    try:
        result = future.result()
        response = dict(result)
        response["execution_request_id"] = request_id
    except Exception as exc:
        response = {
            "status": "error",
            "execution_request_id": request_id,
            "error_type": type(exc).__name__,
            "message": str(exc)[:2000],
            "runner": runner,
        }
    journal = record.get("journal")
    if journal is not None:
        try:
            journal.finish(request_id, response)
            response["durable_receipt"] = True
        except Exception as exc:
            response["durable_receipt"] = False
            response["receipt_error"] = type(exc).__name__
        response["retry_safe"] = False
    record["result"] = response
    return response


def _prune_execution_ledger(ledger: dict[str, dict[str, object]]) -> None:
    if len(ledger) <= MAX_EXECUTION_LEDGER:
        return
    for request_id in list(ledger):
        record = ledger[request_id]
        if isinstance(record.get("result"), dict):
            del ledger[request_id]
            if len(ledger) <= MAX_EXECUTION_LEDGER:
                return


def _submit_execution(
    request: dict[str, object],
    runner: dict[str, object],
    executor: ThreadPoolExecutor,
    ledger: dict[str, dict[str, object]],
    journal=None,
) -> dict[str, object]:
    request_id = _execution_request_id(request.get("execution_request_id"))
    owner = _conversation_owner(request)
    project = request.get("op") == "submit_sandbox_project"
    sandbox = request.get("op") in {"submit_sandbox", "submit_sandbox_project"}
    if sandbox:
        from execution.sandbox_execution import validate_spec, require_sandbox_enabled
        if os.environ.get("PLA_DESKTOP_RUNTIME") != "1":
            raise ValueError("Sandbox execution requires PLA Desktop")
        require_sandbox_enabled()
        if project:
            from execution.sandbox_project import validate_project_spec
            spec = validate_project_spec(request.get("sandbox_spec"))
        else:
            spec = validate_spec(request.get("sandbox_spec"))
        request = {**request, "sandbox_spec": spec}
    fingerprint = _execution_fingerprint(request)
    existing = ledger.get(request_id)
    if existing is not None:
        _check_execution_owner(request, existing)
        if existing.get("fingerprint") != fingerprint:
            raise ValueError("execution_request_id was already used for a different request")
        return _collect_execution(request_id, existing, runner)

    active = sum(
        1
        for record in ledger.values()
        if not isinstance(record.get("result"), dict) and not record["future"].done()
    )
    if active >= MAX_ACTIVE_EXECUTIONS:
        raise RuntimeError("execution runner active-execution limit reached")

    if journal is not None:
        previous = journal.reserve(request_id, owner, fingerprint, request["op"], runner)
        if previous is not None:
            return previous
    from queue import Queue
    record: dict[str, object] = {
        "fingerprint": fingerprint,
        "journal": journal,
        "future": None,
        "result": None,
        "process": None,
        "cancel_requested": False,
        "lock": Lock(),
        "sandbox": sandbox,
        "project": project,
        "conversation_number": owner,
        "output": {"stdout": bytearray(), "stderr": bytearray()} if project else None,
        "output_offsets": {"stdout": 0, "stderr": 0} if project else None,
        "input_queue": Queue(maxsize=16) if project and spec.get("interactive") else None,
        "input_closed": False,
    }
    ledger[request_id] = record
    future = executor.submit(_run_project if project else _run_sandbox if sandbox else _run_resolved, dict(request), runner, record)
    record["future"] = future
    # Persist terminal output even when the caller loses its response or the
    # Control Plane disconnects. Only the existing ledger dispatches work.
    if journal is not None:
        future.add_done_callback(lambda _: _collect_execution(request_id, record, runner))
    _prune_execution_ledger(ledger)
    return {
        "status": "accepted",
        "execution_request_id": request_id,
        "runner": runner,
    }


def _run_sandbox(request, runner, record):
    from execution.sandbox_execution import execute_sandbox, require_sandbox_enabled
    require_sandbox_enabled()
    spec = request["sandbox_spec"]
    roots = {} if spec["root"].casefold() == "workspace" else load_workspace_roots(_workspace_config_path(), PROJECT_ROOT)
    policy = build_root_policy(WORKSPACE_ROOT, PROJECT_ROOT, roots)
    result = execute_sandbox(spec, policy, cancelled=lambda: bool(record.get("cancel_requested")), admission=require_sandbox_enabled)
    return {**result, "runner": runner, "retry_safe": False}


def _project_policy(root):
    roots = {} if root.casefold() == "workspace" else load_workspace_roots(_workspace_config_path(), PROJECT_ROOT)
    return build_root_policy(WORKSPACE_ROOT, PROJECT_ROOT, roots)


def _run_project(request, runner, record):
    from execution import sandbox_project as project
    spec = request["sandbox_spec"]
    request_id = request["execution_request_id"]
    owner = record["conversation_number"]
    def cancelled():
        return bool(record.get("cancel_requested"))
    def progress(channel, raw):
        with record["lock"]:
            buffer = record["output"][channel]
            buffer.extend(raw)
            excess = max(0, len(buffer) - 262144)
            if excess:
                del buffer[:excess]
                record["output_offsets"][channel] += excess
    if spec["action"] == "open":
        result = project.open_project(spec, _project_policy, request_id, cancelled=cancelled, owner=owner)
    elif spec["action"] == "run":
        result = project.run_project(spec, _project_policy, request_id, cancelled=cancelled, progress=progress, input_queue=record["input_queue"], owner=owner)
    elif spec["action"] == "publish":
        result = project.publish_project(spec, _project_policy, request_id, cancelled=cancelled, owner=owner)
    else:
        raise ValueError("Unknown project action")
    return {**result, "runner": runner, "retry_safe": False, "host_fallback": False}


def _project_poll(request, runner, ledger):
    request_id = _execution_request_id(request.get("execution_request_id"))
    record = ledger.get(request_id)
    if record is not None:
        _check_execution_owner(request, record)
    if not record or not record.get("project"):
        from execution.sandbox_project import read_project_execution
        return {**read_project_execution(request_id, _project_policy, request, owner=_conversation_owner(request)), "runner": runner}
    _check_execution_owner(request, record)
    result = dict(_collect_execution(request_id, record, runner))
    if result.get("project_id") and result.get("snapshot_promoted"):
        from execution.sandbox_project import read_project_execution
        try:
            retained = read_project_execution(request_id, _project_policy, request, owner=_conversation_owner(request))
        except (KeyError, PermissionError):
            # The live ledger still has explicitly bounded output from this
            # execution; durable access may have expired.
            pass
        else:
            return {**result, "incremental_output": retained["incremental_output"], "retained_terminal_output": True}
    streams = {}
    with record["lock"]:
        for channel in ("stdout", "stderr"):
            cursor = request.get(channel + "_cursor", 0)
            if type(cursor) is not int or cursor < 0:
                raise ValueError("Invalid output cursor")
            oldest = record["output_offsets"][channel]
            buffer = record["output"][channel]
            end = oldest + len(buffer)
            if cursor > end:
                raise ValueError("Output cursor exceeds stream position")
            start = max(cursor, oldest)
            raw = bytes(buffer[start-oldest:start-oldest+32768])
            from execution.sandbox_project import output_page
            streams[channel] = output_page(raw, cursor, oldest, end, result["status"] != "running", request.get("output_encoding", "utf-8"))
    result["incremental_output"] = streams
    return result


def _project_input(request, runner, ledger):
    from queue import Full
    from execution.sandbox_execution import require_sandbox_enabled
    require_sandbox_enabled()
    request_id = _execution_request_id(request.get("execution_request_id"))
    record = ledger.get(request_id)
    if not record:
        raise PermissionError("Execution unavailable")
    _check_execution_owner(request, record)
    if not record.get("project") or record.get("input_queue") is None or record["future"].done():
        raise ValueError("No live interactive project input for exact execution ID")
    text = request.get("text", "")
    eof = request.get("eof", False)
    if not isinstance(text, str) or len(text.encode("utf-8")) > 4096 or type(eof) is not bool or (eof and text):
        raise ValueError("Invalid bounded interactive input")
    with record["lock"]:
        if record["input_closed"]:
            raise ValueError("Interactive input is closed")
        try:
            record["input_queue"].put_nowait(None if eof else text.encode("utf-8"))
        except Full:
            raise ValueError("Interactive input queue full; do not replay blindly")
        if eof:
            record["input_closed"] = True
    return {"status":"accepted", "execution_request_id":request_id, "runner":runner, "retry_safe":False}


def _require_sandbox_execution(request, ledger):
    request_id = _execution_request_id(request.get("execution_request_id"))
    record = ledger.get(request_id)
    if record is None:
        raise PermissionError("Execution unavailable")
    _check_execution_owner(request, record)
    if not record.get("sandbox"):
        raise PermissionError("Execution unavailable")


def _execution_result(
    request: dict[str, object],
    runner: dict[str, object],
    ledger: dict[str, dict[str, object]],
    journal=None,
) -> dict[str, object]:
    request_id = _execution_request_id(request.get("execution_request_id"))
    record = ledger.get(request_id)
    if record is None:
        if journal is not None:
            return journal.result(request_id, _conversation_owner(request), runner,
                                  sandbox_only=request.get("op") == "sandbox_result")
        raise PermissionError("Execution unavailable")
    _check_execution_owner(request, record)
    if request.get("op") == "sandbox_result" and not record.get("sandbox"):
        raise PermissionError("Execution unavailable")
    return _collect_execution(request_id, record, runner)


def _cancel_execution(
    request: dict[str, object],
    runner: dict[str, object],
    ledger: dict[str, dict[str, object]],
    journal=None,
) -> dict[str, object]:
    request_id = _execution_request_id(request.get("execution_request_id"))
    record = ledger.get(request_id)
    if record is None:
        if journal is not None:
            saved = journal.result(request_id, _conversation_owner(request), runner,
                                   sandbox_only=request.get("op") == "sandbox_cancel")
            if saved.get("error_type") == "RunnerExecutionIndeterminate":
                return saved
            return {"status": "already_terminal", "execution_request_id": request_id,
                    "result_status": saved.get("terminal_status", saved["status"]), "runner": runner}
        raise PermissionError("Execution unavailable")
    _check_execution_owner(request, record)
    if request.get("op") == "sandbox_cancel" and not record.get("sandbox"):
        raise PermissionError("Execution unavailable")
    cached = record.get("result")
    if cached is None and record["future"].done():
        cached = _collect_execution(request_id, record, runner)
    if isinstance(cached, dict):
        return {
            "status": "already_terminal",
            "execution_request_id": request_id,
            "result_status": cached.get("status"),
            "runner": runner,
        }
    lock = record.get("lock")
    if lock is None:
        raise RuntimeError("execution record has no cancellation lock")
    with lock:
        record["cancel_requested"] = True
        process = record.get("process")
        if process is not None and process.poll() is None:
            terminate_owned_process_tree(process)
    return {
        "status": "cancellation_requested",
        "execution_request_id": request_id,
        "runner": runner,
    }


def _runner_workload(ledger: dict[str, dict[str, object]]) -> dict[str, int]:
    active = 0
    completed = 0
    for record in ledger.values():
        if isinstance(record.get("result"), dict):
            completed += 1
        elif record["future"].done():
            completed += 1
        else:
            active += 1
    return {
        "active_executions": active,
        "retained_executions": len(ledger),
        "completed_executions": completed,
    }


def _write_state(path: Path, data: dict[str, object]) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)


def serve(address: str, auth_file: Path, state_file: Path) -> int:
    mutex = _acquire_runner_mutex(state_file)
    listener = None
    runner = None
    executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="execution-runner")
    ledger: dict[str, dict[str, object]] = {}
    journal = None
    try:
        journal = RunnerReceipts(state_file.parent / "execution-receipts.sqlite3")
        authkey = read_auth_file(auth_file)
        runner_instance_id = uuid4().hex
        runner = _runner_info(runner_instance_id)
        listener = Listener(address, family="AF_PIPE", authkey=authkey)
        _write_state(state_file, {"status": "ready", **runner, "address": address})
        running = True
        while running:
            connection = listener.accept()
            try:
                request = _decode(connection.recv_bytes(MAX_MESSAGE_BYTES))
                _validate_request(request)
                op = request.get("op")
                if op == "ping":
                    response = {
                        "status": "ok",
                        "runner": runner,
                        "workload": _runner_workload(ledger),
                    }
                elif op == "probe":
                    response = _probe(runner)
                elif op in {"submit_resolved", "submit_sandbox", "submit_sandbox_project"}:
                    response = _submit_execution(request, runner, executor, ledger, journal)
                elif op == "sandbox_project_poll":
                    response = _project_poll(request, runner, ledger)
                elif op == "sandbox_project_input":
                    response = _project_input(request, runner, ledger)
                elif op in {"sandbox_project_status", "sandbox_project_close", "sandbox_project_recover"}:
                    from execution import sandbox_project as project
                    project_id = project.validate_id(request.get("project_id"))
                    owner = _conversation_owner(request)
                    if op == "sandbox_project_status":
                        offset = request.get("offset", 0)
                        if type(offset) is not int or offset < 0:
                            raise ValueError("Invalid project diff cursor")
                        response = project.project_status(project_id, _project_policy, offset=offset, owner=owner)
                    elif op == "sandbox_project_recover":
                        response = project.recover_project(project_id, request.get("execution_request_id"), _project_policy, owner=owner)
                    else:
                        response = project.close_project(project_id, _project_policy, owner=owner)
                    response["runner"] = runner
                elif op == "sandbox_result":
                    response = _execution_result(request, runner, ledger, journal)
                elif op == "sandbox_cancel":
                    response = _cancel_execution(request, runner, ledger, journal)
                elif op == "execution_result":
                    response = _execution_result(request, runner, ledger, journal)
                elif op == "cancel_execution":
                    response = _cancel_execution(request, runner, ledger, journal)
                elif op == "shutdown":
                    workload = _runner_workload(ledger)
                    if workload["active_executions"]:
                        response = {
                            "status": "error",
                            "error_type": "RunnerBusy",
                            "message": "execution runner has active executions",
                            "workload": workload,
                            "runner": runner,
                        }
                    else:
                        response = {"status": "stopping", "runner": runner}
                        running = False
                else:
                    raise ValueError("unsupported runner operation")
            except Exception as exc:
                response = {
                    "status": "error",
                    "error_type": type(exc).__name__,
                    "message": str(exc)[:2000],
                    "runner": runner,
                }
            try:
                connection.send_bytes(_encode(response))
            except (BrokenPipeError, EOFError, OSError):
                # The Control Plane may disappear during an HTTP restart.  The Runner
                # keeps ownership of any submitted execution and retains its result.
                pass
            finally:
                connection.close()
    finally:
        if listener is not None:
            listener.close()
        executor.shutdown(wait=True, cancel_futures=False)
        if journal is not None:
            journal.close()
        if runner is not None:
            _write_state(state_file, {"status": "stopped", **runner, "address": address})
        _release_runner_mutex(mutex)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--address", required=True)
    parser.add_argument("--auth-file", required=True)
    parser.add_argument("--state-file", required=True)
    args = parser.parse_args()
    return serve(args.address, Path(args.auth_file), Path(args.state_file))


if __name__ == "__main__":
    raise SystemExit(main())

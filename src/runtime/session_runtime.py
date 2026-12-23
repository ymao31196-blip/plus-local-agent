"""Bounded persistent local process sessions for PLA.

The current transport is pipe-backed.  The public contract is deliberately
backend-neutral so a future ConPTY backend can replace the transport without
changing ChatGPT-facing session semantics.
"""
from __future__ import annotations

from collections import deque
import base64
import codecs
import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import subprocess
from threading import Condition, Lock, RLock, Thread
import time
from typing import Any, Mapping
from uuid import uuid4

from execution.execution_backend import runner_metadata, spawn_session_backend
from execution.execution_runtime import ExecutionPermissionEnvelope
from execution.command_semantics import classify_command
from execution.execution_program_policy import SESSION_ALLOWED_PROGRAMS
from execution.shell_interpreters import SHELLS, build_interactive_launch, resolve_interpreter, terminate_wsl_process_group
from runtime.runtime_context import current_trace, terminate_owned_process_tree


MAX_SESSIONS = 32
MAX_EVENTS = 256
MAX_READ_EVENTS = 64
DEFAULT_READ_OUTPUT_BYTES = 20_000
MAX_READ_OUTPUT_BYTES = 200_000
MAX_INPUT_CHARACTERS = 65_536
MAX_INPUT_BYTES = 65_536
MAX_WAIT_SECONDS = 60
OUTPUT_CHUNK_CHARACTERS = 4_096
MAX_REVIEWED_HOST_SHELL_LIFETIME_SECONDS = 900

_CONFIRMED_SESSION_WRITE_SUGGESTION = {
    "name": "runtime.confirmed_session_write",
    "surface": "capability",
    "purpose": "Write to an interactive code session behind explicit INVOKE confirmation.",
}
_INTERACTIVE_CODE_ACTIONS = {"repl", "interactive", "module.code"}
_WSL_PGID_RE = re.compile(r"__PLA_WSL_PGID__(\d+)")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_longlong),
        ("TotalKernelTime", ctypes.c_longlong),
        ("ThisPeriodTotalUserTime", ctypes.c_longlong),
        ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


class _WindowsKillOnCloseJob:
    """Own a Job Object that kills its member tree when the last handle closes."""

    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
    JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

    def __init__(self) -> None:
        if os.name != "nt":
            raise RuntimeError("Persistent process sessions currently require Windows")

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        kernel32.SetInformationJobObject.restype = wintypes.BOOL
        kernel32.AssignProcessToJobObject.argtypes = [
            wintypes.HANDLE,
            wintypes.HANDLE,
        ]
        kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.TerminateJobObject.restype = wintypes.BOOL
        kernel32.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryInformationJobObject.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        handle = kernel32.CreateJobObjectW(None, None)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())

        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = (
            self.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        )
        ok = kernel32.SetInformationJobObject(
            handle,
            self.JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            error = ctypes.get_last_error()
            kernel32.CloseHandle(handle)
            raise ctypes.WinError(error)

        self._kernel32 = kernel32
        self._handle = handle
        self._closed = False
        self._verified = False
        self._cleanup_error = None

    def assign(self, process: subprocess.Popen) -> None:
        if self._closed:
            raise RuntimeError("Job Object is already closed")
        process_handle = wintypes.HANDLE(int(process._handle))
        if not self._kernel32.AssignProcessToJobObject(
            self._handle,
            process_handle,
        ):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        handle, self._handle = self._handle, None
        if handle:
            self._kernel32.CloseHandle(handle)

    def terminate_and_verify(self, *, timeout: float = 5.0) -> bool:
        """Terminate every Job member and verify the kernel reports zero active members.

        Closing a kill-on-close Job is the final fallback, but a successful
        CloseHandle alone is not evidence that all descendants have exited.
        A Job without breakaway permission contains the full Windows child tree.
        """
        if self._verified:
            return True
        if self._closed or not self._handle:
            return False

        def active_processes() -> int:
            info = _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
            returned = wintypes.DWORD()
            if not self._kernel32.QueryInformationJobObject(
                self._handle, self.JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION,
                ctypes.byref(info), ctypes.sizeof(info), ctypes.byref(returned),
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            return int(info.ActiveProcesses)

        try:
            if not self._kernel32.TerminateJobObject(self._handle, 1):
                # An already-empty Job can still be considered clean; any
                # non-empty Job must fail closed if explicit termination fails.
                if active_processes() != 0:
                    raise ctypes.WinError(ctypes.get_last_error())
            deadline = time.monotonic() + max(0.1, min(float(timeout), 15.0))
            while True:
                if active_processes() == 0:
                    self._verified = True
                    break
                if time.monotonic() >= deadline:
                    self._cleanup_error = "Job Object still contains active processes after termination timeout"
                    break
                time.sleep(0.025)
        except Exception as exc:
            self._cleanup_error = f"{type(exc).__name__}: {exc}"
        finally:
            # KILL_ON_JOB_CLOSE remains enabled even if verification failed.
            self.close()
        return self._verified


@dataclass
class _Session:
    session_id: str
    execution_id: str
    process: subprocess.Popen
    job: _WindowsKillOnCloseJob
    permissions: ExecutionPermissionEnvelope
    command_name: str
    conversation_number: int | None = None
    origin_trace: dict[str, Any] = field(default_factory=dict)
    runner: dict[str, object] = field(default_factory=dict)
    terminal_mode: str = "pipe"
    columns: int | None = None
    rows: int | None = None
    created_at: str = field(default_factory=_now)
    finished_at: str | None = None
    status: str = "running"
    returncode: int | None = None
    cursor: int = 0
    dropped_through_cursor: int = 0
    events: deque[dict[str, Any]] = field(
        default_factory=lambda: deque(maxlen=MAX_EVENTS)
    )
    exit_event_emitted: bool = False
    stdin_closed: bool = False
    operation_seq: int = 0
    session_kind: str = "process"
    host_shell_request_id: str | None = None
    host_shell_interpreter: str | None = None
    host_shell_distribution: str | None = None
    host_shell_executable: str | None = None
    host_shell_receipt_path: str | None = None
    host_shell_process_group: int | None = None
    host_shell_marker_buffer: str = ""
    host_shell_cleanup_verified: bool | None = None
    host_shell_audit_failed: bool = False
    expires_at: str | None = None
    lock: RLock = field(default_factory=RLock)
    interaction_lock: Lock = field(default_factory=Lock)
    condition: Condition = field(init=False)

    def __post_init__(self) -> None:
        self.condition = Condition(self.lock)


class InteractiveSessionStore:
    """Own persistent children by opaque session id, never caller-supplied PID."""

    def __init__(self, max_sessions: int = MAX_SESSIONS) -> None:
        if (
            isinstance(max_sessions, bool)
            or not isinstance(max_sessions, int)
            or not 1 <= max_sessions <= MAX_SESSIONS
        ):
            raise ValueError(
                f"max_sessions must be an integer from 1 to {MAX_SESSIONS}"
            )
        self.max_sessions = max_sessions
        self._lock = RLock()
        self._sessions: dict[str, _Session] = {}
        self._pending_opens = 0
        self._pending_host_shell_opens = 0

    def _get(self, session_id: str) -> _Session:
        from runtime.ownership import current_execution_owner, owner_matches, require_execution_owner
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("session_id must be a non-empty string")
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None or not owner_matches(session.conversation_number, current_execution_owner()):
            raise PermissionError("Process session unavailable")
        return session

    def _prune_terminal(self) -> None:
        terminal = [
            item
            for item in self._sessions.values()
            if item.status in {"exited", "closed", "failed"}
        ]
        terminal.sort(key=lambda item: item.created_at)
        while len(self._sessions) + self._pending_opens >= self.max_sessions and terminal:
            victim = terminal.pop(0)
            self._sessions.pop(victim.session_id, None)

    @staticmethod
    def _append_event(
        session: _Session,
        event_type: str,
        data: dict[str, Any],
    ) -> None:
        with session.condition:
            if len(session.events) == MAX_EVENTS:
                session.dropped_through_cursor = session.events[0]["cursor"]
            session.cursor += 1
            session.events.append(
                {
                    "cursor": session.cursor,
                    "type": event_type,
                    "created_at": _now(),
                    "execution_id": session.execution_id,
                    "data": data,
                }
            )
            session.condition.notify_all()

    def _append_output(
        self,
        session: _Session,
        stream: str,
        content: str,
        *,
        final: bool = False,
    ) -> None:
        if not content and not final:
            return
        self._append_event(
            session,
            "output",
            {
                "stream": stream,
                "content": content,
                "final": final,
            },
        )

    def _record_exit(self, session: _Session, returncode: int | None) -> None:
        with session.condition:
            session.returncode = returncode
            session.finished_at = session.finished_at or _now()
            if session.status == "running":
                session.status = "exited"
            if session.exit_event_emitted:
                session.condition.notify_all()
                return
            session.exit_event_emitted = True
            if len(session.events) == MAX_EVENTS:
                session.dropped_through_cursor = session.events[0]["cursor"]
            session.cursor += 1
            session.events.append(
                {
                    "cursor": session.cursor,
                    "type": "process_exit",
                    "created_at": _now(),
                    "execution_id": session.execution_id,
                    "data": {
                        "returncode": returncode,
                        "status": session.status,
                    },
                }
            )
            session.condition.notify_all()
        if session.session_kind == "reviewed_host_shell" and session.host_shell_receipt_path:
            try:
                from execution.host_shell_session import append_audit_event
                append_audit_event(session.host_shell_receipt_path, "process_exit", {
                    "session_id": session.session_id, "returncode": returncode,
                    "shell": session.host_shell_interpreter,
                })
            except Exception:
                session.host_shell_audit_failed = True

    def _reader(self, session: _Session, pipe, stream: str) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        pending = ""
        try:
            while True:
                block = os.read(pipe.fileno(), 8192)
                if not block:
                    pending += decoder.decode(b"", final=True)
                    break
                pending += decoder.decode(block, final=False)
                if session.session_kind == "reviewed_host_shell" and session.host_shell_interpreter == "wsl":
                    self._capture_wsl_process_group(session, pending)
                    pending = _WSL_PGID_RE.sub("", pending)
                # Flush partial lines too: prompts often have no newline and
                # otherwise deadlock an interactive caller waiting for output.
                # Bound each output event even for a very long single line.
                while pending:
                    newline = pending.find("\n") + 1
                    end = min(newline or len(pending), OUTPUT_CHUNK_CHARACTERS)
                    chunk, pending = pending[:end], pending[end:]
                    self._append_output(session, stream, chunk)
        except Exception as exc:
            self._append_event(
                session,
                "runtime_error",
                {
                    "stream": stream,
                    "error_type": type(exc).__name__,
                    "message": str(exc)[:2000],
                },
            )
        finally:
            if pending:
                self._append_output(session, stream, pending, final=True)
            try:
                pipe.close()
            except Exception:
                pass

    @staticmethod
    def _capture_wsl_process_group(session: _Session, content: str) -> None:
        with session.condition:
            if session.host_shell_process_group is not None:
                return
            combined = (session.host_shell_marker_buffer + content)[-512:]
            match = _WSL_PGID_RE.search(combined)
            if match:
                value = int(match.group(1))
                if value > 1:
                    session.host_shell_process_group = value
                    session.host_shell_marker_buffer = ""
                    session.condition.notify_all()
                    return
            session.host_shell_marker_buffer = combined[-64:]

    def _watch(self, session: _Session) -> None:
        try:
            returncode = session.process.wait()
            if session.session_kind == "reviewed_host_shell":
                # Do not publish an exited state until the Host Shell process
                # tree (including a WSL Linux process group) has been checked.
                self._terminate_host_shell_process_group(session)
            self._record_exit(session, returncode)
        finally:
            # A Host Shell Job is explicitly terminated and verified before the
            # exit event is published. Close remains the kill-on-close fallback.
            session.job.close()
            close_terminal = getattr(session.process, "close_terminal", None)
            if callable(close_terminal):
                close_terminal()

    def _open_resolved(
        self,
        **kwargs,
    ) -> dict[str, Any]:
        # Reserve a slot before releasing the lock for potentially slow spawn.
        # Concurrent requests cannot both pass the capacity check.
        with self._lock:
            self._prune_terminal()
            if len(self._sessions) + self._pending_opens >= self.max_sessions:
                raise RuntimeError(
                    f"At most {self.max_sessions} active process sessions are allowed"
                )
            self._pending_opens += 1
        try:
            return self._open_reserved(**kwargs)
        finally:
            with self._lock:
                self._pending_opens -= 1

    def _open_reserved(
        self,
        *,
        command: tuple[str, ...],
        cwd: Path,
        env: Mapping[str, str],
        permissions: ExecutionPermissionEnvelope,
        terminal_mode: str,
        columns: int,
        rows: int,
        conversation_number: int | None = None,
        session_kind: str = "process",
        host_shell_request_id: str | None = None,
        host_shell_interpreter: str | None = None,
        host_shell_distribution: str | None = None,
        host_shell_executable: str | None = None,
        host_shell_receipt_path: str | None = None,
        lifetime_seconds: int | None = None,
    ) -> dict[str, Any]:
        from runtime.ownership import require_execution_owner, valid_owner
        owner = require_execution_owner() if conversation_number is None else conversation_number
        if not valid_owner(owner):
            raise PermissionError("A valid execution owner is required for this session")
        if session_kind not in {"process", "reviewed_host_shell"}:
            raise ValueError("Unsupported process session kind")
        if session_kind == "reviewed_host_shell":
            if (not isinstance(host_shell_request_id, str) or
                    len(host_shell_request_id) != 32 or
                    any(ch not in "0123456789abcdef" for ch in host_shell_request_id) or
                    host_shell_interpreter not in SHELLS or
                    not isinstance(host_shell_executable, str) or not host_shell_executable or
                    (host_shell_receipt_path is not None and
                     (not isinstance(host_shell_receipt_path, str) or not host_shell_receipt_path)) or
                    type(lifetime_seconds) is not int or
                    not 1 <= lifetime_seconds <= MAX_REVIEWED_HOST_SHELL_LIFETIME_SECONDS):
                raise ValueError("Invalid reviewed host shell session metadata")
            if host_shell_interpreter == "wsl":
                if not isinstance(host_shell_distribution, str) or not host_shell_distribution:
                    raise ValueError("A WSL session requires a registered distribution")
            elif host_shell_distribution is not None:
                raise ValueError("Only WSL sessions may specify a distribution")
        elif any(value is not None for value in (
            host_shell_request_id, host_shell_interpreter, host_shell_distribution,
            host_shell_executable, host_shell_receipt_path, lifetime_seconds,
        )):
            raise ValueError("Host shell metadata is not valid for an ordinary process session")
        runner = runner_metadata()
        process = spawn_session_backend(
            command,
            cwd=cwd,
            env=env,
            terminal_mode=terminal_mode,
            columns=columns,
            rows=rows,
        )

        job = None
        try:
            job = _WindowsKillOnCloseJob()
            job.assign(process)
        except Exception:
            if job is not None:
                job.close()
            if process.poll() is None:
                terminate_owned_process_tree(process)
            close_terminal = getattr(process, "close_terminal", None)
            if callable(close_terminal):
                close_terminal()
            raise

        session = _Session(
            session_id=uuid4().hex,
            execution_id=uuid4().hex,
            process=process,
            job=job,
            permissions=permissions,
            command_name=Path(command[0]).name,
            conversation_number=owner,
            origin_trace=current_trace(),
            runner=runner,
            terminal_mode=terminal_mode,
            columns=columns if terminal_mode == "conpty" else None,
            rows=rows if terminal_mode == "conpty" else None,
            session_kind=session_kind,
            host_shell_request_id=host_shell_request_id,
            host_shell_interpreter=host_shell_interpreter,
            host_shell_distribution=host_shell_distribution,
            host_shell_executable=host_shell_executable,
            host_shell_receipt_path=host_shell_receipt_path,
            expires_at=(datetime.fromtimestamp(time.time() + lifetime_seconds, timezone.utc).isoformat()
                        if lifetime_seconds is not None else None),
        )
        with self._lock:
            self._sessions[session.session_id] = session

        readers = [("stdout", process.stdout)]
        if process.stderr is not None:
            readers.append(("stderr", process.stderr))
        for stream, pipe in readers:
            Thread(
                target=self._reader,
                args=(session, pipe, stream),
                daemon=True,
                name=f"pla-session-{session.session_id[:8]}-{stream}",
            ).start()
        if session.session_kind == "reviewed_host_shell" and session.host_shell_receipt_path:
            try:
                from execution.host_shell_session import append_audit_event
                append_audit_event(session.host_shell_receipt_path, "runtime_session_started", {
                    "session_id": session.session_id, "execution_id": session.execution_id,
                    "shell": session.host_shell_interpreter,
                    "distribution": session.host_shell_distribution,
                    "interpreter_path": session.host_shell_executable,
                    "expires_at": session.expires_at,
                })
            except Exception as exc:
                session.host_shell_audit_failed = True
                self._close_owned(session)
                raise RuntimeError("Host Shell session could not record its durable start audit") from exc
        Thread(
            target=self._watch,
            args=(session,),
            daemon=True,
            name=f"pla-session-{session.session_id[:8]}-watch",
        ).start()
        if lifetime_seconds is not None:
            Thread(
                target=self._expire_after,
                args=(session, lifetime_seconds),
                daemon=True,
                name=f"pla-session-{session.session_id[:8]}-expiry",
            ).start()

        return {
            "session_id": session.session_id,
            "execution_id": session.execution_id,
            "status": "running",
            "terminal_mode": terminal_mode,
            "command_name": session.command_name,
            "created_at": session.created_at,
            "next_cursor": 0,
            "permissions": permissions.to_dict(),
            "job_containment": "kill_on_close",
            "columns": session.columns,
            "rows": session.rows,
            "stdin_closed": session.stdin_closed,
            "operation_seq": session.operation_seq,
            "session_kind": session.session_kind,
            "shell": session.host_shell_interpreter,
            "distribution": session.host_shell_distribution,
            "interpreter_path": session.host_shell_executable,
            "returncode": session.returncode,
            "audit_complete": not session.host_shell_audit_failed,
            "expires_at": session.expires_at,
            "origin_trace": dict(session.origin_trace),
            "runner": dict(session.runner),
        }

    def _expire_after(self, session: _Session, lifetime_seconds: int) -> None:
        deadline = time.monotonic() + lifetime_seconds
        with session.condition:
            while session.status == "running":
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                session.condition.wait(remaining)
            if session.status != "running":
                return
        self._append_event(
            session,
            "session_expired",
            {"reason": "maximum_lifetime_reached", "expires_at": session.expires_at},
        )
        try:
            self._close_owned(session)
        except Exception as exc:
            self._append_event(
                session,
                "runtime_error",
                {"error_type": type(exc).__name__, "message": "Host shell expiry cleanup failed"},
            )

    def open(
        self,
        program: str,
        args: list[str] | None = None,
        cwd: str = ".",
        env: dict[str, str] | None = None,
        root: str = "workspace",
        terminal_mode: str = "pipe",
        columns: int = 120,
        rows: int = 30,
    ) -> dict[str, Any]:
        """Open one persistent session through the existing local process policy."""

        # Lazy import avoids a module cycle: local_tools imports SESSION_STORE.
        from tooling import local_tools
        args = [] if args is None else args
        if not isinstance(args, list) or any(
            not isinstance(item, str) for item in args
        ):
            raise TypeError("args must be an array of strings")
        if terminal_mode not in {"pipe", "conpty"}:
            raise ValueError("terminal_mode must be 'pipe' or 'conpty'")
        for name, value in (("columns", columns), ("rows", rows)):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{name} must be an integer")
            if not 1 <= value <= 32767:
                raise ValueError(f"{name} must be between 1 and 32767")

        program_name = Path(program).name.lower()
        if program_name not in SESSION_ALLOWED_PROGRAMS:
            raise ValueError(f"Program not allowed: {program}")

        semantic = classify_command(program, args)
        steering = local_tools.steer_run_process(program, args, root)
        if steering is not None:
            steering.setdefault("command_semantic", semantic.to_dict())
            return steering

        working_directory = local_tools.safe_path(cwd, root, "execute")
        if not working_directory.exists() or not working_directory.is_dir():
            raise ValueError(
                f"Working directory does not exist or is not a directory: {cwd}"
            )

        command = [program, *args]
        if program_name in {"pytest", "pytest.exe"}:
            import sys

            command = [sys.executable, "-m", "pytest", *args]

        relative_cwd = local_tools._relative_path(working_directory, root)
        permissions = ExecutionPermissionEnvelope(
            selected_root=root,
            cwd=relative_cwd,
            route=(
                "interactive_conpty_session"
                if terminal_mode == "conpty"
                else "interactive_pipe_session"
            ),
            program_policy="allowlisted_program",
            semantic_domain=semantic.domain,
            semantic_action=semantic.action,
            semantic_risk_level=semantic.risk_level,
            semantic_effect_class=semantic.effect_class,
            network_intent=semantic.network_intent,
            semantic_confidence=semantic.confidence,
        )
        return self._open_resolved(
            command=tuple(command),
            cwd=working_directory,
            env=local_tools._validate_process_env(env),
            permissions=permissions,
            terminal_mode=terminal_mode,
            columns=columns,
            rows=rows,
        )

    def open_reviewed_host_shell(
        self,
        *,
        request_id: str,
        shell: str,
        target: Path,
        root: str,
        cwd_relative: str,
        conversation_number: int,
        distribution: str | None = None,
        expected_executable: str | None = None,
        receipt_path: str | None = None,
    ) -> dict[str, Any]:
        """Start one discovered Host Shell interpreter after a private Desktop review.

        This method is intentionally not exposed as an MCP capability. The
        caller must be the Desktop review path and must supply the owner captured
        when the proposal was created. Ordinary process-session allowlists remain
        unchanged.
        """
        if os.environ.get("PLA_DESKTOP_RUNTIME") != "1":
            raise RuntimeError("Reviewed host shell sessions require PLA Desktop")
        if os.name != "nt":
            raise RuntimeError("Reviewed host shell sessions require Windows")
        from runtime.ownership import valid_owner
        if not valid_owner(conversation_number):
            raise PermissionError("A valid proposal owner is required")
        if not isinstance(request_id, str) or len(request_id) != 32 or any(
            ch not in "0123456789abcdef" for ch in request_id
        ):
            raise ValueError("Invalid host shell request ID")
        if shell not in SHELLS:
            raise ValueError(f"Choose one of: {', '.join(SHELLS)}")
        if (not isinstance(root, str) or not root or len(root) > 128 or root.casefold() == "pla" or
                any(ord(ch) < 32 for ch in root)):
            raise ValueError("Host shell sessions require a non-private authorized root")
        if not isinstance(cwd_relative, str) or not cwd_relative or len(cwd_relative) > 1024 or any(
            ord(ch) < 32 for ch in cwd_relative
        ):
            raise ValueError("A normalized authorized working directory is required")
        relative_cwd = Path(cwd_relative)
        if relative_cwd.is_absolute() or relative_cwd.drive or ".." in relative_cwd.parts:
            raise ValueError("Host shell working directory must remain relative to its approved root")
        target = Path(target).resolve(strict=True)
        if not target.is_dir():
            raise ValueError("Host shell working directory is unavailable")
        import ctypes
        if ctypes.windll.shell32.IsUserAnAdmin():
            raise RuntimeError("Host shell sessions are disabled in elevated Desktop")
        launch = build_interactive_launch(shell, target, distribution=distribution)
        executable = launch.interpreter.executable
        if executable is None:
            raise RuntimeError(f"{shell} interpreter was not resolved")
        if expected_executable is not None and str(executable) != expected_executable:
            raise RuntimeError("Selected Shell interpreter changed after Desktop review")
        permissions = ExecutionPermissionEnvelope(
            selected_root=root,
            cwd=cwd_relative,
            route="interactive_conpty_session",
            program_policy="fixed_system_program",
            confirmation_required=True,
            confirmation_supplied=True,
            semantic_domain=shell,
            semantic_action="interactive_shell",
            semantic_risk_level="destructive",
            semantic_effect_class="arbitrary_code",
            network_intent="possible",
            semantic_confidence="high",
            execution_policy_id="desktop_reviewed_host_shell",
            execution_policy_version="1",
        )
        with self._lock:
            active = [
                item for item in self._sessions.values()
                if item.session_kind == "reviewed_host_shell" and item.status == "running"
            ]
            if active or self._pending_host_shell_opens:
                raise RuntimeError("Only one reviewed host shell session may be active")
            self._pending_host_shell_opens += 1
        try:
            opened = self._open_resolved(
                command=launch.argv,
                cwd=launch.cwd,
                env=launch.env,
                permissions=permissions,
                terminal_mode="conpty",
                columns=120,
                rows=30,
                conversation_number=conversation_number,
                session_kind="reviewed_host_shell",
                host_shell_request_id=request_id,
                host_shell_interpreter=shell,
                host_shell_distribution=launch.interpreter.distribution,
                host_shell_executable=str(executable),
                host_shell_receipt_path=receipt_path,
                lifetime_seconds=MAX_REVIEWED_HOST_SHELL_LIFETIME_SECONDS,
            )
            result = self._sessions[opened["session_id"]]
            if shell == "wsl":
                deadline = time.monotonic() + 12
                with result.condition:
                    while result.host_shell_process_group is None and result.status == "running":
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            break
                        result.condition.wait(remaining)
                if result.host_shell_process_group is None:
                    self._close_owned(result)
                    raise RuntimeError("WSL Shell started without a verifiable Linux process-group handshake; the Windows launcher was closed, but Linux cleanup could not be verified")
                return {**self._session_open_result(result), "shell": shell, "distribution": launch.interpreter.distribution,
                        "interpreter_path": str(executable), "process_group_id": result.host_shell_process_group}
            return {
                **opened,
                "shell": shell,
                "distribution": launch.interpreter.distribution,
                "interpreter_path": str(executable),
            }
        finally:
            with self._lock:
                self._pending_host_shell_opens -= 1

    @staticmethod
    def _session_open_result(session: _Session) -> dict[str, Any]:
        return {
            "session_id": session.session_id,
            "execution_id": session.execution_id,
            "status": session.status,
            "terminal_mode": session.terminal_mode,
            "command_name": session.command_name,
            "created_at": session.created_at,
            "next_cursor": 0,
            "permissions": session.permissions.to_dict(),
            "job_containment": "kill_on_close",
            "columns": session.columns,
            "rows": session.rows,
            "stdin_closed": session.stdin_closed,
            "operation_seq": session.operation_seq,
            "session_kind": session.session_kind,
            "expires_at": session.expires_at,
            "shell": session.host_shell_interpreter,
            "distribution": session.host_shell_distribution,
            "interpreter_path": session.host_shell_executable,
            "audit_complete": not session.host_shell_audit_failed,
            "origin_trace": dict(session.origin_trace),
            "runner": dict(session.runner),
        }

    def find_reviewed_host_shell(self, request_id: str, conversation_number: int) -> dict[str, Any] | None:
        from runtime.ownership import owner_matches
        with self._lock:
            session = next((
                item for item in self._sessions.values()
                if item.session_kind == "reviewed_host_shell" and item.host_shell_request_id == request_id
            ), None)
        if session is None or not owner_matches(session.conversation_number, conversation_number):
            return None
        return {
            "session_id": session.session_id,
            "status": session.status,
            "expires_at": session.expires_at,
            "created_at": session.created_at,
            "command_name": session.command_name,
            "returncode": session.returncode,
            "shell": session.host_shell_interpreter,
            "distribution": session.host_shell_distribution,
            "interpreter_path": session.host_shell_executable,
            "process_group_id": session.host_shell_process_group,
            "cleanup_verified": session.host_shell_cleanup_verified,
            "audit_complete": not session.host_shell_audit_failed,
        }

    def list_reviewed_host_shells(self) -> list[dict[str, Any]]:
        with self._lock:
            sessions = [item for item in self._sessions.values() if item.session_kind == "reviewed_host_shell"]
        return [{
            "session_id": item.session_id,
            "request_id": item.host_shell_request_id,
            "status": item.status,
            "created_at": item.created_at,
            "expires_at": item.expires_at,
            "command_name": item.command_name,
            "shell": item.host_shell_interpreter,
            "distribution": item.host_shell_distribution,
            "interpreter_path": item.host_shell_executable,
            "returncode": item.returncode,
            "cleanup_verified": item.host_shell_cleanup_verified,
            "audit_complete": not item.host_shell_audit_failed,
            "root": item.permissions.selected_root,
            "cwd": item.permissions.cwd,
        } for item in sorted(sessions, key=lambda item: item.created_at)]

    def desktop_terminate_reviewed_host_shell(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None or session.session_kind != "reviewed_host_shell":
            raise ValueError("Reviewed host shell session is unavailable")
        return self._close_owned(session)

    @staticmethod
    def _record_interaction(session: _Session, action: str, payload: bytes | None = None) -> int:
        with session.lock:
            session.operation_seq += 1
            operation_seq = session.operation_seq
        data = {
            "operation_seq": operation_seq,
            "action": action,
            "trace": current_trace(),
        }
        if payload is not None and session.session_kind == "reviewed_host_shell":
            # Record verifiable input evidence without persisting command text or secrets.
            data.update({"input_bytes": len(payload), "input_sha256": hashlib.sha256(payload).hexdigest()})
        InteractiveSessionStore._append_event(
            session,
            "interaction",
            data,
        )
        if session.session_kind == "reviewed_host_shell" and session.host_shell_receipt_path:
            try:
                from execution.host_shell_session import append_audit_event
                append_audit_event(session.host_shell_receipt_path, "session_interaction", data)
            except Exception as exc:
                session.host_shell_audit_failed = True
                if action not in {"close", "terminate", "close_stdin", "resize"}:
                    raise RuntimeError("Durable Host Shell audit write failed; command input was not sent") from exc
        return operation_seq

    @staticmethod
    def _input_policy(session: _Session, payload: bytes) -> dict[str, Any]:
        permissions = session.permissions
        if payload == b"\x03":
            return {
                "policy_id": "session_control_input",
                "policy_version": "1",
                "requires_confirmation": False,
                "risk_level": "write_local",
                "effect_class": "control_input",
                "network_intent": "none",
                "confidence": "high",
                "reason": "terminal interrupt control input",
            }
        if session.session_kind == "reviewed_host_shell":
            return {
                "policy_id": "desktop_reviewed_host_shell_input",
                "policy_version": "1",
                "requires_confirmation": False,
                "risk_level": "destructive",
                "effect_class": "arbitrary_code",
                "network_intent": "possible",
                "confidence": "high",
                "reason": "this time-limited host shell was explicitly approved in PLA Desktop",
            }
        interactive_code = (
            permissions.semantic_domain == "python"
            and permissions.semantic_action in _INTERACTIVE_CODE_ACTIONS
        )
        if interactive_code:
            return {
                "policy_id": "interactive_session_input",
                "policy_version": "1",
                "requires_confirmation": True,
                "risk_level": "write_local",
                "effect_class": "arbitrary_code",
                "network_intent": "possible",
                "confidence": "high",
                "reason": "stdin is executable code for an interactive Python session",
            }
        return {
            "policy_id": "session_data_input",
            "policy_version": "1",
            "requires_confirmation": False,
            "risk_level": permissions.semantic_risk_level,
            "effect_class": "session_input",
            "network_intent": permissions.network_intent,
            "confidence": "high",
            "reason": "stdin is treated as data for this session origin",
        }

    def input_policy(self, session_id: str, payload: bytes) -> dict[str, Any]:
        if not isinstance(payload, bytes):
            raise TypeError("payload must be bytes")
        if len(payload) > MAX_INPUT_BYTES:
            raise ValueError(f"input cannot exceed {MAX_INPUT_BYTES} bytes")
        session = self._get(session_id)
        policy = self._input_policy(session, payload)
        return {
            "session_id": session_id,
            "execution_id": session.execution_id,
            "terminal_mode": session.terminal_mode,
            "command_name": session.command_name,
            "origin_semantic": {
                "domain": session.permissions.semantic_domain,
                "action": session.permissions.semantic_action,
                "risk_level": session.permissions.semantic_risk_level,
                "effect_class": session.permissions.semantic_effect_class,
            },
            **policy,
        }

    def _write_bytes_unchecked(
        self,
        session: _Session,
        payload: bytes,
        *,
        confirmed: bool,
        input_policy: dict[str, Any],
    ) -> dict[str, Any]:
        with session.interaction_lock:
            operation_seq = self._record_interaction(
                session,
                "write_confirmed" if confirmed else "write",
                payload,
            )
            with session.lock:
                if session.status != "running" or session.process.poll() is not None:
                    raise RuntimeError("Process session is not running")
                if session.stdin_closed or session.process.stdin is None:
                    raise RuntimeError("Process session stdin is closed")
                try:
                    session.process.stdin.write(payload)
                    session.process.stdin.flush()
                except (BrokenPipeError, OSError) as exc:
                    session.stdin_closed = True
                    raise RuntimeError("Process session stdin is closed") from exc

        return {
            "session_id": session.session_id,
            "execution_id": session.execution_id,
            "status": session.status,
            "bytes_written": len(payload),
            "operation_seq": operation_seq,
            "terminal_mode": session.terminal_mode,
            "input_policy": input_policy,
            "confirmation_required": bool(input_policy["requires_confirmation"]),
            "confirmation_supplied": confirmed,
        }

    def write_bytes(self, session_id: str, payload: bytes) -> dict[str, Any]:
        policy = self.input_policy(session_id, payload)
        session = self._get(session_id)
        if policy["requires_confirmation"]:
            return {
                "status": "blocked",
                "reason": "session_input_confirmation_required",
                "session_id": session_id,
                "execution_id": session.execution_id,
                "terminal_mode": session.terminal_mode,
                "operation_seq": session.operation_seq,
                "bytes_requested": len(payload),
                "input_policy": policy,
                "suggested_capabilities": [dict(_CONFIRMED_SESSION_WRITE_SUGGESTION)],
            }
        return self._write_bytes_unchecked(
            session,
            payload,
            confirmed=False,
            input_policy=policy,
        )

    def write_confirmed_bytes(self, session_id: str, payload: bytes) -> dict[str, Any]:
        policy = self.input_policy(session_id, payload)
        if not policy["requires_confirmation"]:
            raise ValueError(
                "runtime.confirmed_session_write only accepts session input that requires confirmation"
            )
        session = self._get(session_id)
        return self._write_bytes_unchecked(
            session,
            payload,
            confirmed=True,
            input_policy=policy,
        )

    def write(self, session_id: str, input_text: str) -> dict[str, Any]:
        if not isinstance(input_text, str):
            raise TypeError("input must be a string")
        if len(input_text) > MAX_INPUT_CHARACTERS:
            raise ValueError(
                f"input cannot exceed {MAX_INPUT_CHARACTERS} characters"
            )
        payload = input_text.encode("utf-8")
        result = self.write_bytes(session_id, payload)
        if "bytes_written" in result:
            result["characters_written"] = len(input_text)
        else:
            result["characters_requested"] = len(input_text)
        return result

    def write_confirmed(self, session_id: str, input_text: str) -> dict[str, Any]:
        if not isinstance(input_text, str):
            raise TypeError("input must be a string")
        if len(input_text) > MAX_INPUT_CHARACTERS:
            raise ValueError(
                f"input cannot exceed {MAX_INPUT_CHARACTERS} characters"
            )
        result = self.write_confirmed_bytes(session_id, input_text.encode("utf-8"))
        result["characters_written"] = len(input_text)
        return result

    def write_base64(self, session_id: str, input_base64: str) -> dict[str, Any]:
        if not isinstance(input_base64, str):
            raise TypeError("input_base64 must be a string")
        try:
            payload = base64.b64decode(input_base64, validate=True)
        except Exception as exc:
            raise ValueError("input_base64 must be valid base64") from exc
        return self.write_bytes(session_id, payload)

    def write_confirmed_base64(self, session_id: str, input_base64: str) -> dict[str, Any]:
        if not isinstance(input_base64, str):
            raise TypeError("input_base64 must be a string")
        try:
            payload = base64.b64decode(input_base64, validate=True)
        except Exception as exc:
            raise ValueError("input_base64 must be valid base64") from exc
        return self.write_confirmed_bytes(session_id, payload)

    def close_stdin(self, session_id: str) -> dict[str, Any]:
        session = self._get(session_id)
        with session.interaction_lock:
            operation_seq = self._record_interaction(session, "close_stdin")
            with session.lock:
                if session.stdin_closed:
                    return {
                        "session_id": session_id,
                        "execution_id": session.execution_id,
                        "status": session.status,
                        "stdin_closed": True,
                        "operation_seq": operation_seq,
                        "terminal_mode": session.terminal_mode,
                    }
                if session.process.stdin is None:
                    raise RuntimeError("Process session stdin is unavailable")
                try:
                    session.process.stdin.close()
                except OSError as exc:
                    raise RuntimeError("Failed to close process session stdin") from exc
                session.stdin_closed = True

        self._append_event(
            session,
            "stdin_closed",
            {"operation_seq": operation_seq},
        )
        return {
            "session_id": session_id,
            "execution_id": session.execution_id,
            "status": session.status,
            "stdin_closed": True,
            "operation_seq": operation_seq,
            "terminal_mode": session.terminal_mode,
        }

    def resize(self, session_id: str, columns: int, rows: int) -> dict[str, Any]:
        session = self._get(session_id)
        if session.terminal_mode != "conpty":
            raise RuntimeError("Only ConPTY sessions support resize")
        for name, value in (("columns", columns), ("rows", rows)):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{name} must be an integer")
            if not 1 <= value <= 32767:
                raise ValueError(f"{name} must be between 1 and 32767")

        with session.interaction_lock:
            operation_seq = self._record_interaction(session, "resize")
            with session.lock:
                if session.status != "running" or session.process.poll() is not None:
                    raise RuntimeError("Process session is not running")
                resize = getattr(session.process, "resize", None)
                if not callable(resize):
                    raise RuntimeError("Process session backend does not support resize")
                resize(columns, rows)
                session.columns = columns
                session.rows = rows

        self._append_event(
            session,
            "resize",
            {"columns": columns, "rows": rows, "operation_seq": operation_seq},
        )
        return {
            "session_id": session_id,
            "execution_id": session.execution_id,
            "status": session.status,
            "terminal_mode": session.terminal_mode,
            "columns": columns,
            "rows": rows,
            "operation_seq": operation_seq,
        }

    def terminate(self, session_id: str) -> dict[str, Any]:
        """Terminate the owned process tree but retain the session record."""

        session = self._get(session_id)
        with session.interaction_lock:
            operation_seq = self._record_interaction(session, "terminate")
            with session.lock:
                if session.status == "closed":
                    raise RuntimeError("Process session is closed")
                already_exited = session.process.poll() is not None
            cleanup_verified = self._terminate_host_shell_process_group(session)
            if not already_exited:
                session.job.close()
                if session.process.poll() is None:
                    terminate_owned_process_tree(session.process)
                try:
                    session.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
            self._record_exit(session, session.process.poll())

        self._append_event(
            session,
            "terminate",
            {"operation_seq": operation_seq, "returncode": session.returncode},
        )
        return {
            "session_id": session_id,
            "execution_id": session.execution_id,
            "status": session.status,
            "returncode": session.returncode,
            "operation_seq": operation_seq,
            "terminal_mode": session.terminal_mode,
            "cleanup_verified": cleanup_verified,
            "audit_complete": not session.host_shell_audit_failed,
        }

    @staticmethod
    def _apply_output_budget(
        events: list[dict[str, Any]],
        max_output_bytes: int,
    ) -> tuple[list[dict[str, Any]], dict[str, int | bool]]:
        remaining = max_output_bytes
        original_bytes = 0
        returned_bytes = 0
        budgeted: list[dict[str, Any]] = []

        for event in events:
            copied = dict(event)
            copied["data"] = dict(event.get("data") or {})
            if event.get("type") == "output":
                content = copied["data"].get("content", "")
                encoded = content.encode("utf-8")
                size = len(encoded)
                original_bytes += size
                if size > remaining:
                    prefix = encoded[:remaining].decode("utf-8", errors="ignore")
                    kept = len(prefix.encode("utf-8"))
                    copied["data"]["content"] = prefix
                    copied["data"]["truncated"] = True
                    copied["data"]["original_bytes"] = size
                    copied["data"]["omitted_bytes"] = size - kept
                    returned_bytes += kept
                    remaining = max(0, remaining - kept)
                else:
                    returned_bytes += size
                    remaining -= size
            budgeted.append(copied)

        return budgeted, {
            "output_original_bytes": original_bytes,
            "output_returned_bytes": returned_bytes,
            "output_omitted_bytes": original_bytes - returned_bytes,
            "output_truncated": original_bytes > returned_bytes,
        }

    def read(
        self,
        session_id: str,
        cursor: int = 0,
        wait_seconds: float = 0,
        max_output_bytes: int = DEFAULT_READ_OUTPUT_BYTES,
        complete_events: bool = False,
    ) -> dict[str, Any]:
        if type(cursor) is not int or cursor < 0:
            raise ValueError("cursor must be a non-negative integer")
        if (
            isinstance(wait_seconds, bool)
            or not isinstance(wait_seconds, (int, float))
            or not 0 <= wait_seconds <= MAX_WAIT_SECONDS
        ):
            raise ValueError(
                f"wait_seconds must be between 0 and {MAX_WAIT_SECONDS}"
            )
        if (
            isinstance(max_output_bytes, bool)
            or not isinstance(max_output_bytes, int)
            or not 0 <= max_output_bytes <= MAX_READ_OUTPUT_BYTES
        ):
            raise ValueError(
                f"max_output_bytes must be between 0 and {MAX_READ_OUTPUT_BYTES}"
            )
        if type(complete_events) is not bool:
            raise ValueError("complete_events must be a boolean")
        if complete_events and max_output_bytes < OUTPUT_CHUNK_CHARACTERS * 4:
            raise ValueError("complete_events requires max_output_bytes >= 16384")

        session = self._get(session_id)
        deadline = time.monotonic() + wait_seconds
        with session.condition:
            while True:
                events = [
                    dict(item)
                    for item in session.events
                    if item["cursor"] > cursor
                ][:MAX_READ_EVENTS]
                if (
                    events
                    or session.status != "running"
                    or wait_seconds == 0
                ):
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                session.condition.wait(remaining)

            if complete_events:
                # Do not advance over an event whose bytes were not returned.
                # Ring-buffer eviction is still reported separately.
                remaining = max_output_bytes
                count = 0
                for event in events:
                    size = len(event.get("data", {}).get("content", "").encode("utf-8")) if event["type"] == "output" else 0
                    if size > remaining:
                        break
                    remaining -= size
                    count += 1
                events = events[:count]
            next_cursor = events[-1]["cursor"] if events else cursor
            has_more = any(
                item["cursor"] > next_cursor
                for item in session.events
            )
            budgeted_events, budget = self._apply_output_budget(
                events,
                max_output_bytes,
            )
            if session.session_kind == "reviewed_host_shell" and session.host_shell_receipt_path:
                output_bytes = "".join(
                    event.get("data", {}).get("content", "")
                    for event in budgeted_events if event.get("type") == "output"
                ).encode("utf-8")
                try:
                    from execution.host_shell_session import append_audit_event
                    append_audit_event(session.host_shell_receipt_path, "session_output_read", {
                        "session_id": session.session_id,
                        "cursor": cursor,
                        "next_cursor": next_cursor,
                        "output_bytes": len(output_bytes),
                        "output_sha256": hashlib.sha256(output_bytes).hexdigest(),
                        "event_count": len(budgeted_events),
                    })
                except Exception as exc:
                    session.host_shell_audit_failed = True
                    raise RuntimeError("Durable Host Shell output-read audit failed") from exc
            return {
                "session_id": session_id,
                "execution_id": session.execution_id,
                "status": session.status,
                "returncode": session.returncode,
                "created_at": session.created_at,
                "finished_at": session.finished_at,
                "events": budgeted_events,
                "next_cursor": next_cursor,
                "events_truncated": cursor < session.dropped_through_cursor,
                "dropped_through_cursor": session.dropped_through_cursor,
                "has_more": has_more,
                "permissions": session.permissions.to_dict(),
                "origin_trace": dict(session.origin_trace),
                "runner": dict(session.runner),
                "terminal_mode": session.terminal_mode,
                "columns": session.columns,
                "rows": session.rows,
                "stdin_closed": session.stdin_closed,
                "operation_seq": session.operation_seq,
                "session_kind": session.session_kind,
                "shell": session.host_shell_interpreter,
                "distribution": session.host_shell_distribution,
                "interpreter_path": session.host_shell_executable,
                "returncode": session.returncode,
                "cleanup_verified": session.host_shell_cleanup_verified,
                "audit_complete": not session.host_shell_audit_failed,
                "expires_at": session.expires_at,
                "max_output_bytes": max_output_bytes,
                "complete_events": complete_events,
                **budget,
            }

    def close(self, session_id: str) -> dict[str, Any]:
        session = self._get(session_id)
        return self._close_owned(session)

    def _close_owned(self, session: _Session) -> dict[str, Any]:
        session_id = session.session_id
        with session.interaction_lock:
            operation_seq = self._record_interaction(session, "close")
            with session.lock:
                if session.status == "closed":
                    return {
                        "session_id": session_id,
                        "execution_id": session.execution_id,
                        "status": "closed",
                        "returncode": session.returncode,
                        "operation_seq": operation_seq,
                        "terminal_mode": session.terminal_mode,
                        "cleanup_verified": session.host_shell_cleanup_verified,
                        "audit_complete": not session.host_shell_audit_failed,
                    }
                session.status = "closed"
                session.finished_at = session.finished_at or _now()
                try:
                    if not session.stdin_closed and session.process.stdin is not None:
                        session.process.stdin.close()
                except Exception:
                    pass
                session.stdin_closed = True
                cleanup_verified = self._terminate_host_shell_process_group(session)
                session.job.close()

            if session.process.poll() is None:
                try:
                    session.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    terminate_owned_process_tree(session.process)
                    try:
                        session.process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass

            self._record_exit(session, session.process.poll())
        return {
            "session_id": session_id,
            "execution_id": session.execution_id,
            "status": "closed",
            "returncode": session.returncode,
            "operation_seq": operation_seq,
            "terminal_mode": session.terminal_mode,
            "cleanup_verified": cleanup_verified,
            "audit_complete": not session.host_shell_audit_failed,
        }

    @staticmethod
    def _terminate_host_shell_process_group(session: _Session) -> bool:
        if session.session_kind != "reviewed_host_shell":
            return True
        if session.host_shell_cleanup_verified is True and not session.host_shell_audit_failed:
            return True
        shell_cleanup_verified = True
        if session.host_shell_interpreter == "wsl":
            try:
                interpreter = resolve_interpreter("wsl", session.host_shell_distribution)
                terminate_wsl_process_group(interpreter, session.host_shell_process_group)
            except Exception as exc:
                shell_cleanup_verified = False
                InteractiveSessionStore._append_event(
                    session,
                    "cleanup_warning",
                    {"status": "unverified", "error_type": type(exc).__name__,
                     "message": "WSL Linux process-group cleanup could not be verified"},
                )
        job_cleanup_verified = session.job.terminate_and_verify()
        session.host_shell_cleanup_verified = shell_cleanup_verified and job_cleanup_verified
        if session.host_shell_receipt_path:
            try:
                from execution.host_shell_session import append_audit_event
                append_audit_event(session.host_shell_receipt_path, "process_tree_cleanup", {
                    "session_id": session.session_id,
                    "shell": session.host_shell_interpreter,
                    "process_group_id": session.host_shell_process_group,
                    "shell_cleanup_verified": shell_cleanup_verified,
                    "job_cleanup_verified": job_cleanup_verified,
                    "cleanup_verified": session.host_shell_cleanup_verified,
                })
            except Exception:
                session.host_shell_audit_failed = True
        return session.host_shell_cleanup_verified is True

    def close_all(self) -> dict[str, int]:
        with self._lock:
            sessions = list(self._sessions.values())

        closed = 0
        errors = 0
        for session in sessions:
            try:
                result = self._close_owned(session)
                if result["status"] == "closed":
                    closed += 1
            except Exception:
                errors += 1
        return {
            "sessions_seen": len(sessions),
            "sessions_closed": closed,
            "errors": errors,
        }


def confirmed_session_write_request(arguments: dict[str, Any]) -> dict[str, Any]:
    """Write confirmed stdin only when the session input policy requires approval."""

    if not isinstance(arguments, dict):
        raise TypeError("arguments must be an object")
    session_id = arguments.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        raise ValueError("confirmed session write requires session_id")
    input_text = arguments.get("input")
    input_base64 = arguments.get("input_base64")
    has_text = isinstance(input_text, str)
    has_base64 = isinstance(input_base64, str)
    if has_text == has_base64:
        raise ValueError("confirmed session write requires exactly one of input or input_base64")
    if has_base64:
        return SESSION_STORE.write_confirmed_base64(session_id, input_base64)
    return SESSION_STORE.write_confirmed(session_id, input_text)


def process_session_request(arguments: dict[str, Any]) -> dict[str, Any]:
    """Dispatch the stable runtime.process_session capability contract."""

    if not isinstance(arguments, dict):
        raise TypeError("arguments must be an object")
    action = arguments.get("action")

    if action == "open":
        program = arguments.get("program")
        if not isinstance(program, str) or not program:
            raise ValueError("open requires a non-empty program")
        return SESSION_STORE.open(
            program=program,
            args=arguments.get("args"),
            cwd=arguments.get("cwd", "."),
            env=arguments.get("env"),
            root=arguments.get("root", "workspace"),
            terminal_mode=arguments.get("terminal_mode", "pipe"),
            columns=arguments.get("columns", 120),
            rows=arguments.get("rows", 30),
        )

    session_id = arguments.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        raise ValueError(f"{action or 'session action'} requires session_id")

    if action == "write":
        input_text = arguments.get("input")
        input_base64 = arguments.get("input_base64")
        has_text = isinstance(input_text, str)
        has_base64 = isinstance(input_base64, str)
        if has_text == has_base64:
            raise ValueError("write requires exactly one of input or input_base64")
        if has_base64:
            return SESSION_STORE.write_base64(session_id, input_base64)
        return SESSION_STORE.write(session_id, input_text)

    if action == "close_stdin":
        return SESSION_STORE.close_stdin(session_id)

    if action == "read":
        return SESSION_STORE.read(
            session_id,
            cursor=arguments.get("cursor", 0),
            wait_seconds=arguments.get("wait_seconds", 0),
            max_output_bytes=arguments.get(
                "max_output_bytes",
                DEFAULT_READ_OUTPUT_BYTES,
            ),
            complete_events=arguments.get("complete_events", False),
        )

    if action == "resize":
        return SESSION_STORE.resize(
            session_id,
            columns=arguments.get("columns", 120),
            rows=arguments.get("rows", 30),
        )

    if action == "terminate":
        return SESSION_STORE.terminate(session_id)

    if action == "close":
        return SESSION_STORE.close(session_id)

    raise ValueError(
        "action must be one of: open, write, close_stdin, read, resize, terminate, close"
    )


SESSION_STORE = InteractiveSessionStore()
SESSION_MANAGER = SESSION_STORE

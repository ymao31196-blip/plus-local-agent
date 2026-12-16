"""Desktop Manager-owned supervisor for durable HTTP lifecycle requests."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time
from threading import Event, Lock, Thread, current_thread
from typing import Any, Callable

from desktop_runtime.config import atomic_write
from runtime.runtime_lifecycle_broker import SCHEMA_VERSION, _validate_request


HEARTBEAT_SECONDS = 1.0
POLL_SECONDS = 0.25
_REQUEST_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def _write_json(path: Path, value: dict[str, Any]) -> None:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    atomic_write(path, payload.encode("utf-8"))


def _failure_metadata(exc: Exception) -> dict[str, Any]:
    message = str(exc)
    return {
        "exception_type": type(exc).__name__,
        "message_sha256": hashlib.sha256(
            message.encode("utf-8", errors="replace")
        ).hexdigest(),
        "message_length": len(message),
    }


class DesktopLifecycleSupervisor:
    """Watch the Runtime's durable request queue and delegate exact restarts to Manager.

    The supervisor runs in the Desktop Manager process, which outlives the HTTP
    Runtime and owns its Popen handle. It never accepts an arbitrary PID to kill:
    the callback must match the request PID to the currently owned Runtime child.
    """

    def __init__(
        self,
        data_root: Path,
        restart_callback: Callable[
            [dict[str, Any], Callable[[], None]], dict[str, Any]
        ],
        idle_callback: Callable[[], None] | None = None,
    ) -> None:
        self.state_dir = Path(data_root).resolve() / "state" / "lifecycle"
        self.broker_status_path = self.state_dir / "broker_status.json"
        self.restart_callback = restart_callback
        self.idle_callback = idle_callback
        self._stop_event = Event()
        self._lock = Lock()
        self._thread: Thread | None = None
        self._current_request_id: str | None = None
        self._last_heartbeat = 0.0

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                if self._stop_event.is_set():
                    raise RuntimeError("Previous Desktop Lifecycle Supervisor is still stopping")
                return
            self._stop_event.clear()
            self._current_request_id = None
            self._last_heartbeat = 0.0
            self.state_dir.mkdir(parents=True, exist_ok=True)
            self._heartbeat(force=True)
            thread = Thread(
                target=self._run,
                name="PLA-Desktop-Lifecycle-Supervisor",
                daemon=True,
            )
            self._thread = thread
            thread.start()

    def stop(self) -> None:
        with self._lock:
            thread = self._thread
            self._stop_event.set()
        if thread is not None and thread is not current_thread():
            thread.join(timeout=45)
        with self._lock:
            if thread is None or not thread.is_alive():
                self._thread = None
                self._write_broker_status("stopped", None)

    def _write_broker_status(
        self,
        state: str,
        request_id: str | None,
    ) -> None:
        _write_json(
            self.broker_status_path,
            {
                "state": state,
                "pid": os.getpid(),
                "updated_at": _now(),
                "current_request_id": request_id,
            },
        )

    def _heartbeat(self, *, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_heartbeat >= HEARTBEAT_SECONDS:
            self._write_broker_status("running", self._current_request_id)
            self._last_heartbeat = now

    def _request_files(self) -> list[Path]:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        return sorted(
            self.state_dir.glob("*.request.json"),
            key=lambda path: path.stat().st_mtime,
        )

    def _process_one_request(self) -> bool:
        for request_path in self._request_files():
            request_id = request_path.name[: -len(".request.json")]
            if not _REQUEST_ID_PATTERN.fullmatch(request_id):
                continue

            status_path = self.state_dir / f"{request_id}.status.json"
            current_status = _read_json(status_path)
            if current_status is None or current_status.get("state") != "queued":
                continue

            try:
                request = _validate_request(
                    json.loads(request_path.read_text(encoding="utf-8"))
                )
                if request["request_id"] != request_id:
                    raise ValueError("Lifecycle request filename does not match request_id")

                running = {
                    "schema_version": SCHEMA_VERSION,
                    "request_id": request_id,
                    "kind": "restart_http",
                    "state": "running",
                    "created_at": request["created_at"],
                    "updated_at": _now(),
                    "expected_http_pid": request["expected_http_pid"],
                    "broker_pid": os.getpid(),
                }
                _write_json(status_path, running)
                self._current_request_id = request_id
                self._heartbeat(force=True)

                not_before = request["_not_before_dt"]
                while datetime.now(timezone.utc) < not_before:
                    if self._stop_event.wait(
                        min(0.1, max(0.0, (not_before - datetime.now(timezone.utc)).total_seconds()))
                    ):
                        raise RuntimeError(
                            "Desktop Lifecycle Supervisor stopped before request execution"
                        )
                    self._heartbeat()

                result = self.restart_callback(
                    request,
                    lambda: self._heartbeat(),
                )
                if not isinstance(result, dict):
                    raise RuntimeError("Desktop Manager returned an invalid restart result")

                _write_json(
                    status_path,
                    {
                        **running,
                        "state": "completed",
                        "updated_at": _now(),
                        "result": result,
                    },
                )
            except Exception as exc:
                _write_json(
                    status_path,
                    {
                        "schema_version": SCHEMA_VERSION,
                        "request_id": request_id,
                        "kind": "restart_http",
                        "state": "failed",
                        "updated_at": _now(),
                        "broker_pid": os.getpid(),
                        **_failure_metadata(exc),
                    },
                )
            finally:
                request_path.unlink(missing_ok=True)
                self._current_request_id = None
                self._heartbeat(force=True)
            return True
        return False

    def _run(self) -> None:
        try:
            while not self._stop_event.is_set():
                self._heartbeat()
                if self._process_one_request():
                    continue
                if self.idle_callback is not None and not self._stop_event.is_set():
                    self.idle_callback()
                self._stop_event.wait(POLL_SECONDS)
        finally:
            self._write_broker_status("stopped", None)

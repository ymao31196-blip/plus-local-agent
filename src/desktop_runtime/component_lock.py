"""Controller + worker ownership for managed Desktop component mutations.

The controller checks lifecycle under both locks, creates a one-time handoff,
then retains the control lock while the child takes its own worker lock.
A surviving worker excludes every managed lifecycle/controller operation even
if its launcher dies. A stale delayed worker cannot acquire an invalidated
ticket after another operation has acquired both locks.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
from threading import Lock

from desktop_runtime.config import atomic_write


class _FileLock:
    def __init__(self, path: Path):
        self.path = path
        self._file = None
        self._mutex = Lock()

    def acquire(self) -> None:
        with self._mutex:
            if self._file is not None:
                raise ValueError("Component installer ownership already acquired")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            stream = self.path.open("a+b")
            try:
                stream.seek(0, os.SEEK_END)
                if stream.tell() == 0:
                    stream.write(b"0")
                    stream.flush()
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                stream.close()
                raise ValueError(
                    "Another Desktop component installation or lifecycle operation is running"
                ) from exc
            self._file = stream

    def release(self) -> None:
        with self._mutex:
            stream = self._file
            self._file = None
            if stream is None:
                return
            try:
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            finally:
                stream.close()


class ComponentInstallLock:
    def __init__(self, private_data: Path):
        self.private_data = private_data.resolve()
        root = self.private_data / "components"
        self.path = root / "installer.lock"
        self._control = _FileLock(self.path)
        self._worker = _FileLock(root / "installer.worker.lock")
        self._ticket_path = root / "installer.handoff"
        self._prepared = False

    def acquire(self) -> None:
        self._control.acquire()
        try:
            self._worker.acquire()
            from desktop_runtime.installer_process_guard import require_previous_job_gone
            require_previous_job_gone(self.private_data)
            # Only invalidate tickets once both locks have been acquired. An
            # orphan worker may still be finishing, holding the worker lock.
            self._ticket_path.unlink(missing_ok=True)
            self._prepared = False
        except BaseException:
            self._worker.release()
            self._control.release()
            raise

    def prepare_worker(self) -> str:
        """Publish a single-use ticket and release only the worker lock."""
        if self._control._file is None or self._worker._file is None or self._prepared:
            raise ValueError("Installer controller must own both locks before handoff")
        ticket = secrets.token_hex(16)
        atomic_write(self._ticket_path, ticket.encode("ascii"))
        self._prepared = True
        self._worker.release()
        return ticket

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.release()

    def release(self) -> None:
        try:
            self._worker.release()
        finally:
            self._control.release()


@contextmanager
def component_worker(private_data: Path, ticket: str | None = None):
    """Hold mutation ownership until the installer/repository process exits.

    Direct CLI callers take both locks. A managed child may take only its own
    worker lock with the controller's still-valid, single-use handoff.
    """
    if ticket is None:
        with ComponentInstallLock(private_data):
            yield
        return
    if not re.fullmatch(r"[0-9a-f]{32}", ticket):
        raise ValueError("Invalid installer handoff")
    gate = ComponentInstallLock(private_data)
    gate._worker.acquire()
    try:
        path = gate._ticket_path
        if (path.is_symlink() or not path.is_file()
                or path.read_bytes() != ticket.encode("ascii")):
            raise ValueError("Installer handoff expired or already consumed; review again")
        path.unlink()
        yield
    finally:
        gate._worker.release()

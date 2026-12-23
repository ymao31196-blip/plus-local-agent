"""Crash-recovery evidence for managed artifact invocations.

A lease is held for the lifetime of an invocation. Recovery is explicit, and
only private store entries bearing a matching ownership marker are eligible.
No provider staging/share directories or user output paths are deleted here.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROOT = ".artifact_recovery"
MARKER = ".invocation-owner.json"
TOKEN = re.compile(r"^[A-Za-z0-9_-]{24}$")
ARTIFACT = re.compile(r"^[A-Za-z0-9_-]{32}$")
MAX_RECORDS = 100
MAX_IDS = 128


def ordinary(path: Path, *, directory=False) -> bool:
    try:
        st = path.lstat()
        if path.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400:
            return False
        return path.is_dir() if directory else path.is_file()
    except OSError:
        return False


def atomic_json(path: Path, data: dict) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                         dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(data, handle, sort_keys=True, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def read_json(path: Path) -> dict:
    if not ordinary(path) or path.stat().st_size > 65536:
        raise ValueError("Invalid recovery record")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Invalid recovery record")
    return value


def _lock(handle) -> None:
    handle.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


# Serializes cooperating metadata publication (including parent validation)
# against GC/revoke. A nonblocking lease avoids stalled tool requests.
_store_guard = threading.RLock()
_store_owners: dict[str, int] = {}


class ArtifactStoreBusy(RuntimeError):
    pass


@contextmanager
def store_mutation_lease(workspace: Path, *, create: bool = True):
    workspace = workspace.resolve()
    if create:
        workspace.mkdir(parents=True, exist_ok=True)
    path = workspace / ".artifact_store.lock"
    key = os.path.normcase(str(path))
    owner = threading.get_ident()
    with _store_guard:
        held = _store_owners.get(key)
        if held is not None and held != owner:
            raise ArtifactStoreBusy("Artifact store busy; no store mutation started")
        nested = held == owner
        if not nested:
            _store_owners[key] = owner
    if nested:
        yield
        return
    handle = None
    try:
        if (path.exists() or path.is_symlink()) and not ordinary(path):
            raise ValueError("Unsafe artifact store lease file")
        # Read-only receipt observation may use the existing lock but must
        # never create a workspace, lock file or store.
        handle = path.open("a+b" if create else "r+b")
        if os.fstat(handle.fileno()).st_size == 0:
            if not create:
                raise ValueError("Artifact store lease is empty")
            handle.write(b"1")
            handle.flush()
        try:
            _lock(handle)
        except OSError as exc:
            raise ArtifactStoreBusy("Artifact store busy or lease unavailable; no store mutation started") from exc
        yield
    finally:
        try:
            if handle is not None:
                handle.close()
        finally:
            with _store_guard:
                _store_owners.pop(key, None)


class InvocationJournal:
    def __init__(self, workspace: Path, token: str):
        if not TOKEN.fullmatch(token):
            raise ValueError("Invalid invocation token")
        root = workspace / ROOT
        root.mkdir(exist_ok=True)
        if not ordinary(root, directory=True):
            raise ValueError("Unsafe artifact recovery root")
        self.directory = root / token
        self.directory.mkdir(exist_ok=False)
        self.record = {"version": 1, "invocation_id": token,
                       "nonce": secrets.token_hex(32), "phase": "active", "artifact_ids": []}
        self.lease = (self.directory / "lease").open("x+b")
        try:
            self.lease.write(b"1")
            self.lease.flush()
            os.fsync(self.lease.fileno())
            _lock(self.lease)
            self.save()
        except BaseException:
            self.lease.close()
            raise

    def save(self) -> None:
        atomic_json(self.directory / "record.json", self.record)

    def reserve(self, artifact_id: str) -> None:
        if not ARTIFACT.fullmatch(artifact_id) or len(self.record["artifact_ids"]) >= MAX_IDS:
            raise ValueError("Invalid or excessive artifact reservation")
        self.record["artifact_ids"].append(artifact_id)
        self.save()  # before allocation

    def claim(self, artifact_dir: Path, artifact_id: str) -> None:
        atomic_json(artifact_dir / MARKER, {"invocation_id": self.record["invocation_id"],
                    "nonce": self.record["nonce"], "artifact_id": artifact_id})

    def phase(self, value: str) -> None:
        self.record["phase"] = value
        self.save()

    def release(self, *, discard=False) -> None:
        if not self.lease.closed:
            self.lease.close()
        if discard:
            try:
                shutil.rmtree(self.directory)
            except OSError:
                pass  # committed/aborted record is harmless, visible on inspection


def _valid_record(record: dict, token: str) -> bool:
    ids = record.get("artifact_ids")
    return (
        record.get("version") == 1 and record.get("invocation_id") == token
        and isinstance(record.get("nonce"), str) and re.fullmatch(r"[0-9a-f]{64}", record["nonce"])
        and record.get("phase") in {"active", "committed", "rollback_pending", "aborted"}
        and isinstance(ids, list) and len(ids) <= MAX_IDS
        and all(isinstance(item, str) and ARTIFACT.fullmatch(item) for item in ids)
        and len(set(ids)) == len(ids)
    )


def inspect_recovery(workspace: Path, store: Path, *, dry_run: bool,
                     recover_interrupted: bool, protected: set[str],
                     delete_target=None) -> dict[str, Any]:
    root = workspace / ROOT
    if not ordinary(root, directory=True) or not ordinary(store, directory=True):
        return {"records": [], "removed_count": 0, "truncated": False}
    rows = []
    removed = 0
    truncated = False
    # No trusting directory age/PID. A lock failure means active or unknown.
    for scanned, directory in enumerate(root.iterdir()):
        if scanned >= 4096 or len(rows) >= MAX_RECORDS:
            truncated = True
            break
        if not TOKEN.fullmatch(directory.name) or not ordinary(directory, directory=True):
            continue
        token = directory.name
        row = {"invocation_id": token, "status": "unknown", "artifacts": [],
               "staging_present": (workspace / ".capability_io" / token).exists()}
        rows.append(row)
        lease_path = directory / "lease"
        if not ordinary(lease_path):
            row["status"] = "invalid_lease"
            continue
        try:
            lease = lease_path.open("r+b")
        except OSError:
            row["status"] = "lease_unavailable"
            continue
        with lease:
            try:
                _lock(lease)
            except OSError:
                row["status"] = "active_or_locked"
                continue
            try:
                record = read_json(directory / "record.json")
                if not _valid_record(record, token):
                    raise ValueError("Invalid record")
            except (OSError, ValueError, TypeError):
                row["status"] = "invalid_record"
                continue
            phase = record["phase"]
            row["status"] = phase if phase in {"committed", "aborted"} else "interrupted"
            for artifact_id in record["artifact_ids"]:
                target = store / artifact_id
                entry = {"artifact_id": artifact_id, "status": "unverified"}
                row["artifacts"].append(entry)
                if not target.exists() and not target.is_symlink():
                    entry["status"] = "absent"
                    continue
                if not ordinary(target, directory=True):
                    continue
                try:
                    marker = read_json(target / MARKER)
                    if marker != {"invocation_id": token, "nonce": record["nonce"], "artifact_id": artifact_id}:
                        continue
                except (OSError, ValueError, TypeError):
                    continue
                if phase in {"committed", "aborted"}:
                    entry["status"] = "preserved"
                elif artifact_id in protected:
                    entry["status"] = "protected_descendant"
                else:
                    entry["status"] = "recoverable"
                    if recover_interrupted and not dry_run:
                        try:
                            if delete_target is None:
                                shutil.rmtree(target)
                            else:
                                delete_target(target)
                        except OSError:
                            entry["status"] = "cleanup_failed"
                        else:
                            entry["status"] = "removed"
                            removed += 1
    return {"records": rows, "removed_count": removed, "truncated": truncated}

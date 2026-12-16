"""Read-only inspection of interrupted Office batch outputs.

Records are confined to batch-owned sibling staging directories. No recovery
path deletes/replaces a final user file.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path


def ordinary(path, *, directory=False):
    try:
        st = path.lstat()
        return (not path.is_symlink() and not (getattr(st, "st_file_attributes", 0) & 0x400)
                and (path.is_dir() if directory else path.is_file()))
    except OSError:
        return False


def lock(handle):
    handle.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def create_lease(directory):
    handle = (directory / "lease").open("x+b")
    try:
        handle.write(b"1")
        handle.flush()
        os.fsync(handle.fileno())
        lock(handle)
        return handle
    except BaseException:
        handle.close()
        raise


def save(directory, record):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False, dir=directory) as handle:
            temporary = Path(handle.name)
            json.dump(record, handle, sort_keys=True, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, directory / "batch.json")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _plain(name):
    return isinstance(name, str) and bool(name) and name not in {".", ".."} and Path(name).name == name and not any(ch in name for ch in "/\\:")


def _sha(path):
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            total += len(chunk)
            if total > 64*1024*1024:
                raise ValueError("Recovery file exceeds digest limit")
            digest.update(chunk)
    return digest.hexdigest()


def inspect(directory: Path) -> dict:
    if not ordinary(directory, directory=True):
        raise ValueError("Recovery directory must be ordinary")
    rows = []
    truncated = False
    hash_budget = 128*1024*1024
    # Bound even the scan of an unrelated large directory.
    for count, stage in enumerate(directory.iterdir()):
        if count >= 4096 or len(rows) >= 32:
            truncated = True
            break
        if not stage.name.startswith(".pla-office-batch-") or not ordinary(stage, directory=True):
            continue
        row = {"staging_directory": stage.name, "status": "unknown", "outputs": []}
        rows.append(row)
        if not ordinary(stage / "lease"):
            row["status"] = "invalid_lease"
            continue
        try:
            lease = (stage / "lease").open("r+b")
        except OSError:
            row["status"] = "lease_unavailable"
            continue
        with lease:
            try:
                lock(lease)
            except OSError:
                row["status"] = "active_or_locked"
                continue
            try:
                path = stage / "batch.json"
                if not ordinary(path) or path.stat().st_size > 128 * 1024:
                    raise ValueError("Invalid record")
                record = json.loads(path.read_text(encoding="utf-8"))
                entries = record["entries"]
                if (record["version"] != 1 or not re.fullmatch(r"[0-9a-f]{32}", record["batch_id"])
                        or record["phase"] not in {"staging", "prepared", "committed", "rollback_incomplete", "rolled_back"}
                        or not isinstance(entries, list) or len(entries) > 128
                        or any(not _plain(e["target"]) or not _plain(e["staged"])
                               or e["staged"] in {"batch.json", "lease"} for e in entries)):
                    raise ValueError("Invalid record")
                row["batch_id"] = record["batch_id"]
                row["status"] = record["phase"]
                row["group_size"] = record.get("group_size")
                for entry in entries:
                    target, staged = directory / entry["target"], stage / entry["staged"]
                    output = {"target": entry["target"], "status": "unverified"}
                    row["outputs"].append(output)
                    if not target.exists() and not target.is_symlink():
                        output["status"] = "absent"
                        continue
                    digest = entry.get("sha256")
                    if ordinary(target) and target.stat().st_size > hash_budget:
                        output["status"] = "hash_budget_exhausted"
                        continue
                    if ordinary(target):
                        hash_budget -= target.stat().st_size
                    if (ordinary(target) and ordinary(staged) and isinstance(digest, str)
                            and re.fullmatch(r"[0-9a-f]{64}", digest)
                            and target.samefile(staged) and target.stat().st_size <= 64*1024*1024
                            and _sha(target) == digest):
                        output["status"] = "owned_matching"
                    else:
                        output["status"] = "changed_or_foreign"
            except (OSError, ValueError, TypeError, KeyError):
                row["status"] = "invalid_record"
    return {"records": rows, "truncated": truncated, "read_only": True}

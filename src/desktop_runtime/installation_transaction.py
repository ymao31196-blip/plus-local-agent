"""Recoverable component group transactions using private same-volume renames.

Old environments are never executed from a relocated path. Fresh installs run
at the final paths while the old directories and receipts remain recoverable.
The journal is published before any rename and committed only after every
reviewed artifact and receipt exists. Only fixed managed paths are recoverable.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import time
from uuid import uuid4

from desktop_runtime.config import atomic_write
from provider.source_provider_setup import _recover_pending_promotion, _remove_private_checkout

_ID = re.compile(r"[a-z0-9][a-z0-9_-]*")
OFFICE_FAMILY = frozenset({"office", "office-enhancement", "wps-office"})


def _members(owner):
    if not isinstance(owner, str) or not _ID.fullmatch(owner) or owner == "browser":
        raise ValueError("Invalid install transaction owner")
    return OFFICE_FAMILY if owner == "office" else {owner}


def _checked(path: Path, kind: str) -> Path:
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("Unsafe install transaction path: " + str(path))
    if path.exists() and not (path.is_file() if kind == "receipt" else path.is_dir()):
        raise ValueError("Unexpected install transaction path type: " + str(path))
    return path


def _folder(root):
    return _checked(root.resolve() / ".install-transactions", "directory")


def journal_path(root, owner):
    _members(owner)
    return _checked(_folder(root) / (owner + ".json"), "receipt")


def pending_transactions(root, owners):
    # Detection is deliberately read-only; invalid markers must block use.
    pending = []
    for owner in sorted(set(owners) - {"browser"}):
        _members(owner)
        path = _folder(root) / (owner + ".json")
        if path.exists() or path.is_symlink():
            pending.append(owner)
    return pending


def reviewed_artifacts(plan):
    """Only paths actually written by the reviewed managed install."""
    result = []
    def collect(item):
        provider = item["provider_id"]
        names = {spec["name"] for spec in item["specs"]}
        if names & {provider + ".txt", provider + ".npm.txt"}:
            result.append(("environment", provider))
        if provider + ".source.json" in names:
            result.append(("source", provider))
        result.append(("receipt", provider))
        for child in item["dependencies"]:
            collect(child)
    collect(plan)
    return sorted(set(result))


def _target(root, kind, provider):
    if kind == "environment":
        return _checked(root / ".provider_envs" / provider, kind)
    if kind == "source":
        return _checked(root / ".provider_sources" / provider, kind)
    if kind == "receipt":
        return _checked(root / "receipts" / (provider + ".json"), kind)
    raise ValueError("Unknown installation artifact kind")


def _validate(root, owner, record):
    required = {"version", "owner", "transaction_id", "phase", "artifacts"}
    if not isinstance(record, dict) or set(record) != required or record["version"] != 1:
        raise ValueError("Invalid installation transaction journal")
    if record["owner"] != owner or not isinstance(record["transaction_id"], str) or not re.fullmatch(
            r"[0-9a-f]{32}", record["transaction_id"]):
        raise ValueError("Invalid installation transaction identity")
    if record["phase"] not in {"preparing", "installing", "rolling_back", "committed"}:
        raise ValueError("Invalid installation transaction phase")
    rows = record["artifacts"]
    if not isinstance(rows, list) or not rows or len(rows) > 9:
        raise ValueError("Invalid installation artifact inventory")
    members = _members(owner)
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"kind", "provider", "had_previous"}
                or row["kind"] not in {"environment", "source", "receipt"}
                or row["provider"] not in members or type(row["had_previous"]) is not bool):
            raise ValueError("Invalid installation artifact")
        key = (row["kind"], row["provider"])
        if key in seen:
            raise ValueError("Duplicate installation artifact")
        seen.add(key)
        _target(root, *key)
    if {provider for kind, provider in seen if kind == "receipt"} != members:
        raise ValueError("Incomplete installation receipt inventory")
    if {provider for kind, provider in seen if kind != "receipt"} != members:
        raise ValueError("Incomplete installation environment inventory")
    return _checked(_folder(root) / (owner + "-" + record["transaction_id"]), "directory")


def _paths(root, workspace, record):
    result = []
    for index, row in enumerate(record["artifacts"]):
        kind = row["kind"]
        result.append((row, _target(root, kind, row["provider"]),
            _checked(workspace / "before" / str(index), kind),
            _checked(workspace / "discard" / str(index), kind)))
    return result


def _write(path, record):
    atomic_write(path, json.dumps(record, sort_keys=True).encode())


def _cleanup_marker(workspace):
    return _checked(workspace.with_name(workspace.name + ".cleanup.json"), "receipt")


def _finish(path, workspace):
    # Publication precedes journal removal. Even if the worker exits during
    # backup cleanup, a later installer can identify disposable owned data.
    marker = _cleanup_marker(workspace)
    owner = path.stem
    transaction_id = workspace.name.rsplit("-", 1)[1]
    _write(marker, {"version": 1, "owner": owner, "transaction_id": transaction_id})
    path.unlink()
    if workspace.is_dir():
        _remove_private_checkout(workspace)
    if not workspace.exists():
        marker.unlink(missing_ok=True)


def cleanup_completed_workspaces(root, *, min_age_seconds=86400, now=None):
    """Retry only explicitly finalized cleanup, under exclusive worker ownership.

    Unjournaled stages, pending transaction backups, unfamiliar names, and
    redirected paths are never deleted by this conservative sweep.
    """
    folder = _folder(root)
    if not folder.is_dir():
        return 0
    now = time.time() if now is None else now
    removed = 0
    for marker in folder.glob("*.cleanup.json"):
        try:
            _checked(marker, "receipt")
            if now - marker.stat().st_mtime < min_age_seconds:
                continue
            record = json.loads(marker.read_text(encoding="utf-8"))
            if set(record) != {"version", "owner", "transaction_id"} or record["version"] != 1:
                continue
            owner, txid = record["owner"], record["transaction_id"]
            _members(owner)
            if not isinstance(txid, str) or not re.fullmatch(r"[0-9a-f]{32}", txid):
                continue
            workspace = _checked(folder / (owner + "-" + txid), "directory")
            if marker != _cleanup_marker(workspace):
                continue
            active = folder / (owner + ".json")
            if active.exists() or active.is_symlink():
                continue
            if workspace.is_dir():
                _remove_private_checkout(workspace)
            if not workspace.exists():
                marker.unlink()
                removed += 1
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            # A malformed/locked artifact cannot authorize deletion.
            continue
    return removed


def recover_transaction(root: Path, owner: str):
    """Idempotently recover one managed transaction or fail closed."""
    root = root.resolve()
    path = journal_path(root, owner)
    if not path.exists():
        return
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        workspace = _validate(root, owner, record)
        paths = _paths(root, workspace, record)
        phase = record["phase"]
        if not workspace.is_dir():
            raise ValueError("Installation backup workspace is missing")
        if phase == "committed":
            if any(not target.exists() for _, target, _, _ in paths):
                raise ValueError("Committed installation artifact is missing")
            _finish(path, workspace)
            return
        # The nested source transaction is scoped to the NEW installation.
        # Resolve it before restoring any prior group artifacts.
        for row, target, _, _ in paths:
            if row["kind"] == "source":
                _recover_pending_promotion(target)
        # Validate the entire recoverable inventory before any rollback mutation.
        for row, target, backup, discarded in paths:
            had = row["had_previous"]
            if phase == "preparing":
                if discarded.exists() or (had and target.exists() == backup.exists()) or (
                        not had and (target.exists() or backup.exists())):
                    raise ValueError("Ambiguous interrupted installation preparation")
            elif phase == "installing":
                if discarded.exists() or backup.exists() != had:
                    raise ValueError("Installation backup inventory is incomplete")
            elif (not had and backup.exists()) or (had and not backup.exists() and not target.exists()):
                raise ValueError("Cannot prove recoverable previous installation")
            if backup.exists() and target.exists() and discarded.exists():
                raise ValueError("Ambiguous installation recovery target")
        if phase != "rolling_back":
            record["phase"] = "rolling_back"
            _write(path, record)
        # Once rolling_back is durable, missing backup + present prior target
        # means that artifact has already been restored by this recovery.
        for row, target, backup, discarded in reversed(paths):
            if row["had_previous"] and not backup.exists():
                continue
            if target.exists():
                if discarded.exists():
                    raise ValueError("Discarded installation artifact already exists")
                discarded.parent.mkdir(parents=True, exist_ok=True)
                os.replace(target, discarded)
            if backup.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(backup, target)
        _finish(path, workspace)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        raise RuntimeError(f"Interrupted component group installation needs recovery: {path}") from exc


class InstallationTransaction:
    def __init__(self, root: Path, plan: dict):
        self.root = root.resolve()
        self.owner = plan["provider_id"]
        self.path = journal_path(self.root, self.owner)
        self.record = {"version": 1, "owner": self.owner,
            "transaction_id": uuid4().hex, "phase": "preparing", "artifacts": []}
        for kind, provider in reviewed_artifacts(plan):
            target = _target(self.root, kind, provider)
            if kind == "source":
                _recover_pending_promotion(target)
            self.record["artifacts"].append(
                {"kind": kind, "provider": provider, "had_previous": target.exists()})
        self.workspace = _validate(self.root, self.owner, self.record)

    def __enter__(self):
        if self.path.exists():
            raise RuntimeError("Installation recovery must complete before a new transaction")
        self.workspace.mkdir(parents=True)
        (self.workspace / "before").mkdir()
        (self.workspace / "discard").mkdir()
        try:
            _write(self.path, self.record)
            for row, target, backup, _ in _paths(self.root, self.workspace, self.record):
                if row["had_previous"]:
                    os.replace(target, backup)
            self.record["phase"] = "installing"
            _write(self.path, self.record)
            return self
        except BaseException:
            if self.path.exists():
                recover_transaction(self.root, self.owner)
            raise

    def commit(self):
        if self.record["phase"] != "installing":
            raise RuntimeError("Installation transaction is not ready to commit")
        if any(not target.exists() for _, target, _, _ in _paths(self.root, self.workspace, self.record)):
            raise RuntimeError("Installation did not produce every reviewed artifact")
        self.record["phase"] = "committed"
        _write(self.path, self.record)
        _finish(self.path, self.workspace)

    def __exit__(self, exc_type, exc_value, traceback):
        if self.path.exists():
            recover_transaction(self.root, self.owner)

"""Durable staged-file publication evidence and read-only destination observation."""
from __future__ import annotations

from runtime.windows_file_identity import handle_stat

import hashlib
import json
import os
import stat
from pathlib import Path

from runtime.runtime_context import CURRENT

PHASES = ("preflight", "staged", "dispatch", "published", "verified")


def initialize(db):
    db.execute("CREATE TABLE IF NOT EXISTS task_file_publication_phases (task_id TEXT NOT NULL, phase TEXT NOT NULL, created_at TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(task_id,phase))")


def record(db, task_id, data, now):
    phase = data["phase"]
    previous = {r[0] for r in db.execute("SELECT phase FROM task_file_publication_phases WHERE task_id=?", (task_id,))}
    if phase not in PHASES or previous != set(PHASES[:PHASES.index(phase)]):
        raise ValueError("Invalid file publication phase")
    db.execute("INSERT INTO task_file_publication_phases VALUES (?,?,?,?)",
               (task_id, phase, now, json.dumps(data, sort_keys=True)))


def inspect(db, task_id):
    phases = {r[0]: {**json.loads(r[2]), "recorded_at": r[1]} for r in
              db.execute("SELECT phase,created_at,data FROM task_file_publication_phases WHERE task_id=?", (task_id,))}
    state = ("destination_verified" if "verified" in phases else
             "publication_returned_unverified" if "published" in phases else
             "dispatch_uncertain" if "dispatch" in phases else "not_dispatched")
    return {"state": state, "phases": [phases[p] for p in PHASES if p in phases],
            "retry_safe": False, "message": "Historical evidence only; do not replay publication."}


def _fingerprint(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _ordinary(st, mode):
    return mode(st.st_mode) and not getattr(st, "st_file_attributes", 0) & 0x400


def _file_snapshot_stat(path, before):
    """Validate an ordinary pathname against a fresh handle on Windows.

    Compare stable path identity around opening; use full fstat change times
    for all before/during/after content checks (including same-size rewrites).
    """
    if not _ordinary(before, stat.S_ISREG):
        raise ValueError("Destination is not an ordinary file")
    if os.name != "nt":
        return before

    def path_identity(st):
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns,
                getattr(st, "st_birthtime_ns", None))

    with path.open("rb") as handle:
        actual = handle_stat(handle)
        after = path.lstat()
        if (not _ordinary(actual, stat.S_ISREG) or not _ordinary(after, stat.S_ISREG)
                or path_identity(before) != path_identity(actual)
                or path_identity(after) != path_identity(actual)):
            raise RuntimeError("Destination changed while opening")
        return actual


def file_evidence(path: Path):
    """Fail closed on non-ordinary files, changing reads or inaccessible paths."""
    try:
        before = path.lstat()
    except FileNotFoundError:
        return None
    before = _file_snapshot_stat(path, before)
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as handle:
        opened = handle_stat(handle)
        if not _ordinary(opened, stat.S_ISREG) or _fingerprint(opened) != _fingerprint(before):
            raise RuntimeError("Destination changed while opening")
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            context = CURRENT.get()
            if context is not None:
                context.check()
            digest.update(chunk)
            total += len(chunk)
        observed = handle_stat(handle)
        if not _ordinary(observed, stat.S_ISREG) or _fingerprint(observed) != _fingerprint(before):
            raise RuntimeError("Destination changed while reading")
    after = _file_snapshot_stat(path, path.lstat())
    if (not _ordinary(after, stat.S_ISREG) or _fingerprint(after) != _fingerprint(before)
            or total != before.st_size):
        raise RuntimeError("Destination changed during observation")
    return {"sha256": digest.hexdigest(), "size": total}


def _hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True).encode("ascii")).hexdigest()


def _resolved(root, path, access):
    from tooling import local_tools
    resolved = local_tools.root_policy(root).resolve(root, path, access)
    base = resolved.root.path.resolve(strict=True)
    st = base.lstat()
    if not _ordinary(st, stat.S_ISDIR) or resolved.relative == ".":
        raise ValueError("Invalid publication destination root")
    identity = _hash([os.path.normcase(str(base)), st.st_dev, st.st_ino])
    target_identity = _hash(os.path.normcase(str(resolved.target)))
    return resolved, identity, target_identity


class FilePublicationReceipt:
    """Explicitly supplied only by the specialized broker path."""
    def __init__(self, operation, root, supplied, target):
        self.context = CURRENT.get()
        if self.context is None:
            raise RuntimeError("File publication receipt context missing")
        resolved, self.root_identity, self.target_identity = _resolved(root, supplied, "write")
        if resolved.target != target:
            raise RuntimeError("File publication destination changed")
        self.root, self.supplied, self.target = resolved.root.name, supplied, target
        self.operation = operation
        self.original = file_evidence(target)
        self.stage_evidence = None
        self.phase("preflight", operation=operation, root=self.root, relative=resolved.relative,
                   root_identity=self.root_identity, target_identity=self.target_identity, original=self.original)

    def phase(self, phase, **data):
        self.context.observer("file_publication_checkpoint", {"phase": phase, **data})

    def _resolve_again(self):
        resolved, identity, target_identity = _resolved(self.root, self.supplied, "write")
        if resolved.target != self.target or identity != self.root_identity or target_identity != self.target_identity:
            raise RuntimeError("File publication destination identity changed")
        if self.operation == "http_download":
            from tooling.file_operations import _resolve
            if _resolve(self.supplied, self.root, "write") != self.target:
                raise RuntimeError("Download destination changed")

    def staged(self, temporary, digest, size):
        self.context.check()
        evidence = {"sha256": digest, "size": size}
        if file_evidence(temporary) != evidence:
            raise RuntimeError("Staged file does not match expected contents")
        self.stage_evidence = evidence
        self.temporary = temporary
        self.phase("staged", expected=evidence)

    def check_original(self):
        self.context.check()
        self._resolve_again()
        if file_evidence(self.target) != self.original:
            raise RuntimeError("Destination changed before publication")

    def dispatch(self):
        self.check_original()
        self.phase("dispatch")
        if file_evidence(self.temporary) != self.stage_evidence:
            raise RuntimeError("Staged file changed before publication")
        self.check_original()

    def published(self):
        self.phase("published")
        self._resolve_again()
        observed = file_evidence(self.target)
        if observed != self.stage_evidence:
            raise RuntimeError("Destination postcondition not confirmed; do not replay")
        self._resolve_again()
        self.phase("verified", observed=observed)


def observe(phases):
    """Only the original retained relative locator; current read permission required."""
    preflight = phases[0]
    expected = next((p["expected"] for p in phases if p["phase"] == "staged"), None)
    try:
        resolved, identity, target_identity = _resolved(preflight["root"], preflight["relative"], "read")
        if identity != preflight["root_identity"] or target_identity != preflight["target_identity"]:
            raise ValueError("Original destination changed")
        current = file_evidence(resolved.target)
        _, after_root, after_target = _resolved(preflight["root"], preflight["relative"], "read")
        if (after_root, after_target) != (identity, target_identity):
            raise ValueError("Destination changed during observation")
        return {"status": "completed", "observed": current,
                "matches_original": current == preflight["original"],
                "matches_target": current == expected if expected is not None else None,
                "retry_safe": False, "message": "Current bytes only; matching state does not establish attribution."}
    except Exception:
        return {"status": "blocked", "reason": "destination_unavailable_or_changed",
                "retry_safe": False, "message": "Could not safely observe the original authorized destination."}

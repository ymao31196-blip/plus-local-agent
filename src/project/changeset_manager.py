"""Transactional multi-file changesets with best-effort rollback, not OS atomicity."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import tempfile
from typing_extensions import NotRequired, TypedDict

from tooling import local_tools as local
from tooling.text_encoding import decode_source, encode_source
from runtime.runtime_context import checkpoint, observe

MAX_FILES = 32
MAX_TOTAL_PATCH = 1_000_000
MAX_TOTAL_BYTES = 16_000_000
MAX_TOTAL_OUTPUT_BYTES = MAX_TOTAL_BYTES + 4 * MAX_TOTAL_PATCH


class TextEdit(TypedDict):
    old: str
    new: str
    expected_matches: NotRequired[int]


class ChangeRequest(TypedDict):
    path: str
    expected_sha256: str | None
    patch: NotRequired[str]
    edits: NotRequired[list[TextEdit]]
    operation: NotRequired[str]
    content: NotRequired[str]
    encoding: NotRequired[str]


@dataclass
class Candidate:
    root: str
    path: str
    target: Path
    original: bytes | None
    updated: bytes | None
    before: str | None
    after: str | None
    stage: Path | None = None
    backup: Path | None = None


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _stage(target: Path, raw: bytes) -> Path:
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".changeset-", suffix=".tmp", delete=False) as handle:
            name = Path(handle.name)
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        return name
    except Exception:
        if name:
            name.unlink(missing_ok=True)
        raise


def _check(candidate: Candidate, expected: str | None) -> None:
    if local.safe_path(candidate.path, candidate.root, "write") != candidate.target:
        raise local.FileChangedSinceRead(f"Resolved path changed: {candidate.path}")
    if expected is None:
        if candidate.target.exists() or candidate.target.is_symlink():
            raise local.FileChangedSinceRead(f"Expected absent path: {candidate.path}")
    else:
        local._validate_expected_sha256(candidate.target, expected, candidate.root)


def apply_changeset(
    changes: list[ChangeRequest], root: str = "workspace", *, _snapshot_bytes=None, _snapshot_admission=None,
) -> dict:
    # _snapshot_bytes is an internal, host-owned map passed only by the verified
    # project publication path. Public MCP changeset schemas remain text-only.
    candidates: list[Candidate] = []
    applied: list[Candidate] = []
    restored: list[str] = []
    rollback_errors: list[dict] = []
    cleanup_errors: list[dict] = []
    created_dirs: list[Path] = []
    phase = "preflight"
    path = None
    result = {"status": "error", "files_requested": len(changes) if isinstance(changes, list) else 0,
              "files_applied": 0, "rolled_back": False, "rollback_attempted": False,
              "restored_paths": restored, "rollback_errors": rollback_errors,
              "cleanup_errors": cleanup_errors, "recovery_files": [], "results": []}
    with local.WORKSPACE_MUTATION_LOCK:
        try:
            checkpoint()
            if _snapshot_admission is not None:
                _snapshot_admission()
            observe("changeset_preflight")
            if not isinstance(changes, list) or not 1 <= len(changes) <= MAX_FILES:
                raise ValueError(f"changes must contain 1–{MAX_FILES} files")
            total_patch = 0
            total_bytes = 0
            total_output_bytes = 0
            seen = set()
            identities = set()
            for change in changes:
                if not isinstance(change, dict):
                    raise ValueError("Each change must be an object")
                operation = change.get("operation", "modify")
                expected_fields = ({"path", "expected_sha256", "operation", "content"} if operation == "create"
                                   else {"path", "expected_sha256", "operation"} if operation == "delete"
                                   else None)
                if _snapshot_bytes is not None:
                    if operation not in {"create", "delete", "modify"} or set(change) != {"path", "expected_sha256", "operation"}:
                        raise ValueError("Invalid internal snapshot changeset")
                    if operation != "delete" and not isinstance(_snapshot_bytes.get(change["path"]), bytes):
                        raise ValueError("Snapshot bytes missing")
                elif (operation not in {"create", "delete", "modify"} or
                        (operation == "modify" and set(change) - {"encoding"} not in ({"path", "patch", "expected_sha256"}, {"path", "edits", "expected_sha256"})) or
                        (expected_fields is not None and set(change) - {"encoding"} != expected_fields)):
                    raise ValueError("Use exactly patch/edits for existing files, operation=create with content and null hash, or operation=delete with existing hash")
                path = change["path"]
                target = local.safe_path(path, root, "write")
                if target in seen:
                    raise ValueError(f"Duplicate target path: {path}")
                seen.add(target)
                expected = change["expected_sha256"]
                if operation == "create":
                    if expected is not None or (_snapshot_bytes is None and (not isinstance(change["content"], str) or "\x00" in change["content"])):
                        raise ValueError("Creation requires expected_sha256=null and text content")
                    if target.exists() or target.is_symlink():
                        raise local.FileChangedSinceRead(f"Expected absent path: {path}")
                    if not target.parent.is_dir() and _snapshot_bytes is None:
                        raise ValueError(f"Parent directory must already exist: {path}")
                    total_patch += len(change["content"]) if _snapshot_bytes is None else 0
                    if total_patch > MAX_TOTAL_PATCH:
                        raise ValueError("Total modification size exceeds 1,000,000 characters")
                    updated = encode_source(change["content"], change.get("encoding", "auto")) if _snapshot_bytes is None else _snapshot_bytes[path]
                    total_output_bytes += len(updated)
                    if total_output_bytes > MAX_TOTAL_OUTPUT_BYTES:
                        raise ValueError("Total edited output exceeds size limit")
                    candidates.append(Candidate(root, path, target, None, updated, None, _sha(updated)))
                    continue
                if not target.is_file():
                    raise ValueError(f"Existing file required: {path}")
                stat = target.stat()
                identity = (stat.st_dev, stat.st_ino)
                if stat.st_ino and identity in identities:
                    raise ValueError(f"Duplicate file identity: {path}")
                identities.add(identity)
                if not isinstance(expected, str) or not local.SHA256_PATTERN.fullmatch(expected):
                    raise ValueError("expected_sha256 is required and must be 64 hexadecimal characters")
                if "patch" in change:
                    if not isinstance(change["patch"], str):
                        raise ValueError("patch must be a string")
                    total_patch += len(change["patch"])
                elif operation == "modify" and _snapshot_bytes is None:
                    total_patch += local._structured_edit_size(change["edits"])
                if total_patch > MAX_TOTAL_PATCH:
                    raise ValueError("Total modification size exceeds 1,000,000 characters")
                if total_bytes + target.stat().st_size > MAX_TOTAL_BYTES:
                    raise ValueError("Total source size exceeds 16,000,000 bytes")
                # Bound reads even when an external writer grows a file after stat.
                with target.open("rb") as handle:
                    original = handle.read(MAX_TOTAL_BYTES + 1)
                total_bytes += len(original)
                if total_bytes > MAX_TOTAL_BYTES:
                    raise ValueError("Source file exceeds size limit")
                before = _sha(original)
                if before != expected.lower():
                    raise local.FileChangedSinceRead(f"File hash precondition failed for {path}")
                if _snapshot_bytes is not None:
                    updated = None if operation == "delete" else _snapshot_bytes[path]
                    total_output_bytes += len(updated) if updated is not None else 0
                    if total_output_bytes > MAX_TOTAL_OUTPUT_BYTES:
                        raise ValueError("Total snapshot output exceeds size limit")
                    candidates.append(Candidate(root, path, target, original, updated, before,
                                                None if updated is None else _sha(updated)))
                    continue
                text, encoding, bom = decode_source(original, change.get("encoding", "auto"))
                if operation == "delete":
                    if "\x00" in text:
                        raise ValueError("Changeset deletion requires a text file")
                    candidates.append(Candidate(root, path, target, original, None, before, None))
                    continue
                updated = encode_source((
                    local._apply_structured_edits(text, change["edits"]) if "edits" in change
                    else local._apply_unified_hunks(text, change["patch"], local._relative_path(target, root))
                ), encoding, bom)
                total_output_bytes += len(updated)
                if total_output_bytes > MAX_TOTAL_OUTPUT_BYTES:
                    raise ValueError("Total edited output exceeds size limit")
                candidates.append(Candidate(
                    root, path, target, original, updated, before, _sha(updated)
                ))
            phase = "stage"
            observe("changeset_stage", files=len(candidates))
            for candidate in candidates:
                checkpoint()
                if _snapshot_admission is not None:
                    _snapshot_admission()
                path = candidate.path
                _check(candidate, candidate.before)
                if _snapshot_bytes is not None and candidate.before is None and not candidate.target.parent.is_dir():
                    missing = []
                    parent = candidate.target.parent
                    while not parent.exists():
                        missing.append(parent)
                        parent = parent.parent
                    for directory in reversed(missing):
                        if local.safe_path(local._relative_path(directory, root), root, "write") != directory:
                            raise ValueError("Snapshot parent escaped workspace")
                        directory.mkdir()
                        created_dirs.append(directory)
                if candidate.updated is not None:
                    candidate.stage = _stage(candidate.target, candidate.updated)
                if candidate.original is not None:
                    candidate.backup = _stage(candidate.target, candidate.original)
            # Recheck the entire set after staging, before the first official write.
            for candidate in candidates:
                path = candidate.path
                if _snapshot_admission is not None:
                    _snapshot_admission()
                _check(candidate, candidate.before)
            checkpoint()
            phase = "commit"
            observe("changeset_commit", files=len(candidates))
            # Cancellation is deferred through commit/rollback to leave a known outcome.
            for candidate in candidates:
                path = candidate.path
                _check(candidate, candidate.before)
                if candidate.before is None:
                    # Publish a new file without replacing a racing writer.
                    os.link(candidate.stage, candidate.target)
                elif candidate.after is None:
                    candidate.target.unlink()
                else:
                    os.replace(candidate.stage, candidate.target)
                applied.append(candidate)
                local._remove_cached_bytecode(candidate.target)
            result.update(status="completed", files_applied=len(applied),
                          results=[{"path": c.path, "before_sha256": c.before, "after_sha256": c.after} for c in candidates])
        except Exception as exc:
            result.update(error={"type": type(exc).__name__, "message": str(exc)[:20_000]},
                          failed_phase=phase, path=path)
            if isinstance(exc, local.TextMatchError) and exc.edit_index is not None:
                result.update(failed_edit_index=exc.edit_index,
                              matches_found=exc.matches_found,
                              expected_matches=exc.expected_matches)
            if applied:
                result["rollback_attempted"] = True
                for candidate in reversed(applied):
                    try:
                        # Never overwrite an intervening external edit during rollback.
                        _check(candidate, candidate.after)
                        if candidate.before is None:
                            candidate.target.unlink()
                        elif candidate.after is None:
                            # Restore only while the path is still absent.
                            os.link(candidate.backup, candidate.target)
                        else:
                            os.replace(candidate.backup, candidate.target)
                        restored.append(candidate.path)
                    except Exception as rollback_exc:
                        rollback_errors.append({"path": candidate.path, "type": type(rollback_exc).__name__,
                                                "message": str(rollback_exc)[:20_000]})
                result["rolled_back"] = not rollback_errors
            result["files_applied"] = len(applied) - len(restored)
        finally:
            result["files_replaced_before_rollback"] = len(applied)
            result["unrestored_paths"] = [c.path for c in applied if c.path not in restored] if result["status"] == "error" else []
            for candidate in candidates:
                for temporary in (candidate.stage, candidate.backup):
                    if temporary is not None:
                        if (temporary == candidate.backup and candidate.path in result["unrestored_paths"]):
                            result["recovery_files"].append({"path": candidate.path, "backup_path": local._relative_path(temporary, root), "before_sha256": candidate.before})
                            continue
                        try:
                            # Cleanup only exact temporary files created by this call.
                            local.safe_path(str(temporary), root, "write")
                            temporary.unlink(missing_ok=True)
                        except Exception as cleanup_exc:
                            cleanup_errors.append({"path": str(temporary), "message": str(cleanup_exc)[:20_000]})
            if result["status"] != "completed":
                for directory in reversed(created_dirs):
                    try:
                        if local.safe_path(local._relative_path(directory, root), root, "write") == directory:
                            directory.rmdir()  # Never remove a racing writer's files.
                    except Exception as exc:
                        cleanup_errors.append({"path": str(directory), "message": str(exc)[:2000]})
    return result

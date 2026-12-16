"""Crash-consistent publication of independent verification records.

The pending record is durable before STATE is replaced. The final verified
record is published only after the exact proposed STATE has been observed.
Recovery never reruns evidence or writes STATE.
"""
from __future__ import annotations

from hashlib import sha256
import os
from pathlib import Path
import re
import tempfile

import yaml

DIRECTORY = "VERIFICATIONS"
PENDING = ".promotion.pending"
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")


def _local():
    from tooling import local_tools
    return local_tools


def directory_for(state_path: Path, root: str, access: str) -> Path:
    directory = (state_path.parent / DIRECTORY).resolve()
    if directory.parent != state_path.parent.resolve():
        raise ValueError("Verification directory must stay inside project state")
    _local().root_policy(root).resolve(root, str(directory), access)
    return directory


def checked_path(directory: Path, name: str, root: str, access: str) -> Path:
    target = (directory / name).resolve()
    if target.parent != directory or target.name != name:
        raise ValueError("Verification record must stay inside its directory")
    _local().root_policy(root).resolve(root, str(target), access)
    return target


def atomic_text(path: Path, content: str) -> None:
    """Flush complete UTF-8 bytes before replacing the visible file."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent,
                                         prefix="." + path.name + ".", suffix=".tmp",
                                         delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def render(payload: dict) -> str:
    return yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)


def read_record(path: Path) -> dict:
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ValueError(f"Could not read verification record {path.name}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"Invalid verification record: {path.name}")
    if not isinstance(payload.get("verification_id"), str) or not _ID.fullmatch(payload["verification_id"]):
        raise ValueError("Invalid verification record ID")
    if path.name != PENDING and path.name != payload["verification_id"] + ".yaml":
        # Older .yml records were also readable.
        if path.name != payload["verification_id"] + ".yml":
            raise ValueError("Verification record ID does not match filename")
    return payload


def state_snapshot(state_path: Path) -> tuple[dict, str]:
    from project.project_state import _validate_state
    raw = state_path.read_bytes()
    return _validate_state(yaml.safe_load(raw.decode("utf-8"))), sha256(raw).hexdigest()


def _validate_pending(payload: dict) -> None:
    if (payload.get("schema_version") != 2
            or payload.get("verification_status") != "pending_promotion"
            or payload.get("promoted_state_revision") is not None
            or type(payload.get("source_state_revision")) is not int
            or type(payload.get("promotion_target_revision")) is not int
            or payload["promotion_target_revision"] != payload["source_state_revision"] + 1
            or not isinstance(payload.get("promotion_target_sha256"), str)
            or not _SHA.fullmatch(payload["promotion_target_sha256"])
            or not isinstance(payload.get("source_state_sha256"), str)
            or not _SHA.fullmatch(payload["source_state_sha256"])
            or not isinstance(payload.get("checks"), list)
            or not payload["checks"]
            or not all(isinstance(c, dict) and c.get("status") == "verified" for c in payload["checks"])):
        raise ValueError("Invalid pending verification promotion; do not replay")


def pending_outcome(payload: dict, state: dict, state_sha: str) -> str:
    _validate_pending(payload)
    if (state["revision"] == payload["promotion_target_revision"]
            and state["lifecycle"] == "verified"
            and state_sha == payload["promotion_target_sha256"]):
        return "state_committed"
    if (state["revision"] == payload["source_state_revision"]
            and state["lifecycle"] == "frozen"
            and state_sha == payload["source_state_sha256"]):
        return "not_committed"
    return "indeterminate"


def terminal_payload(payload: dict, outcome: str) -> dict:
    result = dict(payload)
    result["promotion_state"] = outcome
    if outcome == "state_committed":
        result["verification_status"] = "verified"
        result["promoted_state_revision"] = payload["promotion_target_revision"]
    else:
        result["verification_status"] = "interrupted"
        result["promoted_state_revision"] = None
    return result


def _published_matches(pending: dict, published: dict) -> bool:
    return any(published == terminal_payload(pending, outcome)
               for outcome in ("state_committed", "not_committed", "indeterminate"))


def pending_record(directory: Path, root: str) -> dict | None:
    path = checked_path(directory, PENDING, root, "read")
    if not path.exists():
        return None
    value = read_record(path)
    _validate_pending(value)
    return value


def reconcile(state_path: Path, root: str) -> dict | None:
    """Called under WORKSPACE_MUTATION_LOCK before a legitimate state write.

    Publish already-committed evidence or explicitly archive an interrupted
    attempt. No re-verification and no state promotion here.
    """
    directory = directory_for(state_path, root, "read")
    if not directory.is_dir():
        return None
    pending = pending_record(directory, root)
    if pending is None:
        return None
    directory_for(state_path, root, "write")
    journal = checked_path(directory, PENDING, root, "write")
    target = checked_path(directory, pending["verification_id"] + ".yaml", root, "write")
    if target.exists():
        published = read_record(target)
        if not _published_matches(pending, published):
            raise ValueError("Pending promotion conflicts with published verification; do not replay")
    else:
        state, digest = state_snapshot(state_path)
        published = terminal_payload(pending, pending_outcome(pending, state, digest))
        atomic_text(target, render(published))
    journal.unlink()
    return published


def publish_attempt(state_path: Path, root: str, payload: dict,
                    promoted: dict | None = None) -> tuple[Path, dict]:
    """Commit under the caller's mutation lock after all CAS checks."""
    directory = directory_for(state_path, root, "write")
    directory.mkdir(exist_ok=True)
    target = checked_path(directory, payload["verification_id"] + ".yaml", root, "write")
    if target.exists():
        raise ValueError("Verification record already exists; do not replay")
    if promoted is None:
        atomic_text(target, render(payload))
        return target, payload
    journal = checked_path(directory, PENDING, root, "write")
    if journal.exists():
        raise ValueError("Pending promotion must be reconciled before a new attempt")
    text = render(promoted)
    pending = {**payload, "schema_version": 2, "verification_status": "pending_promotion",
               "promoted_state_revision": None, "promotion_target_revision": promoted["revision"],
               "promotion_target_sha256": sha256(text.encode("utf-8")).hexdigest()}
    _validate_pending(pending)
    atomic_text(journal, render(pending))
    # No cleanup on exception: replacement might already have happened.
    atomic_text(state_path, text)
    state, digest = state_snapshot(state_path)
    if pending_outcome(pending, state, digest) != "state_committed":
        raise RuntimeError("Verification promotion commit could not be confirmed; do not replay")
    published = terminal_payload(pending, "state_committed")
    atomic_text(target, render(published))
    journal.unlink()
    return target, published


def summarize(payload: dict, state: dict, digest: str, *, pending=False) -> dict:
    result = {k: payload.get(k) for k in ("verification_id", "created_at",
        "source_state_revision", "promoted_state_revision", "contract_revision",
        "evaluation_id", "verification_status", "task_id")}
    if pending:
        outcome = pending_outcome(payload, state, digest)
        result.update(promotion_state=outcome, publication_pending=True,
                      verification_status="pending_promotion", promoted_state_revision=None,
                      promotion_target_revision=payload["promotion_target_revision"])
    elif payload.get("verification_status") == "verified":
        revision = payload.get("promoted_state_revision")
        if type(revision) is not int or state["revision"] < revision or (
                state["revision"] == revision and (
                    state["lifecycle"] != "verified" or (
                    payload.get("schema_version") == 2 and
                    digest != payload.get("promotion_target_sha256")))):
            result.update(verification_status="interrupted", promotion_state="record_state_conflict",
                          promoted_state_revision=None)
        elif payload.get("schema_version") == 2:
            result["promotion_state"] = "state_committed"
        else:
            result["promotion_state"] = "legacy_unconfirmed"
    elif "promotion_state" in payload:
        result["promotion_state"] = payload["promotion_state"]
    return result


def inspect_receipt(task_id: str, arguments: dict) -> dict:
    """Bound to the exact original request; no writes or subprocess recovery."""
    from project import project_state as ps
    local = _local()
    root = arguments.get("root", "workspace")
    project_path = arguments.get("project_path", ".")
    base = {"retry_safe": False, "next": {"capability_id": "core.project_verifications_get",
              "arguments": {"project_path": project_path, "root": root}}}
    try:
        if not re.fullmatch(r"[0-9a-f]{32}", task_id):
            raise ValueError("Invalid task ID")
        _, _, state_path, _, _, _ = ps._paths(project_path, root, "read")
        directory = directory_for(state_path, root, "read")
        state, digest = state_snapshot(state_path)
        if not directory.is_dir():
            return {**base, "outcome": "no_retained_record"}
        # The timestamped final ID ends with the unique TaskStore task ID.
        paths = list(directory.glob("v-r*-c*-*-" + task_id + ".yaml"))
        if len(paths) > 1:
            raise ValueError("Multiple records for one verifier task")
        pending = pending_record(directory, root)
        if paths:
            path = checked_path(directory, paths[0].name, root, "read")
            payload = read_record(path)
            if pending and pending["verification_id"] == payload["verification_id"] and not _published_matches(pending, payload):
                raise ValueError("Conflicting published promotion")
            is_pending = False
        elif pending and pending.get("task_id") == task_id:
            path = checked_path(directory, PENDING, root, "read")
            payload, is_pending = pending, True
        else:
            return {**base, "outcome": "no_retained_record"}
        if (payload.get("task_id") != task_id
                or payload.get("evaluation_id") != arguments.get("evaluation_id")
                or payload.get("evaluation_sha256") != str(arguments.get("expected_evaluation_sha256", "")).lower()
                or payload.get("source_state_revision") != arguments.get("expected_state_revision")
                or payload.get("contract_revision") != arguments.get("expected_contract_revision")):
            raise ValueError("Receipt and verification record do not match")
        summary = summarize(payload, state, digest, pending=is_pending)
        return {**base, "outcome": "record_retained", **summary,
                "path": local._relative_path(path, root), "state_revision": state["revision"]}
    except Exception as exc:
        return {**base, "outcome": "unavailable", "error_type": type(exc).__name__}


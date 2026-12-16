"""Desktop-reviewed, bounded interactive native Host Shell sessions.

MCP can propose and observe a session; the owning conversation can also control
its own session through the owner-bound process-session API. Only the private
Desktop management channel can approve or reject proposals and force-terminate
a session from the local UI. An approved session runs with the current
non-elevated Windows user's privileges and is not an OS sandbox.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
from contextlib import contextmanager
from threading import Event, RLock, Thread
from uuid import uuid4

from runtime.paths import data_root
from execution.shell_interpreters import SHELLS, discover_shells, resolve_interpreter
from execution.runner_process_identity import current_process_identity, query_process_identity
from execution import shell_authorization


MAX_PENDING = 8
MAX_RECORDS = 256
MAX_RECORD_BYTES = 512_000
MAX_AUDIT_EVENTS = 2048
REQUEST_TTL = 900
SESSION_LIFETIME_SECONDS = 900
RECEIPT_TTL = 7 * 24 * 60 * 60
IO_RETRY_ATTEMPTS = 12
IO_RETRY_DELAY_SECONDS = 0.025
DECISION_CLAIM_GRACE_SECONDS = 15
_ID = re.compile(r"[0-9a-f]{32}")
_LOCK = RLock()
_ACTIVE_STATES = {"approved", "starting", "running", "termination_requested", "uncertain"}


def _directory(storage: Path) -> Path:
    return storage / "state" / "host-shell-sessions"


def _path(storage: Path, request_id: str) -> Path:
    if not isinstance(request_id, str) or not _ID.fullmatch(request_id):
        raise ValueError("Invalid host shell request ID")
    return _directory(storage) / (request_id + ".json")


def _admission_path(storage: Path) -> Path:
    return _directory(storage) / "_admission.json"


def _active_records(storage: Path, *, exclude_request_id: str | None = None) -> list[dict]:
    active = []
    for path in _directory(storage).glob("*.json"):
        if path.stem == "_admission":
            continue
        try:
            record = _load(path)
            if record.get("status") in _ACTIVE_STATES and record.get("request_id") != exclude_request_id:
                active.append(record)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            # An unreadable receipt could describe a live process. Never admit
            # another Host Shell request on the assumption that it is harmless.
            raise RuntimeError(
                f"Host Shell receipt {path.name} is unreadable or corrupt; inspect local process state before reuse"
            ) from exc
    return active


def _json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _digest(value) -> str:
    return hashlib.sha256(_json(value)).hexdigest()


def _load(path: Path) -> dict:
    value = None
    last_permission_error = None
    for attempt in range(IO_RETRY_ATTEMPTS):
        try:
            if not path.is_file() or path.stat().st_size > MAX_RECORD_BYTES:
                raise ValueError("Host shell request is unavailable")
            value = json.loads(path.read_text(encoding="utf-8"))
            break
        except PermissionError as exc:
            last_permission_error = exc
            if attempt == IO_RETRY_ATTEMPTS - 1:
                raise
            time.sleep(IO_RETRY_DELAY_SECONDS * (attempt + 1))
    if last_permission_error is not None and value is None:
        raise last_permission_error
    if not isinstance(value, dict) or value.get("request_id") != path.stem:
        raise ValueError("Invalid host shell request record")
    return value


def _save(path: Path, value, *, create: bool = False) -> None:
    raw = _json(value)
    if len(raw) > MAX_RECORD_BYTES:
        raise ValueError("Host shell request record exceeds storage budget")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".host-shell-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if create:
            os.link(temporary, path)
        else:
            for attempt in range(IO_RETRY_ATTEMPTS):
                try:
                    os.replace(temporary, path)
                    break
                except PermissionError:
                    if attempt == IO_RETRY_ATTEMPTS - 1:
                        raise
                    time.sleep(IO_RETRY_DELAY_SECONDS * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)


def _write_exclusive_claim(path: Path, value: dict) -> None:
    """Publish a complete, durable one-time decision claim atomically."""
    raw = _json(value)
    if len(raw) > 4_096:
        raise ValueError("Host Shell decision claim exceeds storage budget")
    fd, name = tempfile.mkstemp(prefix=".host-shell-decision-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        # A hard-link create is atomic and fails if another Desktop process
        # already claimed this proposal. Readers never observe partial JSON.
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def _record_lock(path: Path):
    """Cross-process lock for Desktop decisions and Runtime state transitions."""
    lock_path = path.with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")
        os.lseek(fd, 0, os.SEEK_SET)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            os.lseek(fd, 0, os.SEEK_SET)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def append_audit_event(receipt_path: str | Path, event: str, details: dict | None = None) -> None:
    """Append bounded, durable Host Shell lifecycle evidence to its request receipt."""
    path = Path(receipt_path)
    if not isinstance(event, str) or not event or len(event) > 80:
        raise ValueError("Invalid Host Shell audit event")
    with _record_lock(path):
        record = _load(path)
        events = list(record.get("audit_events") or [])
        if len(events) >= MAX_AUDIT_EVENTS:
            record["audit_events_truncated"] = True
            _save(path, record)
            raise RuntimeError("Host Shell audit event capacity reached; close this session before further use")
        events.append({"at": time.time(), "event": event, **(details or {})})
        record["audit_events"] = events
        _save(path, record)


def _storage(storage):
    if storage is None:
        if os.environ.get("PLA_DESKTOP_RUNTIME") != "1":
            raise ValueError("Host shell sessions require PLA Desktop")
        return data_root()
    return Path(storage)


def _prune_old_receipts(storage: Path) -> None:
    cutoff = time.time() - RECEIPT_TTL
    terminal = {"rejected", "failed", "closed", "exited", "cancelled", "expired"}
    for path in _directory(storage).glob("*.json"):
        try:
            record = _load(path)
            state = record.get("status")
            age_anchor = record.get("completed_at", record.get("created_at", 0))
            expired_unclaimed = state == "awaiting_local_review" and not path.with_suffix(".decided").exists()
            if (state in terminal or expired_unclaimed) and age_anchor < cutoff:
                path.unlink(missing_ok=True)
                path.with_suffix(".decided").unlink(missing_ok=True)
                path.with_suffix(".starting").unlink(missing_ok=True)
        except (OSError, ValueError, KeyError, TypeError):
            continue


def _proposal(*, shell: str, cwd: str, root: str, policy, distribution: str | None = None) -> dict:
    if shell not in SHELLS:
        raise ValueError(f"Choose one of: {', '.join(SHELLS)}")
    if (not isinstance(root, str) or not root or len(root) > 128 or root.casefold() == "pla" or
            any(ord(ch) < 32 for ch in root)):
        raise ValueError("Host shell sessions require a non-private authorized root")
    if not isinstance(cwd, str) or not cwd or len(cwd) > 1024 or "\x00" in cwd:
        raise ValueError("A bounded working directory is required")
    if any(ord(ch) < 32 for ch in cwd):
        raise ValueError("Working directory contains control characters")
    target = policy.resolve(root, cwd, "execute").target
    if not target.is_dir():
        raise ValueError("Working directory is not available")
    interpreter_path = None
    display_name = shell
    if os.name == "nt":
        catalog = discover_shells()
        if catalog.get("elevation") == "elevated":
            raise PermissionError("PLA Desktop is running elevated. Host Shell is disabled to prevent implicit administrator execution; restart PLA Desktop normally.")
        interpreter = resolve_interpreter(shell, distribution)
        interpreter_path = str(interpreter.executable) if interpreter.executable else None
        display_name = interpreter.display_name
        distribution = interpreter.distribution
    elif distribution is not None and shell != "wsl":
        raise ValueError("distribution is only valid for WSL")
    proposal = {
        "shell": shell,
        "cwd": cwd,
        "root": root,
        "resolved_cwd": str(target.resolve()),
        "terminal_mode": "conpty",
        "max_lifetime_seconds": SESSION_LIFETIME_SECONDS,
        "display_name": display_name,
        "interpreter_path": interpreter_path,
    }
    if distribution is not None:
        proposal["distribution"] = distribution
    return proposal


def _public(record: dict, *, session: dict | None = None) -> dict:
    value = {
        "request_id": record["request_id"],
        "status": record["status"],
        "created_at": record["created_at"],
        "retry_safe": False,
    }
    proposal = record.get("proposal", {})
    for name in ("shell", "display_name", "distribution", "interpreter_path", "root", "cwd"):
        if proposal.get(name) is not None:
            value[name] = proposal[name]
    if record.get("audit_events"):
        value["audit_events"] = list(record["audit_events"][-128:])
    value["audit_events_truncated"] = bool(record.get("audit_events_truncated", False))
    value["audit_complete"] = not value["audit_events_truncated"]
    if record.get("approved_at") is not None:
        value["approved_at"] = record["approved_at"]
    if record.get("approval_source"):
        value["approval_source"] = record["approval_source"]
    if record.get("authorization_mode_at_request"):
        value["authorization_mode_at_request"] = record["authorization_mode_at_request"]
    if record.get("session_id"):
        value["session_id"] = record["session_id"]
    if record.get("expires_at"):
        value["expires_at"] = record["expires_at"]
    if session is not None:
        value.update({
            "session_id": session["session_id"],
            "session_status": session["status"],
            "expires_at": session.get("expires_at"),
            "returncode": session.get("returncode"),
            "cleanup_verified": session.get("cleanup_verified"),
            "audit_complete": session.get("audit_complete", value["audit_complete"]),
            "process_group_id": session.get("process_group_id"),
        })
        if session["status"] in {"closed", "exited", "failed"}:
            value["status"] = session["status"]
    if record.get("result"):
        value["result"] = record["result"]
        if record.get("status") in {"closed", "exited", "failed", "uncertain"}:
            value["session_status"] = record.get("status")
            for name in ("returncode", "cleanup_verified", "process_group_id"):
                if name in record["result"]:
                    value[name] = record["result"][name]
    return value


def _persist_terminal_session_status(path: Path, session: dict) -> dict:
    """Commit a verified terminal Runtime session before reporting it as reusable."""
    session_status = session.get("status")
    if session_status not in {"closed", "exited", "failed"}:
        return _load(path)
    cleanup_verified = session.get("cleanup_verified") is True
    audit_complete = session.get("audit_complete") is True
    terminal_status = session_status if cleanup_verified and audit_complete else "uncertain"
    message = ("Host Shell process is no longer running" if terminal_status != "uncertain" else
               "Host Shell ended, but process cleanup or durable audit could not be verified")
    details = {
        key: session.get(key) for key in (
            "session_id", "returncode", "cleanup_verified", "audit_complete", "shell",
            "distribution", "interpreter_path", "process_group_id",
        )
    }
    with _record_lock(path):
        record = _load(path)
        if record.get("status") not in {"running", "termination_requested", "uncertain"}:
            return record
        recorded_session_id = record.get("session_id")
        if recorded_session_id and recorded_session_id != session.get("session_id"):
            terminal_status = "uncertain"
            message = "Runtime session identity does not match the durable Host Shell receipt"
            details["cleanup_verified"] = False
        result = dict(record.get("result") or {})
        result.update(details)
        result["message"] = message
        completed_at = time.time()
        record.update(status=terminal_status, completed_at=completed_at, result=result)
        events = list(record.get("audit_events") or [])
        if len(events) < MAX_AUDIT_EVENTS:
            events.append({"at": completed_at, "event": "runtime_terminal",
                           "status": terminal_status, "message": message, **details})
            record["audit_events"] = events
        else:
            record["audit_events_truncated"] = True
        _save(path, record)
        return record


def propose(*, shell: str = "powershell", cwd: str = ".", root: str = "workspace", distribution: str | None = None,
            storage=None, policy=None) -> dict:
    storage = _storage(storage)
    from runtime.ownership import require_execution_owner
    owner = require_execution_owner()
    if policy is None:
        from tooling.local_tools import root_policy
        policy = root_policy(root)
    proposal = _proposal(shell=shell, cwd=cwd, root=root, policy=policy, distribution=distribution)
    authorization = shell_authorization.request_authorization(storage, root=root, shell=shell)
    request_id = uuid4().hex
    path = _path(storage, request_id)
    created_at = time.time()
    record = {
        "request_id": request_id,
        "status": "awaiting_local_review",
        "created_at": created_at,
        "proposal": proposal,
        "proposal_sha256": _digest(proposal),
        "conversation_number": owner,
        **authorization,
        "audit_events": [{
            "at": created_at,
            "event": "request_created",
            "shell": proposal["shell"],
            "distribution": proposal.get("distribution"),
            "interpreter_path": proposal.get("interpreter_path"),
            "root": proposal["root"],
            "cwd": proposal["cwd"],
            "owner": owner,
            "elevation": "standard",
        }],
    }
    with _record_lock(_admission_path(storage)):
        if _active_records(storage):
            raise RuntimeError("A Host Shell session or approved request is already active; close it before requesting another")
        with _LOCK:
            records = list(_directory(storage).glob("*.json"))
            if len(records) >= MAX_RECORDS:
                _prune_old_receipts(storage)
                records = list(_directory(storage).glob("*.json"))
            if len(records) >= MAX_RECORDS:
                raise RuntimeError("Host shell receipt store is full; local maintenance is required")
            if len(list_pending(storage)) >= MAX_PENDING:
                raise RuntimeError("Too many pending host shell session proposals")
            _save(path, record, create=True)
    message = ("Host Shell request recorded under the local trust policy; the Desktop Manager will verify that policy before launch."
               if authorization["authorization_mode_at_request"] in {"trusted", "unrestricted"}
               else "Host Shell session proposed. PLA Desktop must approve locally before a session starts.")
    return {**_public(record), "message": message}


def list_pending(storage) -> list[dict]:
    storage = Path(storage)
    result = []
    for path in sorted(_directory(storage).glob("*.json")):
        try:
            record = _load(path)
            if (record.get("status") == "awaiting_local_review" and
                    not path.with_suffix(".decided").exists() and
                    time.time() - record.get("created_at", 0) <= REQUEST_TTL):
                result.append(record)
        except (ValueError, OSError, KeyError, TypeError):
            continue
        if len(result) >= MAX_PENDING:
            break
    return result


def status(request_id: str, *, storage=None) -> dict:
    storage = _storage(storage)
    from runtime.ownership import current_execution_owner, owner_matches
    path = _path(storage, request_id)
    if not path.is_file():
        raise PermissionError("Host shell receipt unavailable") from None
    record = _load(path)
    if not owner_matches(record.get("conversation_number"), current_execution_owner()):
        raise PermissionError("Host shell receipt unavailable")
    claim = path.with_suffix(".decided")
    if record["status"] == "awaiting_local_review":
        if claim.exists():
            try:
                if claim.stat().st_size > 4_096:
                    raise ValueError("decision claim exceeds size limit")
                decision = json.loads(claim.read_text(encoding="utf-8"))
                owner = decision.get("owner") if isinstance(decision, dict) else None
                claimed_at = decision.get("claimed_at") if isinstance(decision, dict) else None
                valid_claim = (
                    decision.get("version") in {1, 2}
                    and decision.get("proposal_sha256") == record.get("proposal_sha256")
                    and isinstance(owner, dict)
                    and set(owner) == {"process_id", "creation_time_100ns", "image_path"}
                    and type(claimed_at) in {int, float}
                    and 0 <= time.time() - claimed_at <= DECISION_CLAIM_GRACE_SECONDS
                    and (decision.get("version") == 1 or (
                        decision.get("authorization") in {"desktop_trusted_policy", "desktop_unrestricted_policy"}
                        and decision.get("policy_sha256") == record.get("authorization_policy_sha256_at_request")
                        and decision.get("grant_id") == record.get("authorization_grant_id_at_request")
                    ))
                )
                actual_owner = query_process_identity(owner.get("process_id")) if valid_claim else None
                if valid_claim and actual_owner == owner:
                    return {
                        **_public(record), "status": "decision_pending",
                        "message": "The local Desktop decision is being committed; poll this request, do not resubmit",
                    }
            except (OSError, ValueError, TypeError, AttributeError):
                pass
            return {**_public(record), "status": "uncertain", "message": "Local decision was claimed but its outcome is unavailable; do not replay"}
        if time.time() - record["created_at"] > REQUEST_TTL:
            return {**_public(record), "status": "expired"}
        return _public(record)
    if record["status"] in {"approved", "starting", "running", "termination_requested"}:
        if record["status"] in {"approved", "starting"}:
            return {**_public(record), "status": "starting"}
        from runtime.session_runtime import SESSION_STORE
        session = SESSION_STORE.find_reviewed_host_shell(request_id, current_execution_owner())
        if session is None:
            return {**_public(record), "status": "uncertain", "message": "Host shell session is no longer verifiable; do not replay"}
        if session.get("status") in {"closed", "exited", "failed"}:
            record = _persist_terminal_session_status(path, session)
            return _public(record)
        if record["status"] == "termination_requested":
            return {**_public(record), "message": "Local termination requested; waiting for Runtime confirmation"}
        return _public(record, session=session)
    return _public(record)


def desktop_decide(storage, resources, workspace_config, *, request_id: str,
                   expected_sha256: str, approve: bool) -> dict:
    """Private Desktop decision. MCP has no approval or session-launch mutator."""
    if type(approve) is not bool:
        raise ValueError("A local approval decision is required")
    storage = Path(storage)
    path = _path(storage, request_id)
    with _record_lock(_admission_path(storage)):
        with _record_lock(path):
            record = _load(path)
            proposal = record["proposal"]
            if (record["status"] != "awaiting_local_review" or
                    time.time() - record["created_at"] > REQUEST_TTL):
                raise ValueError("Host shell proposal is no longer pending; never replay")
            if expected_sha256 != record.get("proposal_sha256") or expected_sha256 != _digest(proposal):
                raise ValueError("Host shell proposal changed after review; refresh")
            if approve and _active_records(storage, exclude_request_id=request_id):
                raise ValueError("Another Host Shell request or session is active; close it before approving this request")
            from execution.reviewed_shell import _desktop_policy
            policy = _desktop_policy(storage, resources, workspace_config)
            target = policy.resolve(proposal["root"], proposal["cwd"], "execute").target
            if not target.is_dir() or str(target.resolve()) != proposal["resolved_cwd"]:
                raise ValueError("Host shell working directory changed after review")
            claim = path.with_suffix(".decided")
            decision_owner = current_process_identity()
            claim_record = {
                "version": 1,
                "proposal_sha256": expected_sha256,
                "claimed_at": time.time(),
                "owner": decision_owner,
            }
            try:
                _write_exclusive_claim(claim, claim_record)
            except FileExistsError as exc:
                raise ValueError("Host shell proposal was already decided; never replay") from exc
            if not approve:
                completed_at = time.time()
                record.update(status="rejected", completed_at=completed_at)
                record.setdefault("audit_events", []).append({"at": completed_at, "event": "desktop_rejected"})
                _save(path, record)
                return _public(record)
            record.update(status="approved", approved_at=time.time(), approval_source="desktop_local_review")
            record.setdefault("audit_events", []).append({
                "at": record["approved_at"], "event": "desktop_approved",
                "approval_source": "desktop_local_review", "proposal_sha256": expected_sha256,
            })
            _save(path, record)
    return {**_public(record), "message": "Locally approved. The Runtime will start the session; poll this request for its session ID."}


def _desktop_auto_decide(storage: Path, resources: Path, workspace_config: Path,
                         *, request_id: str, policy: dict) -> dict:
    """Commit a policy-backed decision from the private Desktop Manager only."""
    mode = policy["effective_mode"]
    source = f"desktop_{mode}_policy"
    path = _path(storage, request_id)
    with _record_lock(_admission_path(storage)):
        with _record_lock(path):
            record = _load(path)
            if (record.get("status") != "awaiting_local_review" or
                    time.time() - record.get("created_at", 0) > REQUEST_TTL):
                return {"status": "skipped", "request_id": request_id}
            proposal = record["proposal"]
            if (record.get("proposal_sha256") != _digest(proposal) or
                    record.get("authorization_mode_at_request") != mode or
                    record.get("authorization_policy_sha256_at_request") != policy["config_sha256"] or
                    record.get("authorization_grant_id_at_request") != policy["grant_id"]):
                return {"status": "skipped", "request_id": request_id}
            shell_authorization.assert_policy_current(
                storage, mode=mode, policy_sha256=policy["config_sha256"],
                grant_id=policy["grant_id"], root=proposal["root"], shell=proposal["shell"],
            )
            if _active_records(storage, exclude_request_id=request_id):
                return {"status": "busy", "request_id": request_id}
            from execution.reviewed_shell import _desktop_policy
            root_policy = _desktop_policy(storage, resources, workspace_config)
            target = root_policy.resolve(proposal["root"], proposal["cwd"], "execute").target
            if not target.is_dir() or str(target.resolve()) != proposal["resolved_cwd"]:
                raise ValueError("Host Shell working directory changed after the local trust grant")
            interpreter = resolve_interpreter(proposal["shell"], proposal.get("distribution"))
            if str(interpreter.executable) != proposal.get("interpreter_path"):
                raise ValueError("Selected Shell interpreter changed after the local trust grant")
            claim = path.with_suffix(".decided")
            decision_owner = current_process_identity()
            claimed_at = time.time()
            claim_record = {
                "version": 2,
                "proposal_sha256": record["proposal_sha256"],
                "claimed_at": claimed_at,
                "owner": decision_owner,
                "authorization": source,
                "policy_sha256": policy["config_sha256"],
                "grant_id": policy["grant_id"],
            }
            try:
                _write_exclusive_claim(claim, claim_record)
            except FileExistsError:
                return {"status": "uncertain", "request_id": request_id,
                        "message": "A decision claim already exists; never replay"}
            record.update(
                status="approved", approved_at=claimed_at, approval_source=source,
                authorization_policy_sha256=policy["config_sha256"],
                authorization_grant_id=policy["grant_id"],
            )
            record.setdefault("audit_events", []).append({
                "at": claimed_at,
                "event": "desktop_trusted_policy_authorized" if mode == "trusted" else "desktop_unrestricted_policy_authorized",
                "approval_source": source,
                "policy_sha256": policy["config_sha256"],
                "grant_id": policy["grant_id"],
                "proposal_sha256": record["proposal_sha256"],
            })
            _save(path, record)
    return _public(record)


def dispatch_policy_authorized(storage, resources, workspace_config):
    """Desktop Manager tick: auto-authorize only requests created under the current local grant."""
    storage = Path(storage)
    resources = Path(resources)
    workspace_config = Path(workspace_config)
    policy = shell_authorization.snapshot(storage)
    if policy["effective_mode"] not in {"trusted", "unrestricted"}:
        return None
    if _active_records(storage):
        return None
    from runtime.ownership import valid_owner
    for record in list_pending(storage):
        if not valid_owner(record.get("conversation_number")):
            continue
        if (record.get("authorization_mode_at_request") != policy["effective_mode"] or
                record.get("authorization_policy_sha256_at_request") != policy["config_sha256"] or
                record.get("authorization_grant_id_at_request") != policy["grant_id"]):
            continue
        try:
            return _desktop_auto_decide(storage, resources, workspace_config,
                                        request_id=record["request_id"], policy=policy)
        except (ValueError, OSError, RuntimeError, PermissionError):
            # Invalid scope, changed policy, corrupt receipt or missing interpreter
            # never becomes an automatic launch.
            continue
    return None


def desktop_list(storage) -> dict:
    storage = Path(storage)
    active = []
    recent = []
    errors = []
    for path in sorted(_directory(storage).glob("*.json")):
        if path.stem == "_admission":
            continue
        try:
            record = _load(path)
            if record.get("status") in {"approved", "starting", "running", "termination_requested", "uncertain"}:
                active.append({
                    "request_id": record["request_id"],
                    "session_id": record.get("session_id"),
                    "status": record["status"],
                    "created_at": record.get("created_at"),
                    "expires_at": record.get("expires_at"),
                    "command_name": record.get("result", {}).get("command_name", record.get("proposal", {}).get("shell")),
                    "shell": record.get("proposal", {}).get("shell"),
                    "display_name": record.get("proposal", {}).get("display_name"),
                    "authorization_mode": record.get("authorization_mode_at_request", "reviewed"),
                    "approval_source": record.get("approval_source"),
                    "distribution": record.get("proposal", {}).get("distribution"),
                    "interpreter_path": record.get("result", {}).get("interpreter_path", record.get("proposal", {}).get("interpreter_path")),
                    "returncode": record.get("result", {}).get("returncode"),
                    "audit_events_count": len(record.get("audit_events") or []),
                    "audit_events_truncated": bool(record.get("audit_events_truncated", False)),
                    "audit_complete": not bool(record.get("audit_events_truncated", False)),
                    "root": record.get("proposal", {}).get("root"),
                    "cwd": record.get("proposal", {}).get("cwd"),
                })
            elif record.get("status") in {"closed", "exited", "failed", "rejected", "cancelled", "expired"}:
                proposal = record.get("proposal", {})
                result = record.get("result", {})
                recent.append({
                    "request_id": record.get("request_id"),
                    "session_id": record.get("session_id"),
                    "status": record.get("status"),
                    "created_at": record.get("created_at"),
                    "completed_at": record.get("completed_at"),
                    "shell": proposal.get("shell"),
                    "display_name": proposal.get("display_name"),
                    "authorization_mode": record.get("authorization_mode_at_request", "reviewed"),
                    "approval_source": record.get("approval_source"),
                    "distribution": proposal.get("distribution"),
                    "interpreter_path": result.get("interpreter_path", proposal.get("interpreter_path")),
                    "root": proposal.get("root"),
                    "cwd": proposal.get("cwd"),
                    "returncode": result.get("returncode"),
                    "cleanup_verified": result.get("cleanup_verified"),
                    "audit_events": list(record.get("audit_events") or [])[-128:],
                    "audit_events_truncated": bool(record.get("audit_events_truncated", False)),
                    "message": result.get("message"),
                })
        except (ValueError, OSError, KeyError, TypeError):
            errors.append({
                "record": path.name,
                "status": "unreadable",
                "message": "Host Shell approval/audit receipt is unreadable or corrupt; no new Host Shell request will be admitted until local inspection",
            })
    recent.sort(key=lambda item: item.get("completed_at") or item.get("created_at") or 0, reverse=True)
    result = {"pending": list_pending(storage), "active": active[-16:], "recent": recent[:24]}
    if errors:
        result["errors"] = errors
    return result


def desktop_terminate(request_id: str, *, storage) -> dict:
    if not isinstance(request_id, str) or not _ID.fullmatch(request_id):
        raise ValueError("A reviewed Host Shell request ID is required")
    storage = Path(storage)
    path = _path(storage, request_id)
    with _record_lock(path):
        record = _load(path)
        if record.get("status") not in {"approved", "starting", "running", "termination_requested", "uncertain"}:
            raise ValueError("Host Shell session is no longer active")
        record.update(status="termination_requested", terminate_requested_at=time.time())
        record.setdefault("audit_events", []).append({
            "at": record["terminate_requested_at"], "event": "desktop_termination_requested",
        })
        _save(path, record)
    return {"status": "termination_requested", "request_id": request_id}


class HostShellSessionSupervisor:
    """Runtime-process worker that owns the actual interactive process handles."""

    def __init__(self, storage: Path, resources: Path, workspace_config: Path, *, poll_seconds: float = 0.25):
        self.storage = Path(storage)
        self.resources = Path(resources)
        self.workspace_config = Path(workspace_config)
        self.poll_seconds = max(0.05, min(float(poll_seconds), 2.0))
        self.started_at = time.time()
        self._stop = Event()
        self._thread: Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        if os.name != "nt" or os.environ.get("PLA_DESKTOP_RUNTIME") != "1":
            raise RuntimeError("Host Shell supervisor requires Windows PLA Desktop Runtime")
        self._stop.clear()
        self._thread = Thread(target=self._run, daemon=True, name="pla-host-shell-supervisor")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
            if self._thread.is_alive():
                return
        self._shutdown_active_sessions()
        self._thread = None

    def _shutdown_active_sessions(self) -> None:
        from runtime.session_runtime import SESSION_STORE
        for path in sorted(_directory(self.storage).glob("*.json")):
            try:
                with _record_lock(path):
                    record = _load(path)
                    state = record.get("status")
                    if state not in {"approved", "starting", "running", "termination_requested", "uncertain"}:
                        continue
                    request_id = record["request_id"]
                    owner = record["conversation_number"]
                    session_id = record.get("session_id")
                    claim = path.with_suffix(".starting")
                    if not session_id and not claim.exists():
                        record.update(status="cancelled", completed_at=time.time())
                        _save(path, record)
                        continue
                found = SESSION_STORE.find_reviewed_host_shell(request_id, owner)
                if session_id is None and found is not None:
                    session_id = found["session_id"]
                if session_id is None or found is None or found["session_id"] != session_id:
                    self._set_terminal(path, "uncertain", "Runtime shutdown could not verify the Host Shell process; inspect before retrying")
                    continue
                closed = SESSION_STORE.desktop_terminate_reviewed_host_shell(session_id)
                if closed.get("cleanup_verified") is False or closed.get("audit_complete") is False:
                    self._set_terminal(path, "uncertain", "Runtime shutdown closed the launcher but could not verify every Host Shell child process",
                                       details={"cleanup_verified": closed.get("cleanup_verified"),
                                                "audit_complete": closed.get("audit_complete"),
                                                "session_id": session_id})
                else:
                    self._set_terminal(path, "closed", "Host Shell process tree closed during Runtime shutdown",
                                       details={"cleanup_verified": closed.get("cleanup_verified"),
                                                "audit_complete": closed.get("audit_complete"),
                                                "session_id": session_id})
            except Exception:
                try:
                    self._set_terminal(path, "uncertain", "Runtime shutdown could not verify Host Shell cleanup")
                except Exception:
                    pass

    def _run(self) -> None:
        while not self._stop.wait(self.poll_seconds):
            for path in sorted(_directory(self.storage).glob("*.json")):
                if self._stop.is_set():
                    return
                try:
                    record = _load(path)
                    state = record.get("status")
                    if state == "approved":
                        self._start_approved(path)
                    elif state == "termination_requested":
                        self._terminate_requested(path)
                    elif state == "running":
                        self._reconcile_running(path)
                    elif state == "starting" and time.time() - path.stat().st_mtime > 60:
                        self._reconcile_starting(path)
                except Exception:
                    continue

    def _start_approved(self, path: Path) -> None:
        if self._stop.is_set():
            return
        claim = path.with_suffix(".starting")
        with _record_lock(path):
            record = _load(path)
            if record.get("status") != "approved":
                return
            if time.time() - record.get("approved_at", 0) > REQUEST_TTL:
                record.update(status="expired", completed_at=time.time())
                _save(path, record)
                return
            if record.get("approved_at", 0) < self.started_at:
                record.update(status="uncertain", completed_at=time.time(),
                              result={"message": "Approval predates this Runtime process; explicit re-approval is required and the old request will not be replayed"})
                _save(path, record)
                return
            try:
                with claim.open("x", encoding="utf-8") as stream:
                    stream.write(record["proposal_sha256"])
                    stream.flush()
                    os.fsync(stream.fileno())
                record.setdefault("audit_events", []).append({
                    "at": time.time(), "event": "runtime_launch_claimed",
                    "proposal_sha256": record["proposal_sha256"],
                })
                record.update(status="starting", launch_claimed_at=time.time())
                _save(path, record)
            except FileExistsError:
                if time.time() - claim.stat().st_mtime > 60:
                    from runtime.session_runtime import SESSION_STORE
                    found = SESSION_STORE.find_reviewed_host_shell(
                        record["request_id"], record["conversation_number"]
                    )
                    if found is not None:
                        record.update(status="running", session_id=found["session_id"],
                                      expires_at=found.get("expires_at"),
                                      result={"command_name": found["command_name"], "terminal_mode": "conpty"})
                    else:
                        record.update(status="uncertain", completed_at=time.time(),
                                      result={"message": "A prior Runtime may have claimed this launch; never replay"})
                    _save(path, record)
                return
        opened = None
        try:
            record = _load(path)
            if self._stop.is_set():
                with _record_lock(path):
                    latest = _load(path)
                    if latest.get("status") == "approved":
                        latest.update(status="cancelled", completed_at=time.time())
                        _save(path, latest)
                return
            if record.get("status") not in {"approved", "starting"}:
                if record.get("status") == "termination_requested":
                    record.update(status="cancelled", completed_at=time.time())
                    with _record_lock(path):
                        latest = _load(path)
                        if latest.get("status") == "termination_requested":
                            _save(path, record)
                return
            proposal = record["proposal"]
            decision_path = path.with_suffix(".decided")
            approval_source = record.get("approval_source")
            if approval_source == "desktop_local_review":
                expected_claim_version = 1
            elif approval_source in {"desktop_trusted_policy", "desktop_unrestricted_policy"}:
                expected_claim_version = 2
                mode = "trusted" if approval_source == "desktop_trusted_policy" else "unrestricted"
                shell_authorization.assert_policy_current(
                    self.storage, mode=mode,
                    policy_sha256=record.get("authorization_policy_sha256"),
                    grant_id=record.get("authorization_grant_id"),
                    root=proposal["root"], shell=proposal["shell"],
                )
            else:
                raise ValueError("Host Shell approval source is invalid")
            try:
                decision = json.loads(decision_path.read_text(encoding="utf-8"))
                decision_owner = decision.get("owner") if isinstance(decision, dict) else None
                claim_valid = (
                    isinstance(decision, dict)
                    and decision.get("version") == expected_claim_version
                    and decision.get("proposal_sha256") == record.get("proposal_sha256")
                    and isinstance(decision_owner, dict)
                    and set(decision_owner) == {"process_id", "creation_time_100ns", "image_path"}
                    and type(decision.get("claimed_at")) in {int, float}
                    and 0 <= record.get("approved_at", 0) - decision["claimed_at"] <= DECISION_CLAIM_GRACE_SECONDS
                    and query_process_identity(decision_owner.get("process_id")) == decision_owner
                    and (expected_claim_version == 1 or (
                        decision.get("authorization") == approval_source
                        and decision.get("policy_sha256") == record.get("authorization_policy_sha256")
                        and decision.get("grant_id") == record.get("authorization_grant_id")
                    ))
                )
            except (OSError, ValueError, TypeError, KeyError):
                claim_valid = False
            if (record.get("proposal_sha256") != _digest(proposal) or
                    not decision_path.is_file() or
                    not claim_valid):
                raise ValueError("Local approval evidence is invalid")
            from execution.reviewed_shell import _desktop_policy
            policy = _desktop_policy(self.storage, self.resources, self.workspace_config)
            target = policy.resolve(proposal["root"], proposal["cwd"], "execute").target
            if not target.is_dir() or str(target.resolve()) != proposal["resolved_cwd"]:
                raise ValueError("Host shell working directory changed after local approval")
            interpreter = resolve_interpreter(proposal["shell"], proposal.get("distribution"))
            if str(interpreter.executable) != proposal.get("interpreter_path"):
                raise ValueError("Selected Shell interpreter changed after local approval")
            from tooling.local_tools import _relative_path
            cwd_relative = _relative_path(target, proposal["root"])
            from runtime.session_runtime import SESSION_STORE
            opened = SESSION_STORE.open_reviewed_host_shell(
                request_id=record["request_id"], shell=proposal["shell"], target=target,
                root=proposal["root"], cwd_relative=cwd_relative,
                conversation_number=record["conversation_number"],
                distribution=proposal.get("distribution"),
                expected_executable=proposal.get("interpreter_path"),
                receipt_path=str(path),
            )
            if self._stop.is_set():
                closed = SESSION_STORE.desktop_terminate_reviewed_host_shell(opened["session_id"])
                self._set_terminal(path, "closed" if closed.get("cleanup_verified") is not False and closed.get("audit_complete") is not False else "uncertain",
                                   "Runtime is shutting down",
                                   details={"cleanup_verified": closed.get("cleanup_verified"),
                                            "audit_complete": closed.get("audit_complete"),
                                            "session_id": opened["session_id"],
                                            "returncode": closed.get("returncode")})
                return
            with _record_lock(path):
                latest = _load(path)
                if latest.get("status") in {"termination_requested", "uncertain", "cancelled"}:
                    SESSION_STORE.desktop_terminate_reviewed_host_shell(opened["session_id"])
                    latest.update(status="closed", session_id=opened["session_id"],
                                  expires_at=opened.get("expires_at"), completed_at=time.time())
                else:
                    latest.update(status="running", session_id=opened["session_id"],
                                  expires_at=opened.get("expires_at"),
                                  result={"terminal_mode": opened["terminal_mode"],
                                          "command_name": opened["command_name"],
                                          "shell": proposal["shell"],
                                          "distribution": proposal.get("distribution"),
                                          "interpreter_path": opened.get("interpreter_path"),
                                          "process_group_id": opened.get("process_group_id")})
                latest.setdefault("audit_events", []).append({
                    "at": time.time(), "event": "runtime_session_attached",
                    "session_id": opened["session_id"],
                    "shell": proposal["shell"],
                    "distribution": proposal.get("distribution"),
                    "interpreter_path": opened.get("interpreter_path"),
                })
                _save(path, latest)
        except Exception as exc:
            cleanup_uncertain = False
            try:
                from runtime.session_runtime import SESSION_STORE
                found = SESSION_STORE.find_reviewed_host_shell(
                    record["request_id"], record["conversation_number"]
                )
                if found is not None:
                    closed = SESSION_STORE.desktop_terminate_reviewed_host_shell(found["session_id"])
                    if closed.get("cleanup_verified") is False or closed.get("audit_complete") is False:
                        cleanup_uncertain = True
            except Exception:
                cleanup_uncertain = True
            with _record_lock(path):
                latest = _load(path)
                if cleanup_uncertain:
                    latest.update(status="uncertain", completed_at=time.time(),
                                  result={"message": "Host Shell launch cleanup could not be verified; inspect process state manually"})
                elif latest.get("status") == "termination_requested":
                    latest.update(status="cancelled", completed_at=time.time())
                else:
                    latest.update(status="failed", completed_at=time.time(),
                                  result={"error_type": type(exc).__name__, "message": str(exc)[:1000]})
                _save(path, latest)

    def _terminate_requested(self, path: Path) -> None:
        with _record_lock(path):
            record = _load(path)
            if record.get("status") != "termination_requested":
                return
            session_id = record.get("session_id")
            claim = path.with_suffix(".starting")
            if not session_id and claim.exists() and time.time() - claim.stat().st_mtime <= 60:
                return
            if not session_id:
                if claim.exists():
                    from runtime.session_runtime import SESSION_STORE
                    found = SESSION_STORE.find_reviewed_host_shell(
                        record["request_id"], record["conversation_number"]
                    )
                    if found is not None:
                        session_id = found["session_id"]
                    else:
                        record.update(status="uncertain", completed_at=time.time(),
                                      result={"message": "Launch outcome is uncertain; inspect Runtime before retrying"})
                        _save(path, record)
                        return
                else:
                    record.update(status="cancelled", completed_at=time.time())
                    _save(path, record)
                    return
        try:
            from runtime.session_runtime import SESSION_STORE
            closed = SESSION_STORE.desktop_terminate_reviewed_host_shell(session_id)
            if closed.get("cleanup_verified") is False or closed.get("audit_complete") is False:
                self._set_terminal(path, "uncertain", "Host Shell launcher closed, but one or more child-process cleanup checks were not verified",
                                   details={"cleanup_verified": False, "session_id": session_id,
                                            "audit_complete": closed.get("audit_complete"),
                                            "returncode": closed.get("returncode")})
            else:
                self._set_terminal(path, "closed", "Host Shell session terminated locally",
                                   details={"cleanup_verified": True, "session_id": session_id,
                                            "audit_complete": closed.get("audit_complete"),
                                            "returncode": closed.get("returncode")})
        except Exception as exc:
            self._set_terminal(path, "uncertain", f"Termination outcome requires inspection: {type(exc).__name__}")

    def _reconcile_running(self, path: Path) -> None:
        record = _load(path)
        from runtime.session_runtime import SESSION_STORE
        session = SESSION_STORE.find_reviewed_host_shell(record["request_id"], record["conversation_number"])
        if session is None:
            self._set_terminal(path, "uncertain", "Runtime cannot verify the original Host Shell process; never replay")
        elif session.get("audit_complete") is False:
            self._set_terminal(path, "uncertain", "Durable Shell audit is incomplete; inspect the local process state before reuse",
                               details={key: session.get(key) for key in (
                                   "session_id", "returncode", "cleanup_verified", "audit_complete", "shell",
                                   "distribution", "interpreter_path", "process_group_id")})
        elif session.get("cleanup_verified") is False:
            self._set_terminal(path, "uncertain", "Shell exited, but child-process cleanup could not be verified",
                               details={key: session.get(key) for key in (
                                   "session_id", "returncode", "cleanup_verified", "shell",
                                   "distribution", "interpreter_path", "process_group_id")})
        elif session["status"] in {"closed", "exited", "failed"}:
            self._set_terminal(path, session["status"], "Host Shell process is no longer running",
                               details={key: session.get(key) for key in (
                                   "session_id", "returncode", "cleanup_verified", "shell",
                                   "distribution", "interpreter_path", "process_group_id")})

    def _reconcile_starting(self, path: Path) -> None:
        record = _load(path)
        from runtime.session_runtime import SESSION_STORE
        session = SESSION_STORE.find_reviewed_host_shell(record["request_id"], record["conversation_number"])
        if session is None:
            self._set_terminal(path, "uncertain", "Runtime restart or launch outcome is uncertain; no automatic replay")
            return
        closed = SESSION_STORE.desktop_terminate_reviewed_host_shell(session["session_id"])
        if closed.get("cleanup_verified") is True and closed.get("audit_complete") is True:
            self._set_terminal(path, "closed", "Stale Host Shell launch was found and its process tree was terminated",
                               details={"session_id": session["session_id"], "cleanup_verified": True,
                                        "audit_complete": True, "returncode": closed.get("returncode")})
        else:
            self._set_terminal(path, "uncertain", "Stale Host Shell launch was terminated but cleanup or audit could not be verified",
                               details={"session_id": session["session_id"],
                                        "cleanup_verified": closed.get("cleanup_verified"),
                                        "audit_complete": closed.get("audit_complete"),
                                        "returncode": closed.get("returncode")})

    def _set_terminal(self, path: Path, status_value: str, message: str, *, details: dict | None = None) -> None:
        with _record_lock(path):
            record = _load(path)
            if record.get("status") not in {"approved", "running", "starting", "termination_requested", "uncertain"}:
                return
            result = dict(record.get("result") or {})
            result.update(details or {})
            result["message"] = message
            record.update(status=status_value, completed_at=time.time(), result=result)
            events = list(record.get("audit_events") or [])
            if len(events) < MAX_AUDIT_EVENTS:
                events.append({"at": record["completed_at"], "event": "runtime_terminal",
                               "status": status_value, "message": message, **(details or {})})
                record["audit_events"] = events
            else:
                record["audit_events_truncated"] = True
            _save(path, record)

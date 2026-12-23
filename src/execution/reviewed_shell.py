"""Desktop-reviewed native shell requests.

MCP may propose and observe a single exact command. The private Desktop may
decide once or authorize future identical proposals. No executable/semantic
policy or named-root permission is changed.
"""
from __future__ import annotations

import hashlib
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import unicodedata
from threading import RLock, Thread
from uuid import uuid4

from execution.process_controller import controlled_run, output_capture_info
from execution.shell_interpreters import SHELLS, ShellUnavailable, build_oneshot_launch, resolve_interpreter
from execution.runner_process_identity import current_process_identity, query_process_identity
from execution import shell_authorization
from host.workspace_manager import RootDefinition, RootPolicy, load_workspace_roots
from runtime.paths import data_root
from runtime.runtime_context import CURRENT, ExecutionContext, TaskCancelled

MAX_COMMAND = 10_000
MAX_PENDING = 16
MAX_RECORDS = 512
MAX_RECORD_BYTES = 256_000
REQUEST_TTL = 900
DECISION_CLAIM_GRACE_SECONDS = 15
IO_RETRY_ATTEMPTS = 12
IO_RETRY_DELAY_SECONDS = 0.025
# An open Windows receipt can outlast the normal I/O retries. The 19 waits
# total 4.75 seconds, within the in-flight decision claim grace period.
RECEIPT_REPLACE_ATTEMPTS = 20
RECEIPT_TTL = 7 * 24 * 3600
MAX_TIMEOUT = 3600
MAX_RULES = 32
MAX_RULE_BYTES = 2_000_000
MAX_AUTO_ACTIVE = 2
_ID = re.compile(r"[0-9a-f]{32}")
_LOCK = RLock()
_ACTIVE = {}


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _digest(value):
    return hashlib.sha256(_json(value)).hexdigest()


def _directory(root: Path):
    return root / "state" / "reviewed-shell"


def _path(root: Path, request_id: str):
    if not isinstance(request_id, str) or not _ID.fullmatch(request_id):
        raise ValueError("Invalid reviewed shell request ID")
    return _directory(root) / (request_id + ".json")


def _load(path: Path):
    value = None
    last_error = None
    for attempt in range(IO_RETRY_ATTEMPTS):
        try:
            if not path.is_file() or path.stat().st_size > MAX_RECORD_BYTES:
                raise ValueError("Reviewed shell request is unavailable")
            value = json.loads(path.read_text(encoding="utf-8"))
            break
        except PermissionError as exc:
            last_error = exc
            if attempt == IO_RETRY_ATTEMPTS - 1:
                raise
            time.sleep(IO_RETRY_DELAY_SECONDS * (attempt + 1))
    if value is None and last_error is not None:
        raise last_error
    if not isinstance(value, dict) or value.get("request_id") != path.stem:
        raise ValueError("Invalid reviewed shell record")
    return value


def receipt_errors(storage):
    errors = []
    for path in sorted(_directory(Path(storage)).glob("*.json")):
        try:
            _load(path)
        except (OSError, ValueError, KeyError, TypeError):
            errors.append({
                "record": path.name,
                "status": "unreadable",
                "message": "Reviewed Shell receipt is unreadable or corrupt; inspect local process state before reuse",
            })
    return errors


def _ensure_receipt_store_healthy(storage):
    errors = receipt_errors(storage)
    if errors:
        raise RuntimeError(errors[0]["message"] + f" ({errors[0]['record']})")


def _save(path: Path, value, *, create=False):
    raw = _json(value)
    if len(raw) > MAX_RECORD_BYTES:
        raise ValueError("Reviewed shell record exceeds storage budget")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".reviewed-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if create:
            # Cannot replace an existing request, including a terminal receipt.
            os.link(temporary, path)
        else:
            for attempt in range(RECEIPT_REPLACE_ATTEMPTS):
                try:
                    os.replace(temporary, path)
                    break
                except PermissionError:
                    if attempt == RECEIPT_REPLACE_ATTEMPTS - 1:
                        raise
                    time.sleep(IO_RETRY_DELAY_SECONDS * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)


def _write_exclusive_claim(path: Path, value: dict) -> None:
    """Publish a complete, durable one-time decision claim atomically."""
    raw = _json(value)
    if len(raw) > 4_096:
        raise ValueError("Reviewed Shell decision claim exceeds storage budget")
    fd, name = tempfile.mkstemp(prefix=".reviewed-decision-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _proposal(command, shell, cwd, root, timeout, distribution=None):
    if not isinstance(command, str) or not command.strip() or len(command) > MAX_COMMAND or "\x00" in command:
        raise ValueError("Command must be nonempty and bounded")
    if shell not in SHELLS:
        raise ValueError(f"Choose one of: {', '.join(SHELLS)}")
    if shell != "wsl" and distribution is not None:
        raise ValueError("distribution is only valid for WSL")
    interpreter = resolve_interpreter(shell, distribution)
    if not isinstance(cwd, str) or not cwd or not isinstance(root, str) or not root:
        raise ValueError("A working directory and authorized root are required")
    if root.casefold() == "pla":
        raise ValueError("Reviewed commands cannot start in the private PLA resource root")
    if type(timeout) is not int or not 1 <= timeout <= MAX_TIMEOUT:
        raise ValueError("timeout exceeds reviewed command limits")
    if any(unicodedata.category(ch) in {"Cc", "Cf", "Cs", "Zl", "Zp"} and ch not in "\r\n\t" for ch in command):
        raise ValueError("Command contains hidden control characters")
    proposal = {"cmd": command, "shell": shell, "cwd": cwd, "root": root, "timeout": timeout}
    if shell == "wsl":
        proposal["distribution"] = interpreter.distribution
    return proposal


def _validate_target(proposal, policy):
    target = policy.resolve(proposal["root"], proposal["cwd"], "execute").target
    if not target.is_dir():
        raise ValueError("Working directory is not available")
    return target


def _public(record):
    # Public result is evidence, not a local approval token. The request ID is
    # unguessable, and review digest is not accepted by any MCP executor.
    return {**{k: record[k] for k in ("request_id", "status", "created_at", "completed_at", "result", "authorization",
                                      "authorization_mode_at_request")
            if k in record},
            "audit_events": list(record.get("audit_events") or [])[-128:],
            "retry_safe": False}


def _prune_old_receipts(storage):
    """Bound retained command text/output; never erase an uncertain execution."""
    cutoff = time.time() - RECEIPT_TTL
    for path in _directory(storage).glob("*.json"):
        try:
            record = _load(path)
            claim = path.with_suffix(".decided")
            terminal = record.get("status") in {"completed", "rejected", "failed", "timeout", "cancelled"}
            expired_unclaimed = record.get("status") == "awaiting_local_review" and not claim.exists()
            if (terminal or expired_unclaimed) and record.get("completed_at", record["created_at"]) < cutoff:
                path.unlink()
                claim.unlink(missing_ok=True)
        except (ValueError, OSError, KeyError, TypeError):
            continue


def propose(*, cmd, shell="powershell", cwd=".", root="workspace", timeout=300, distribution=None,
            storage=None, policy=None):
    if storage is None:
        if os.environ.get("PLA_DESKTOP_RUNTIME") != "1":
            raise ValueError("Reviewed native commands require PLA Desktop")
        storage = data_root()
    from runtime.ownership import require_execution_owner
    conversation_owner = require_execution_owner()
    if policy is None:
        from tooling.local_tools import root_policy
        policy = root_policy(root)
    proposal = _proposal(cmd, shell, cwd, root, timeout, distribution)
    proposal["resolved_cwd"] = str(_validate_target(proposal, policy))
    authorization = shell_authorization.request_authorization(storage, root=root, shell=shell)
    # Always generate the opaque status handle locally; caller-chosen IDs are
    # not an authorization boundary and may be predictable across conversations.
    request_id = uuid4().hex
    target = _path(storage, request_id)
    digest = _digest(proposal)
    with _LOCK:
        _ensure_receipt_store_healthy(storage)
        # The store is bounded even if the caller never polls or approves.
        records = sorted(_directory(storage).glob("*.json"))
        if len(records) >= MAX_RECORDS:
            _prune_old_receipts(storage)
            records = sorted(_directory(storage).glob("*.json"))
        if len(records) >= MAX_RECORDS:
            raise RuntimeError("Reviewed shell receipt store is full; local maintenance is required")
        pending = list_pending(storage)
        if len(pending) >= MAX_PENDING:
            raise RuntimeError("Too many pending reviewed commands")
        created_at = time.time()
        record = {"request_id": request_id, "status": "awaiting_local_review",
                  "created_at": created_at, "proposal": proposal, "proposal_sha256": digest,
                  "conversation_number": conversation_owner,
                  **authorization,
                  "audit_events": [{"at": created_at, "event": "request_created",
                                    "shell": proposal["shell"], "distribution": proposal.get("distribution"),
                                    "root": proposal["root"], "cwd": proposal["cwd"],
                                    "owner": conversation_owner}]}
        _save(target, record, create=True)
    message = ("Proposal recorded under the local Shell trust policy; the Desktop Manager will verify that policy before execution."
               if authorization["authorization_mode_at_request"] in {"trusted", "unrestricted"}
               else "Proposal recorded. A matching Desktop-authorized exact rule may start it; otherwise review it locally. Poll status; resubmitting creates a distinct proposal.")
    return {**_public(record), "message": message}


def status(request_id, *, storage=None):
    if storage is None:
        if os.environ.get("PLA_DESKTOP_RUNTIME") != "1":
            raise ValueError("Reviewed native commands require PLA Desktop")
        storage = data_root()
    from runtime.ownership import current_execution_owner, owner_matches
    path = _path(storage, request_id)
    # A decision creates the durable `.decided` claim before atomically
    # publishing the new receipt status. Read under the same lock so callers
    # cannot mistake that short in-flight transition for a crashed/uncertain
    # decision. If the process really crashes after claiming, the lock is
    # released and the unchanged awaiting receipt still correctly reports
    # uncertain; no replay is permitted.
    with _LOCK:
        try:
            record = _load(path)
        except FileNotFoundError:
            raise PermissionError("Reviewed shell receipt unavailable") from None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise RuntimeError("Reviewed Shell receipt is unreadable or corrupt; do not replay the command") from exc
        if not owner_matches(record.get("conversation_number"), current_execution_owner()):
            raise PermissionError("Reviewed shell receipt unavailable")
        if record["status"] == "running":
            owner = record.get("owner")
            actual = query_process_identity(owner.get("process_id")) if isinstance(owner, dict) else None
            if owner is None or actual != owner:
                return {**_public(record), "status": "uncertain", "message": "Desktop owner is no longer verifiable; inspect effects manually, do not replay"}
        claim_path = path.with_suffix(".decided")
        if record["status"] == "awaiting_local_review" and claim_path.exists():
            # The Desktop Manager and Runtime are separate processes, so the
            # in-process RLock cannot cover the short interval between the
            # exclusive decision claim and the atomic receipt update. A
            # process-identity-bound claim distinguishes an in-flight local
            # decision from a crashed manager without ever replaying it.
            try:
                if claim_path.stat().st_size > 4_096:
                    raise ValueError("decision claim exceeds size limit")
                claim = json.loads(claim_path.read_text(encoding="utf-8"))
                owner = claim.get("owner") if isinstance(claim, dict) else None
                claimed_at = claim.get("claimed_at") if isinstance(claim, dict) else None
                valid_claim = (
                    claim.get("version") in {1, 2}
                    and claim.get("proposal_sha256") == record.get("proposal_sha256")
                    and isinstance(owner, dict)
                    and set(owner) == {"process_id", "creation_time_100ns", "image_path"}
                    and type(claimed_at) in {int, float}
                    and 0 <= time.time() - claimed_at <= DECISION_CLAIM_GRACE_SECONDS
                    and (claim.get("version") == 1 or (
                        claim.get("authorization") in {"desktop_trusted_policy", "desktop_unrestricted_policy"}
                        and claim.get("policy_sha256") == record.get("authorization_policy_sha256_at_request")
                        and claim.get("grant_id") == record.get("authorization_grant_id_at_request")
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
            return {**_public(record), "status": "uncertain", "message": "Decision was claimed but outcome is unavailable; do not replay"}
        if record["status"] == "awaiting_local_review" and time.time() - record["created_at"] > REQUEST_TTL:
            return {**_public(record), "status": "expired"}
        return _public(record)


def list_pending(storage):
    result = []
    for path in sorted(_directory(storage).glob("*.json")):
        try:
            record = _load(path)
            if record["status"] == "awaiting_local_review" and not path.with_suffix(".decided").exists() and time.time() - record["created_at"] <= REQUEST_TTL:
                result.append(record)
        except (ValueError, OSError, KeyError, TypeError):
            continue
        if len(result) >= MAX_PENDING:
            break
    return result


def _rules_path(storage):
    return storage / "config" / "reviewed_shell_permissions.json"


def rule_snapshot(storage):
    """Private Desktop-only configuration; malformed policy never authorizes."""
    path = _rules_path(storage)
    if not path.exists():
        return {"version": 1, "rules": [], "config_sha256": None}
    if not path.is_file() or path.stat().st_size > MAX_RULE_BYTES:
        raise ValueError("Invalid reviewed shell permission store")
    raw = path.read_bytes()
    value = json.loads(raw)
    if not isinstance(value, dict) or set(value) != {"version", "rules"} or value["version"] != 1:
        raise ValueError("Invalid reviewed shell permission store")
    rules = value["rules"]
    if not isinstance(rules, list) or len(rules) > MAX_RULES:
        raise ValueError("Invalid reviewed shell permissions")
    seen = set()
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != {"rule_id", "proposal", "granted_at"}:
            raise ValueError("Invalid reviewed shell permission entry")
        proposal = rule["proposal"]
        old_fields = {"cmd", "shell", "cwd", "root", "timeout", "resolved_cwd"}
        if not isinstance(proposal, dict) or frozenset(proposal) not in {frozenset(old_fields), frozenset(old_fields | {"distribution"})}:
            raise ValueError("Invalid reviewed shell permission proposal")
        _proposal(proposal["cmd"], proposal["shell"], proposal["cwd"], proposal["root"],
                  proposal["timeout"], proposal.get("distribution"))
        if not isinstance(proposal["resolved_cwd"], str) or not Path(proposal["resolved_cwd"]).is_absolute():
            raise ValueError("Invalid reviewed shell permission directory")
        if rule["rule_id"] != _digest(proposal) or rule["rule_id"] in seen:
            raise ValueError("Invalid or duplicate reviewed shell permission digest")
        if type(rule["granted_at"]) not in {float, int} or not 0 < rule["granted_at"] <= time.time():
            raise ValueError("Invalid reviewed shell permission timestamp")
        seen.add(rule["rule_id"])
    return {"version": 1, "rules": rules, "config_sha256": hashlib.sha256(raw).hexdigest()}


def _save_rules(storage, rules):
    raw = _json({"version": 1, "rules": rules})
    if len(raw) > MAX_RULE_BYTES:
        raise ValueError("Reviewed shell permissions exceed storage budget")
    path = _rules_path(storage)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".shell-rules-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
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


def grant_exact_rule(storage, resources, workspace_config, *, request_id, expected_sha256, config_sha256):
    """Desktop user explicitly authorizes future byte-identical proposals only."""
    with _LOCK:
        before = rule_snapshot(storage)
        if before["config_sha256"] != config_sha256:
            raise ValueError("Reviewed shell permissions changed; refresh")
        path = _path(storage, request_id)
        record = _load(path)
        proposal = record["proposal"]
        if (record["status"] != "awaiting_local_review" or path.with_suffix(".decided").exists() or
                time.time() - record["created_at"] > REQUEST_TTL):
            raise ValueError("Only a current pending proposal can be authorized")
        if expected_sha256 != record["proposal_sha256"] or expected_sha256 != _digest(proposal):
            raise ValueError("Proposal changed after review; refresh")
        if str(_validate_target(proposal, _desktop_policy(storage, resources, workspace_config))) != proposal["resolved_cwd"]:
            raise ValueError("Working directory changed after review")
        rules = [r for r in before["rules"] if r["rule_id"] != expected_sha256]
        if len(rules) >= MAX_RULES:
            raise ValueError("Reviewed shell permission limit reached")
        rules.append({"rule_id": expected_sha256, "proposal": proposal, "granted_at": time.time()})
        _save_rules(storage, rules)
        return rule_snapshot(storage)


def revoke_exact_rule(storage, *, rule_id, config_sha256):
    with _LOCK:
        before = rule_snapshot(storage)
        if before["config_sha256"] != config_sha256:
            raise ValueError("Reviewed shell permissions changed; refresh")
        rules = [r for r in before["rules"] if r["rule_id"] != rule_id]
        if len(rules) == len(before["rules"]):
            raise ValueError("Reviewed shell permission no longer exists")
        _save_rules(storage, rules)
        return rule_snapshot(storage)


def dispatch_exact_rules(storage, resources, workspace_config):
    """Manager tick: only new matching requests, never old requests or replays."""
    with _LOCK:
        if sum(owner == storage.resolve() for owner, _ in _ACTIVE) >= MAX_AUTO_ACTIVE:
            return None
        try:
            rules = {r["rule_id"]: r for r in rule_snapshot(storage)["rules"]}
            if not rules:
                return None
            _ensure_receipt_store_healthy(storage)
        except (ValueError, OSError, RuntimeError, TypeError, KeyError):
            return None
        from runtime.ownership import valid_owner
        for record in list_pending(storage):
            if not valid_owner(record.get("conversation_number")):
                continue
            rule = rules.get(record.get("proposal_sha256"))
            if (rule is None or record.get("proposal") != rule["proposal"] or
                    record["created_at"] <= rule["granted_at"]):
                continue
            try:
                return desktop_decide(storage, resources, workspace_config,
                    request_id=record["request_id"], expected_sha256=rule["rule_id"],
                    approve=True, authorization="exact_rule")
            except (ValueError, OSError, RuntimeError):
                # Revoked/moved root, invalid shell, duplicate claim: no automatic launch.
                continue
        return None


def _desktop_policy(storage, resources, workspace_config):
    roots = load_workspace_roots(workspace_config, resources)
    # Reject overlaps independently of Runtime environment variables.
    private = storage.resolve()
    for definition in roots.values():
        other = definition.path.resolve()
        if other == private or other in private.parents or private in other.parents:
            raise ValueError("Configured root overlaps private Desktop data")
    return RootPolicy({"workspace": RootDefinition("workspace", storage / "workspace"),
                       "pla": RootDefinition("pla", resources, write=False, execute=False), **roots})


def _shell_argv(shell, cmd, distribution=None):
    """Build the AppContainer PowerShell adapter or preflight a fixed interpreter.

    Reviewed Host execution uses ShellLaunch below. The AppContainer sandbox
    retains its separate disposable-script adapter, but resolves PowerShell
    through the same interpreter registry and never uses shell=True.
    """
    if os.name != "nt":
        raise RuntimeError("Reviewed native commands currently require Windows")
    try:
        interpreter = resolve_interpreter(shell, distribution)
    except ShellUnavailable as exc:
        # Preserve the established AppContainer project API's validation type;
        # MCP Host Shell requests surface the richer ShellUnavailable directly.
        raise ValueError(str(exc)) from exc
    if interpreter.executable is None:
        raise RuntimeError(interpreter.diagnostic or f"{shell} is unavailable")
    if shell in {"powershell", "pwsh"}:
        preamble = (
            "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
            "$OutputEncoding=[Console]::OutputEncoding; "
        )
        encoded = base64.b64encode((preamble + cmd).encode("utf-16-le")).decode("ascii")
        return [str(interpreter.executable), "-NoLogo", "-NoProfile", "-NonInteractive",
                "-EncodedCommand", encoded]
    return [str(interpreter.executable)]


def _run_reviewed(path, record, target, context, key, storage):
    token = CURRENT.set(context)
    job = None
    launch = None
    shell_cleanup_verified = True
    shell_cleanup_attempted = False

    def terminate_shell_launch():
        nonlocal shell_cleanup_verified, shell_cleanup_attempted
        if launch is None or launch.terminate is None:
            return
        shell_cleanup_attempted = True
        try:
            launch.terminate()
        except Exception:
            shell_cleanup_verified = False
            raise

    try:
        if os.name != "nt":
            raise RuntimeError("Windows Desktop required")
        import ctypes
        if ctypes.windll.shell32.IsUserAnAdmin():
            raise RuntimeError("Reviewed shell execution is disabled in elevated Desktop")
        from runtime.session_runtime import _WindowsKillOnCloseJob
        job = _WindowsKillOnCloseJob()
        proposal = record["proposal"]
        authorization = record.get("authorization", "local_review")
        if authorization in {"desktop_trusted_policy", "desktop_unrestricted_policy"}:
            mode = "trusted" if authorization == "desktop_trusted_policy" else "unrestricted"
            shell_authorization.assert_policy_current(
                storage, mode=mode,
                policy_sha256=record.get("authorization_policy_sha256"),
                grant_id=record.get("authorization_grant_id"),
                root=proposal["root"], shell=proposal["shell"],
            )
        elif authorization not in {"local_review", "exact_rule"}:
            raise PermissionError("Reviewed Shell authorization source is invalid")
        launch = build_oneshot_launch(
            proposal["shell"], proposal["cmd"], target,
            distribution=proposal.get("distribution"),
            temp_dir=Path(storage) / "state" / "host-shell-once",
            timeout=proposal["timeout"],
        )
        record.setdefault("audit_events", []).append({
            "at": time.time(), "event": "runtime_started", "shell": proposal["shell"],
            "distribution": proposal.get("distribution"), "interpreter_path": str(launch.interpreter.executable),
            "cwd": str(launch.cwd), "command_sha256": hashlib.sha256(proposal["cmd"].encode("utf-8")).hexdigest(),
        })
        _save(path, record)
        completed = controlled_run(launch.argv, cwd=launch.cwd, env=launch.env,
                                   timeout=record["proposal"]["timeout"], text=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                   on_spawn=job.assign, observe_output=False,
                                   on_terminate=terminate_shell_launch if launch.terminate else None)
        capture = output_capture_info(completed.stdout, completed.stderr)
        record.update(status="cancelled" if context.cancelled.is_set() else ("completed" if completed.returncode == 0 and capture["status"] == "complete" else "failed"),
                      result={"returncode": completed.returncode, "stdout": str(completed.stdout),
                              "stderr": str(completed.stderr), "output_capture": capture,
                              "stdout_original_length": getattr(completed.stdout, "original_length", len(completed.stdout)),
                              "stderr_original_length": getattr(completed.stderr, "original_length", len(completed.stderr))})
    except subprocess.TimeoutExpired as exc:
        record.update(status="timeout", result={"stdout": str(exc.stdout or ""), "stderr": str(exc.stderr or ""),
                                                "message": "Timeout; earlier effects are not rolled back"})
    except TaskCancelled as exc:
        record.update(status="cancelled", result={"message": str(exc)})
    except Exception as exc:
        record.update(status="failed", result={"error": type(exc).__name__, "message": str(exc)[:1000]})
    finally:
        if launch is not None and launch.terminate is not None and not shell_cleanup_attempted:
            try:
                terminate_shell_launch()
            except Exception:
                pass
        if launch is not None and launch.cleanup is not None:
            try:
                launch.cleanup()
            except OSError:
                pass
        job_cleanup_verified = job.terminate_and_verify() if job is not None else True
        cleanup_verified = shell_cleanup_verified and job_cleanup_verified
        result = dict(record.get("result") or {})
        result.update({"cleanup_verified": cleanup_verified,
                       "shell_cleanup_verified": shell_cleanup_verified,
                       "job_cleanup_verified": job_cleanup_verified})
        record["result"] = result
        if not cleanup_verified:
            record["status"] = "uncertain"
            result["message"] = "Shell process-tree cleanup could not be verified; inspect local processes before another request"
        CURRENT.reset(token)
        try:
            record["completed_at"] = time.time()
            result = record.get("result") or {}
            record.setdefault("audit_events", []).append({
                "at": record["completed_at"], "event": "runtime_finished", "status": record.get("status"),
                "returncode": result.get("returncode"),
                "stdout_sha256": hashlib.sha256(str(result.get("stdout", "")).encode("utf-8")).hexdigest(),
                "stderr_sha256": hashlib.sha256(str(result.get("stderr", "")).encode("utf-8")).hexdigest(),
                "error": result.get("error"), "message": result.get("message"),
                "cleanup_verified": cleanup_verified,
                "shell_cleanup_verified": shell_cleanup_verified,
                "job_cleanup_verified": job_cleanup_verified,
            })
            _save(path, record)
        finally:
            with _LOCK:
                _ACTIVE.pop(key, None)


def cancel_active(storage):
    """Desktop shutdown cancels only contexts actually owned by this process."""
    base = storage.resolve()
    with _LOCK:
        contexts = [context for (owner, _), context in _ACTIVE.items() if owner == base]
    for context in contexts:
        context.cancel()
    return len(contexts)


def cancel_policy_authorized_active(storage):
    """Revoke currently running Trusted/Unrestricted one-shot commands on a local mode change."""
    base = storage.resolve()
    with _LOCK:
        active = [(request_id, context) for (owner, request_id), context in _ACTIVE.items() if owner == base]
    cancelled = 0
    for request_id, context in active:
        try:
            record = _load(_path(base, request_id))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if record.get("authorization") in {"desktop_trusted_policy", "desktop_unrestricted_policy"}:
            context.cancel()
            cancelled += 1
    return cancelled


def desktop_decide(storage, resources, workspace_config, *, request_id, expected_sha256, approve,
                   authorization="local_review", authorization_policy_sha256=None,
                   authorization_grant_id=None):
    """Private Desktop RPC only. Approval binds the reviewed immutable proposal."""
    if type(approve) is not bool:
        raise ValueError("A local approval decision is required")
    path = _path(storage, request_id)
    with _LOCK:
        record = _load(path)
        proposal = record["proposal"]
        if (record["status"] != "awaiting_local_review" or
                time.time() - record["created_at"] > REQUEST_TTL):
            raise ValueError("Proposal is no longer pending; never replay")
        if expected_sha256 != record.get("proposal_sha256") or expected_sha256 != _digest(proposal):
            raise ValueError("Proposal changed after review; refresh")
        policy_mode = None
        if authorization in {"desktop_trusted_policy", "desktop_unrestricted_policy"}:
            policy_mode = "trusted" if authorization == "desktop_trusted_policy" else "unrestricted"
            if not approve:
                raise ValueError("Policy-backed authorization cannot be used to reject a proposal")
            shell_authorization.assert_policy_current(
                storage, mode=policy_mode, policy_sha256=authorization_policy_sha256,
                grant_id=authorization_grant_id, root=proposal["root"], shell=proposal["shell"],
            )
            if (record.get("authorization_mode_at_request") != policy_mode or
                    record.get("authorization_policy_sha256_at_request") != authorization_policy_sha256 or
                    record.get("authorization_grant_id_at_request") != authorization_grant_id):
                raise PermissionError("Shell request was not created under the current local trust grant")
        elif authorization not in {"local_review", "exact_rule"} or authorization_policy_sha256 is not None or authorization_grant_id is not None:
            raise ValueError("Unsupported Shell authorization source")
        clean = _proposal(proposal["cmd"], proposal["shell"], proposal["cwd"],
                          proposal["root"], proposal["timeout"], proposal.get("distribution"))
        if approve:
            target = _validate_target(clean, _desktop_policy(storage, resources, workspace_config))
            if str(target) != proposal["resolved_cwd"]:
                raise ValueError("Working directory changed after review")
            argv = (_shell_argv(clean["shell"], clean["cmd"]) if clean.get("distribution") is None
                    else _shell_argv(clean["shell"], clean["cmd"], clean["distribution"]))
        # A durable exclusive claim prevents concurrent manager instances from
        # starting the same command twice. A crash after claim is never replayed.
        claim = path.with_suffix(".decided")
        decision_owner = current_process_identity()
        claimed_at = time.time()
        claim_record = {
            "version": 2 if policy_mode else 1,
            "proposal_sha256": expected_sha256,
            "claimed_at": claimed_at,
            "owner": decision_owner,
        }
        if policy_mode:
            claim_record.update({
                "authorization": authorization,
                "policy_sha256": authorization_policy_sha256,
                "grant_id": authorization_grant_id,
            })
        try:
            _write_exclusive_claim(claim, claim_record)
        except FileExistsError as exc:
            raise ValueError("Proposal was already decided; never replay") from exc
        if not approve:
            completed_at = time.time()
            record.update(status="rejected", completed_at=completed_at)
            record.setdefault("audit_events", []).append({"at": completed_at, "event": "desktop_rejected"})
            _save(path, record)
            return _public(record)
        record.update(status="running", approved_at=claimed_at, owner=decision_owner, authorization=authorization)
        if policy_mode:
            record["authorization_policy_sha256"] = authorization_policy_sha256
            record["authorization_grant_id"] = authorization_grant_id
        record.setdefault("audit_events", []).append({
            "at": record["approved_at"],
            "event": ("desktop_trusted_policy_authorized" if policy_mode == "trusted" else
                      "desktop_unrestricted_policy_authorized" if policy_mode == "unrestricted" else
                      "desktop_approved"),
            "approval_source": authorization, "proposal_sha256": expected_sha256,
            "policy_sha256": authorization_policy_sha256,
            "grant_id": authorization_grant_id,
        })
        _save(path, record)
        # Never automatically replay a running receipt after Desktop restart.
        key = (storage.resolve(), request_id)
        context = ExecutionContext(observer=lambda *_: None)
        _ACTIVE[key] = context
        try:
            Thread(target=_run_reviewed, args=(path, record, target, context, key, storage), daemon=True,
                   name="pla-reviewed-shell-" + request_id[:8]).start()
        except Exception:
            _ACTIVE.pop(key, None)
            record.update(status="failed", completed_at=time.time(), result={"message": "Command worker did not start"})
            _save(path, record)
            raise
        return _public(record)


def dispatch_policy_authorized(storage, resources, workspace_config):
    """Desktop Manager tick: start only requests captured under the current local trust grant."""
    storage = Path(storage)
    policy = shell_authorization.snapshot(storage)
    mode = policy["effective_mode"]
    if mode not in {"trusted", "unrestricted"}:
        return None
    with _LOCK:
        if sum(owner == storage.resolve() for owner, _ in _ACTIVE) >= MAX_AUTO_ACTIVE:
            return None
    from runtime.ownership import valid_owner
    source = f"desktop_{mode}_policy"
    for record in list_pending(storage):
        if not valid_owner(record.get("conversation_number")):
            continue
        if (record.get("authorization_mode_at_request") != mode or
                record.get("authorization_policy_sha256_at_request") != policy["config_sha256"] or
                record.get("authorization_grant_id_at_request") != policy["grant_id"]):
            continue
        proposal = record["proposal"]
        try:
            shell_authorization.assert_policy_current(
                storage, mode=mode, policy_sha256=policy["config_sha256"],
                grant_id=policy["grant_id"], root=proposal["root"], shell=proposal["shell"],
            )
            return desktop_decide(
                storage, resources, workspace_config,
                request_id=record["request_id"], expected_sha256=record["proposal_sha256"],
                approve=True, authorization=source,
                authorization_policy_sha256=policy["config_sha256"],
                authorization_grant_id=policy["grant_id"],
            )
        except (ValueError, OSError, RuntimeError, PermissionError):
            # Scope changes, expired grants, corrupt receipts and changed roots
            # are never converted into automatic execution.
            continue
    return None


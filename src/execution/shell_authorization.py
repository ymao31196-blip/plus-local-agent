"""Desktop-owned authorization policy shared by one-shot and interactive Shells.

The public MCP surface can create and observe proposals, but it cannot change
this policy. Only the private Desktop Manager RPC calls ``set_policy``. The
policy controls whether a newly created request needs local review; it never
changes the OS identity, creates a sandbox, or grants administrator rights.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time
from uuid import uuid4

from execution.shell_interpreters import SHELLS


POLICY_VERSION = 1
POLICY_FILENAME = "host_shell_authorization.json"
TRUST_DURATIONS = (900, 3600, 28800)
MAX_POLICY_BYTES = 16_384
_FIELDS = {
    "version", "mode", "changed_at", "changed_by", "grant_id",
    "expires_at", "allowed_roots", "allowed_shells",
}
_ROOT_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")


def _path(storage: str | Path) -> Path:
    return Path(storage) / "config" / POLICY_FILENAME


def _canonical(value: dict) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _digest(raw: bytes | None) -> str | None:
    return hashlib.sha256(raw).hexdigest() if raw is not None else None


def _is_reparse_point(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & 0x400)


def _validate_roots(value) -> list[str]:
    if (not isinstance(value, list) or not value or len(value) > 128 or
            any(not isinstance(item, str) or not _ROOT_NAME.fullmatch(item) or
                item.casefold() == "pla"
                for item in value) or len(value) != len(set(value))):
        raise ValueError("Trusted Shell mode requires unique configured workspace roots")
    return sorted(value)


def snapshot(storage: str | Path) -> dict:
    """Return the validated local policy; missing policy means Reviewed."""
    path = _path(storage)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {
            "version": POLICY_VERSION, "mode": "reviewed", "changed_at": None,
            "changed_by": "default", "grant_id": None, "expires_at": None,
            "allowed_roots": [], "allowed_shells": [], "config_sha256": None,
            "expired": False, "effective_mode": "reviewed", "remaining_seconds": None,
        }
    if _is_reparse_point(path) or not stat.S_ISREG(info.st_mode) or info.st_size > MAX_POLICY_BYTES:
        raise RuntimeError("Host Shell authorization policy is unavailable or exceeds its size limit")
    try:
        raw = path.read_bytes()
        value = json.loads(raw)
    except (OSError, ValueError, UnicodeError) as exc:
        raise RuntimeError("Host Shell authorization policy is unreadable; Shell execution is blocked until local repair") from exc
    if not isinstance(value, dict) or set(value) != _FIELDS or value.get("version") != POLICY_VERSION:
        raise RuntimeError("Host Shell authorization policy is invalid; Shell execution is blocked until local repair")
    mode = value.get("mode")
    if not isinstance(mode, str) or mode not in {"reviewed", "trusted", "unrestricted"}:
        raise RuntimeError("Host Shell authorization mode is invalid; Shell execution is blocked")
    changed_at = value.get("changed_at")
    if type(changed_at) not in {int, float} or not 0 < changed_at <= time.time() + 60:
        raise RuntimeError("Host Shell authorization timestamp is invalid; Shell execution is blocked")
    if value.get("changed_by") != "desktop_local_ui":
        raise RuntimeError("Host Shell authorization does not have a Desktop-local origin")
    grant_id = value.get("grant_id")
    if not isinstance(grant_id, str) or len(grant_id) != 32 or any(ch not in "0123456789abcdef" for ch in grant_id):
        raise RuntimeError("Host Shell authorization grant ID is invalid")
    roots = value.get("allowed_roots")
    shells = value.get("allowed_shells")
    if mode == "reviewed":
        if value.get("expires_at") is not None or roots != [] or shells != []:
            raise RuntimeError("Reviewed Shell policy contains unexpected trust grants")
    elif mode == "trusted":
        expires_at = value.get("expires_at")
        if type(expires_at) not in {int, float} or expires_at <= changed_at:
            raise RuntimeError("Trusted Shell expiry is invalid")
        duration = int(expires_at - changed_at)
        if duration not in TRUST_DURATIONS:
            raise RuntimeError("Trusted Shell duration is invalid")
        _validate_roots(roots)
        if not isinstance(shells, list) or shells != sorted(SHELLS):
            raise RuntimeError("Trusted Shell interpreter grant is invalid")
    else:
        if value.get("expires_at") is not None or roots != [] or shells != sorted(SHELLS):
            raise RuntimeError("Unrestricted Shell policy is invalid")
    expired = mode == "trusted" and time.time() >= value["expires_at"]
    remaining = max(0, int(value["expires_at"] - time.time())) if mode == "trusted" else None
    return {
        **value, "config_sha256": _digest(raw), "expired": expired,
        "effective_mode": "reviewed" if expired else mode,
        "remaining_seconds": remaining,
    }


def _atomic_write(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if _is_reparse_point(path.parent):
        raise RuntimeError("Host Shell authorization directory must not be a reparse point")
    fd, name = tempfile.mkstemp(prefix=".host-shell-policy-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(8):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(0.025 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)


def set_policy(storage: str | Path, *, mode: str, expected_sha256: str | None,
               duration_seconds: int | None = None, allowed_roots: list[str] | None = None,
               confirm_unrestricted: bool = False) -> dict:
    """Change policy from the private Desktop Manager path only."""
    before = snapshot(storage)
    if expected_sha256 != before["config_sha256"]:
        raise ValueError("Host Shell authorization changed; refresh the Desktop policy before updating")
    if not isinstance(mode, str) or mode not in {"reviewed", "trusted", "unrestricted"}:
        raise ValueError("Choose Reviewed, Trusted or Unrestricted Shell mode")
    now = time.time()
    payload = {
        "version": POLICY_VERSION,
        "mode": mode,
        "changed_at": now,
        "changed_by": "desktop_local_ui",
        "grant_id": uuid4().hex,
        "expires_at": None,
        "allowed_roots": [],
        "allowed_shells": [],
    }
    if mode == "trusted":
        if type(duration_seconds) is not int or duration_seconds not in TRUST_DURATIONS:
            raise ValueError("Trusted Shell duration must be 15 minutes, 1 hour or 8 hours")
        payload["expires_at"] = now + duration_seconds
        payload["allowed_roots"] = _validate_roots(allowed_roots)
        payload["allowed_shells"] = sorted(SHELLS)
    elif mode == "unrestricted":
        if confirm_unrestricted is not True:
            raise ValueError("Unrestricted Shell requires explicit confirmation in PLA Desktop")
        payload["allowed_shells"] = sorted(SHELLS)
    elif duration_seconds is not None or allowed_roots is not None or confirm_unrestricted:
        raise ValueError("Reviewed Shell mode does not accept trust-grant parameters")
    _atomic_write(_path(storage), _canonical(payload))
    return snapshot(storage)


def repair_to_reviewed(storage: str | Path) -> dict:
    """Explicit local Desktop recovery from a corrupt policy; always fails closed to Reviewed."""
    now = time.time()
    payload = {
        "version": POLICY_VERSION, "mode": "reviewed", "changed_at": now,
        "changed_by": "desktop_local_ui", "grant_id": uuid4().hex,
        "expires_at": None, "allowed_roots": [], "allowed_shells": [],
    }
    _atomic_write(_path(storage), _canonical(payload))
    return snapshot(storage)


def request_authorization(storage: str | Path, *, root: str, shell: str) -> dict:
    """Capture the policy identity when an MCP request is created.

    Requests created before a later policy change are never retroactively
    auto-authorized. Out-of-scope Trusted requests fall back to Reviewed.
    """
    policy = snapshot(storage)
    mode = policy["effective_mode"]
    if mode == "trusted" and (root not in policy["allowed_roots"] or shell not in policy["allowed_shells"]):
        mode = "reviewed"
    return {
        "authorization_mode_at_request": mode,
        "authorization_policy_sha256_at_request": policy["config_sha256"],
        "authorization_grant_id_at_request": policy["grant_id"] if mode in {"trusted", "unrestricted"} else None,
    }


def assert_policy_current(storage: str | Path, *, mode: str, policy_sha256: str,
                          grant_id: str | None, root: str, shell: str) -> dict:
    """Revalidate a local auto-authorization at the last possible moment."""
    policy = snapshot(storage)
    if (mode not in {"trusted", "unrestricted"} or
            policy["effective_mode"] != mode or
            policy["config_sha256"] != policy_sha256 or
            policy["grant_id"] != grant_id):
        raise PermissionError("Host Shell local trust policy changed or expired before execution")
    if mode == "trusted" and (root not in policy["allowed_roots"] or shell not in policy["allowed_shells"]):
        raise PermissionError("Host Shell request is outside the locally trusted roots or interpreters")
    return policy

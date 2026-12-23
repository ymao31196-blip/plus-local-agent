"""Trusted execution principals, separate from attribution telemetry.

A local in-process caller is a distinct principal; remote requests must bind
an authenticated principal or explicitly bind None. NULL historical owners
are never considered owned. Never accept principal values from tool arguments.
"""
from contextvars import ContextVar
from hashlib import sha256

LOCAL_OWNER = -1
_UNBOUND = object()
CURRENT_EXECUTION_OWNER = ContextVar("pla_execution_owner", default=_UNBOUND)


def valid_owner(owner):
    return type(owner) is int and -(2**63) < owner < 2**63 and owner != 0


def current_execution_owner():
    owner = CURRENT_EXECUTION_OWNER.get()
    if owner is _UNBOUND:
        # Embedded Python callers and workers with explicitly set attribution.
        from runtime.conversation_activity import current_conversation_number
        owner = current_conversation_number() or LOCAL_OWNER
    return owner if valid_owner(owner) else None


def require_execution_owner():
    owner = current_execution_owner()
    if owner is None:
        raise PermissionError("Authenticated execution owner required")
    return owner


def owner_matches(stored, caller):
    return valid_owner(stored) and valid_owner(caller) and stored == caller


def web_execution_owner(token, origin):
    # API bearer verification and origin policy must precede this derivation.
    # Negative range is separate from ChatGPT conversation registry IDs and -1.
    raw = sha256(("pla-web-owner-v1\0" + token + "\0" + origin).encode()).digest()
    return -(2 + int.from_bytes(raw[:7], "big"))

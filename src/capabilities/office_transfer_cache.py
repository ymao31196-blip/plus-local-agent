"""Bounded, runtime-local Office transfer cache.

An opaque bearer token isolates one transfer namespace. No disk persistence,
global key enumeration, or dependency on ephemeral Office MCP subprocesses.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
import secrets
import threading
import time
from typing import Any, Callable

CACHE_TOOLS = frozenset({
    "office.wps_cache_data", "office.wps_get_cached_data",
    "office.wps_list_cache", "office.wps_clear_cache",
})


@dataclass
class _Entry:
    payload: bytes
    app_type: str
    cached_at: float


@dataclass
class _Scope:
    expires: float
    entries: dict[str, _Entry] = field(default_factory=dict)


class OfficeTransferCache:
    TTL_SECONDS = 1800
    MAX_SCOPES = 32
    MAX_ENTRIES = 64
    MAX_SCOPE_BYTES = 1_048_576

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._scopes: dict[str, _Scope] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _key(value: Any) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > 128 or "\x00" in value:
            raise ValueError("Cache key must be non-empty and at most 128 characters")
        return value

    def execute(self, capability_id: str, args: dict[str, Any]) -> dict[str, Any]:
        if capability_id not in CACHE_TOOLS:
            raise ValueError("Unknown Office cache operation")
        with self._lock:
            now = self._clock()
            for token, scope in list(self._scopes.items()):
                if now >= scope.expires:
                    del self._scopes[token]
            token = args.get("cache_id")
            create = capability_id == "office.wps_cache_data" and "cache_id" not in args
            if create:
                if len(self._scopes) >= self.MAX_SCOPES:
                    raise ValueError("Office transfer cache capacity reached; clear an existing scope or wait for expiry")
                token = secrets.token_urlsafe(32)
                while token in self._scopes:
                    token = secrets.token_urlsafe(32)
                scope = _Scope(now + self.TTL_SECONDS)
            else:
                if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
                    raise ValueError("Use the cache_id returned by wps_cache_data")
                scope = self._scopes.get(token)
                if scope is None:
                    raise ValueError("Office transfer cache is unknown or expired; create a new scope")
            remaining = max(0, int(scope.expires - now))
            if capability_id == "office.wps_cache_data":
                key = self._key(args.get("key"))
                data = args.get("data")
                if not isinstance(data, dict):
                    raise ValueError("Cache data must be a JSON object")
                app = args.get("appType", "unknown")
                if app not in {"unknown", "wps", "et", "wpp"}:
                    raise ValueError("Invalid cache source appType")
                try:
                    payload = json.dumps(data, ensure_ascii=False, allow_nan=False,
                                         separators=(",", ":")).encode("utf-8")
                except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
                    raise ValueError("Cache data must be finite UTF-8 JSON") from exc
                previous = scope.entries.get(key)
                total = sum(len(e.payload) for e in scope.entries.values())
                if previous is not None:
                    total -= len(previous.payload)
                if total + len(payload) > self.MAX_SCOPE_BYTES or (
                    previous is None and len(scope.entries) >= self.MAX_ENTRIES
                ):
                    raise ValueError("Office transfer cache scope capacity exceeded; no value added or replaced")
                scope.entries[key] = _Entry(payload, app, time.time())
                if create:
                    self._scopes[token] = scope
                return {"success": True, "cache_id": token, "key": key,
                        "replaced": previous is not None, "cacheSize": len(scope.entries),
                        "expires_in_seconds": remaining, "persistence": "runtime_memory"}
            if capability_id == "office.wps_get_cached_data":
                key = self._key(args.get("key"))
                entry = scope.entries.get(key)
                if entry is None:
                    raise ValueError("Cache key not found in this scope")
                return {"success": True, "key": key, "data": json.loads(entry.payload),
                        "appType": entry.app_type, "cachedAtUnix": entry.cached_at,
                        "expires_in_seconds": remaining}
            if capability_id == "office.wps_list_cache":
                return {"success": True, "count": len(scope.entries),
                        "caches": [{"key": key, "appType": e.app_type, "cachedAtUnix": e.cached_at}
                                   for key, e in scope.entries.items()],
                        "expires_in_seconds": remaining}
            if "key" in args:
                key = self._key(args["key"])
                return {"success": True, "removed": scope.entries.pop(key, None) is not None}
            count = len(scope.entries)
            del self._scopes[token]
            return {"success": True, "removed_scope": True, "removed_count": count}

"""Desktop configuration and per-user Windows DPAPI credential protection."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlsplit

VERSION = "1.4.0"
WEB_API_TOOL_CHOICES = frozenset({"list_directory", "read_text", "search_text", "run_process"})
_WEB_API_ROOT_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")


def _valid_web_api_origin(origin):
    if not isinstance(origin, str):
        return False
    try:
        parsed = urlsplit(origin)
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme in {"http", "https"}
        and parsed.hostname in {"127.0.0.1", "localhost"}
        and port is not None and 1024 <= port <= 65535
        and parsed.netloc == f"{parsed.hostname}:{port}"
        and not parsed.path and not parsed.query and not parsed.fragment
    )


def atomic_write(path: Path, content: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".pla-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        # Windows may temporarily deny replacement while another process has
        # a short-lived read handle open. Retry sharing-related PermissionError
        # without weakening the atomic-write contract or hiding permanent errors.
        for attempt in range(7):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 6:
                    raise
                time.sleep(min(0.01 * (2 ** attempt), 0.2))
    finally:
        Path(temporary).unlink(missing_ok=True)


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_byte))]


def protect(data: bytes, *, decrypt=False) -> bytes:
    if os.name != "nt":
        raise RuntimeError("Windows DPAPI is required for credentials")
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
    result = Blob()
    api = ctypes.WinDLL("crypt32", use_last_error=True)
    call = api.CryptUnprotectData if decrypt else api.CryptProtectData
    call.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                     ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    call.restype = wintypes.BOOL
    # CRYPTPROTECT_UI_FORBIDDEN; protection is bound to the current Windows user.
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree(result.data)


def redact(value: str, secret: str = "") -> str:
    if secret:
        value = value.replace(secret, "[REDACTED]")
    value = re.sub(r"\bsk-[A-Za-z0-9_-]+", "[REDACTED]", value)
    value = re.sub(r"(?i)(authorization\s*[:=]\s*|bearer\s+)[^\s\"']+", r"\1[REDACTED]", value)
    return value


class DesktopConfig:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.path = self.root / "config" / "desktop.json"
        self.secret_path = self.root / "config" / "tunnel.secret"
        self.workspace_path = self.root / "config" / "workspaces.local.yaml"
        for directory in ("config", "state", "logs", "workspace", "cache"):
            (self.root / directory).mkdir(parents=True, exist_ok=True)
        self.value = {"schema_version": 1, "runtime_port": 18766, "health_port": 18082, "browser_port": 18931, "browser_enabled": False,
                      "web_api_enabled": False, "web_api_allowed_origins": [],
                      "web_api_allowed_tools": ["list_directory", "read_text", "search_text"],
                      "web_api_allowed_roots": ["workspace"], "sandbox_sdk_homes": {},
                      "tunnel_id": "", "onboarding_complete": False, "autostart": False}
        if self.path.exists():
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or payload.get("schema_version") != 1:
                raise ValueError("Unsupported desktop configuration; existing file preserved")
            if set(payload) - set(self.value):
                raise ValueError("Unsupported desktop configuration fields")
            self.value.update(payload)
        self.validate(self.value)

    @staticmethod
    def validate(value):
        for name in ("runtime_port", "health_port", "browser_port"):
            port = value[name]
            if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
                raise ValueError("Ports must be integers between 1024 and 65535")
        if len({value["runtime_port"], value["health_port"], value["browser_port"]}) != 3:
            raise ValueError("Runtime, browser and Tunnel require different ports")
        tunnel = value["tunnel_id"]
        if not isinstance(tunnel, str) or (tunnel and not re.fullmatch(r"tunnel_[a-z0-9]{32}", tunnel)):
            raise ValueError("Invalid Tunnel ID")
        for field in ("autostart", "onboarding_complete", "browser_enabled", "web_api_enabled"):
            if not isinstance(value[field], bool):
                raise ValueError(f"{field} must be boolean")
        origins = value["web_api_allowed_origins"]
        if (not isinstance(origins, list)
                or any(not isinstance(origin, str) or not _valid_web_api_origin(origin) for origin in origins)
                or len(origins) != len(set(origins))):
            raise ValueError("Web API origins must be unique explicit localhost/127.0.0.1 origins with a valid port")
        tools = value["web_api_allowed_tools"]
        if (not isinstance(tools, list)
                or any(not isinstance(tool, str) or tool not in WEB_API_TOOL_CHOICES for tool in tools)
                or len(tools) != len(set(tools))):
            raise ValueError("Web API tools must be a unique subset of the supported tool choices")
        roots = value["web_api_allowed_roots"]
        if (not isinstance(roots, list)
                or any(not isinstance(root, str) or not _WEB_API_ROOT_PATTERN.fullmatch(root)
                       or root.casefold() == "pla" for root in roots)
                or len(roots) != len(set(roots))):
            raise ValueError("Web API roots must be a unique list of valid workspace root names")
        homes = value["sandbox_sdk_homes"]
        if (not isinstance(homes, dict) or set(homes) - {"java", "go", "dotnet", "rust"}
                or any(not isinstance(path, str) or not path or len(path) > 1024
                       or not Path(path).is_absolute() or path.startswith(("\\\\", "//"))
                       or "\x00" in path
                       for path in homes.values())):
            raise ValueError("sandbox_sdk_homes requires absolute ordinary local SDK paths")
        if value["web_api_enabled"] and (not origins or not roots or not tools):
            raise ValueError("At least one local webpage origin, tool and workspace root are required when Web API is enabled")

    def save(self, changes):
        allowed = {"runtime_port", "health_port", "browser_port", "browser_enabled", "tunnel_id", "onboarding_complete", "autostart",
                   "web_api_enabled", "web_api_allowed_origins", "web_api_allowed_tools", "web_api_allowed_roots", "sandbox_sdk_homes"}
        if not isinstance(changes, dict) or set(changes) - allowed:
            raise ValueError("Unsupported configuration fields")
        updated = {**self.value, **changes}
        self.validate(updated)
        atomic_write(self.path, json.dumps(updated, indent=2).encode("utf-8"))
        self.value = updated
        return self.public()

    def set_secret(self, secret):
        if not isinstance(secret, str) or not 10 <= len(secret) <= 4096 or any(c.isspace() for c in secret):
            raise ValueError("Provide a runtime API key without spaces")
        atomic_write(self.secret_path, protect(secret.encode("utf-8")))

    def secret(self):
        return protect(self.secret_path.read_bytes(), decrypt=True).decode("utf-8")

    def public(self):
        return {**self.value, "credential_saved": self.secret_path.exists(), "version": VERSION,
                "data_directory": str(self.root), "automatic_updates": "disabled_unsigned"}

"""First-party, pinned Windows management read-query error propagation.

The six reviewed zero-argument tools execute one fixed PowerShell command each.
The other upstream registrations retain their originals. No global subprocess
monkeypatch is installed; the proxy is module-local and scoped to one call.
"""
from __future__ import annotations

import contextvars
import importlib
import importlib.metadata
import subprocess
from typing import Any

PIN = "0.3.1"
READ_TOOLS = {
    "get_gpu_usage": "task_manager",
    "get_gpu_details": "hardware_drivers",
    "get_smart_disk_health": "disk_health",
    "get_volume_health": "disk_health",
    "get_windows_update_status": "security_updates",
    "get_security_status": "security_updates",
}
_active = contextvars.ContextVar("windows_read_observation", default=None)
_PREFIX = (
    "$Error.Clear(); $ErrorActionPreference = 'Stop'; "
    "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false);\n"
)
_SUFFIX = "\nif ($Error.Count -gt 0) { exit 3 }"


class _ReadShellProxy:
    def __init__(self, module_name: str, original: Any):
        self.module_name = module_name
        self.original = original

    def __getattr__(self, name: str) -> Any:
        return getattr(self.original, name)

    def run(self, args, **kwargs):
        active = _active.get()
        if active is None or active["module"] != self.module_name:
            return self.original.run(args, **kwargs)
        observations = active["observations"]
        observation = {"returncode": None, "stdout_present": False,
                       "stderr_present": False, "timed_out": False}
        observations.append(observation)
        try:
            if (not isinstance(args, (list, tuple)) or len(args) not in (4, 5)
                or list(args[:-1]) not in (
                    ["powershell", "-NoProfile", "-Command"],
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command"],
                ) or not isinstance(args[-1], str)
                or kwargs.get("capture_output") is not True
                or kwargs.get("text") is not True):
                raise ValueError("Unexpected PowerShell invocation in reviewed tool")
            kwargs = dict(kwargs)
            kwargs.setdefault("timeout", 60)
            kwargs.update(encoding="utf-8", errors="strict")
            result = self.original.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 _PREFIX + args[-1] + _SUFFIX], **kwargs)
            observation.update(
                returncode=result.returncode,
                stdout_present=bool(result.stdout and result.stdout.strip()),
                stderr_present=bool(result.stderr and result.stderr.strip()),
            )
            return result
        except Exception as exc:
            observation["exception_type"] = type(exc).__name__
            observation["timed_out"] = isinstance(exc, subprocess.TimeoutExpired)
            raise


def _checked(original, module_name: str):
    def tool() -> dict[str, Any]:
        observations = []
        token = _active.set({"module": module_name, "observations": observations})
        result = None
        exception_type = None
        try:
            result = original()
        except Exception as exc:
            exception_type = type(exc).__name__
        finally:
            _active.reset(token)
        shell = observations[0] if len(observations) == 1 else {
            "returncode": None, "stdout_present": False, "stderr_present": False,
            "timed_out": any(o["timed_out"] for o in observations),
        }
        clean = (
            len(observations) == 1 and shell["returncode"] == 0
            and shell["stdout_present"] and not shell["stderr_present"]
            and exception_type is None and isinstance(result, str) and bool(result.strip())
        )
        if clean:
            return {"status": "completed", "complete": True, "result": result,
                    "powershell": shell}
        partial = shell["stdout_present"] and exception_type is None
        return {
            "status": "partial" if partial else "failed", "complete": False,
            "result": result if isinstance(result, str) else None,
            "powershell": shell,
            "error": {
                "type": "WindowsPowerShellInspectionError",
                "message": "PowerShell inspection did not produce a verified complete result",
                **({"cause_type": exception_type} if exception_type else {}),
            },
        }
    tool.__name__ = original.__name__
    tool.__doc__ = original.__doc__
    return tool


def build_server():
    if importlib.metadata.version("windows-management-mcp-server") != PIN:
        raise RuntimeError("Windows management dependency version must be re-reviewed")
    from mcp.server.fastmcp import FastMCP
    from windows_mcp_server.registry import register_all_tools
    mcp = FastMCP("Windows Task Manager")
    wrapped = set()

    class RegistrationAdapter:
        def tool(self):
            def register(func):
                name = func.__name__
                if name in READ_TOOLS:
                    module_name = READ_TOOLS[name]
                    module = importlib.import_module("windows_mcp_server.tools." + module_name)
                    if getattr(module, name, None) is not func or name in wrapped:
                        raise RuntimeError("Windows management registration drift")
                    if not isinstance(module.subprocess, _ReadShellProxy):
                        module.subprocess = _ReadShellProxy(module_name, module.subprocess)
                    func = _checked(func, module_name)
                    wrapped.add(name)
                return mcp.tool()(func)
            return register

    register_all_tools(RegistrationAdapter())
    if wrapped != set(READ_TOOLS):
        raise RuntimeError("Reviewed Windows management tool registration missing")
    return mcp


if __name__ == "__main__":
    build_server().run()

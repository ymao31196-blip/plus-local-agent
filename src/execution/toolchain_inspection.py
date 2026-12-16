"""Read-only discovery of common development tools; never executes or grants them."""
from __future__ import annotations

import os
from pathlib import Path
from itertools import islice

from execution.execution_program_policy import require_allowed_program

TOOLS = ("python", "pytest", "pip", "conda", "git", "gh", "node", "npm", "npx", "pnpm", "yarn", "go", "java", "javac", "mvn", "gradle", "dotnet", "cargo", "rustc", "cmake", "ninja", "make", "pwsh", "powershell", "cmd")
DEFAULT_TOOLS = ("python", "git", "node", "npm", "npx", "go", "java", "javac", "dotnet", "cmake", "cargo", "powershell")
MAX_PATH_DIRECTORIES = 128
_HOME_VARIABLES = {"java": "JAVA_HOME", "javac": "JAVA_HOME", "go": "GOROOT", "mvn": "MAVEN_HOME", "gradle": "GRADLE_HOME"}


def _absolute_local(value):
    if not value or value.startswith(("\\\\", "//")):
        return None
    path = Path(value)
    return path if path.is_absolute() else None


def _path_directories():
    raw = os.environ.get("PATH", "").split(os.pathsep)
    return [path for value in raw[:MAX_PATH_DIRECTORIES] if (path := _absolute_local(value.strip('"')))]


def _fixed_locations(name):
    home = _absolute_local(os.environ.get(_HOME_VARIABLES.get(name, ""), ""))
    if home:
        yield home / "bin", "tool_home"
    system = _absolute_local(os.environ.get("SystemRoot", ""))
    if system and name in {"cmd", "powershell"}:
        yield system / "System32" / ("WindowsPowerShell/v1.0" if name == "powershell" else ""), "system"
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        base = _absolute_local(os.environ.get(key, ""))
        if not base:
            continue
        fixed = {"node": "nodejs", "npm": "nodejs", "npx": "nodejs", "git": "Git/cmd", "go": "Go/bin", "dotnet": "dotnet", "cmake": "CMake/bin", "pwsh": "PowerShell/7"}
        if name in fixed:
            yield base / fixed[name], "known_installation"
        if name in {"java", "javac"}:
            for vendor in ("Java", "Eclipse Adoptium", "Microsoft"):
                try:
                    with os.scandir(base / vendor) as entries:
                        rows = sorted((e.name for e in islice(entries, 32) if e.is_dir(follow_symlinks=False) and e.name.casefold().startswith(("jdk", "jre"))), reverse=True)
                    for row in rows:
                        yield base / vendor / row / "bin", "known_installation"
                except OSError:
                    continue


def _candidate(path):
    try:
        resolved = path.resolve(strict=True)
        return resolved if resolved.is_file() and _absolute_local(str(resolved)) else None
    except (ValueError, OSError, RuntimeError):
        return None


def _permission(path, *, session=False):
    try:
        require_allowed_program(str(path), session=session)
        return True
    except (ValueError, OSError):
        return False


def inspect_toolchains(programs=None):
    names = list(DEFAULT_TOOLS) if programs is None else programs
    if not isinstance(names, list) or not 1 <= len(names) <= 16 or any(not isinstance(n, str) or n not in TOOLS for n in names) or len(set(names)) != len(names):
        raise ValueError("Choose 1..16 distinct known development tool names")
    path_dirs = _path_directories()
    results = []
    for name in names:
        discovered = []
        sandbox_name = {"python": "python", "node": "node", "npm": "node", "npx": "node", "git": "git",
                        "java": "java", "javac": "java", "go": "go", "dotnet": "dotnet", "rustc": "rust", "cargo": "rust"}.get(name)
        sdk = None
        if sandbox_name in {"java", "go", "dotnet", "rust"}:
            from execution.sandbox_project import sdk_home
            sdk = sdk_home(sandbox_name)
            if sdk is not None:
                resolved = _candidate((sdk if sandbox_name == "dotnet" else sdk / "bin") / (name + ".exe"))
                if resolved is not None:
                    discovered.append((resolved, "sandbox_sdk"))
        bundled = {"python": "PLA_EXECUTION_PYTHON", "node": "PLA_EXECUTION_NODE"}.get(name)
        if bundled and (path := _absolute_local(os.environ.get(bundled, ""))):
            if (resolved := _candidate(path)) is not None and resolved.name.casefold() == name + ".exe":
                discovered.append((resolved, "desktop_bundled"))
        dirs = [(d, "path") for d in path_dirs] + list(_fixed_locations(name))
        suffixes = (".exe", ".com", ".cmd", ".bat") if os.name == "nt" else ("",)
        for folder, source in dirs:
            for suffix in suffixes:
                if (resolved := _candidate(folder / (name + suffix))) is not None:
                    if all(resolved != old for old, _ in discovered):
                        discovered.append((resolved, source))
                    break
            if len(discovered) >= 4:
                break
        candidates = []
        for path, source in discovered:
            candidates.append({"path": str(path), "source": source, "host_program_permitted": _permission(path),
                               "session_program_permitted": _permission(path, session=True),
                               "requires_shell_shim": path.suffix.casefold() in {".bat", ".cmd"}})
        results.append({"program": name, "found": bool(candidates), "candidates": candidates,
                        "sandbox_toolchain": sandbox_name,
                        "sandbox_availability_requires_launch": sandbox_name is not None,
                        "sandbox_sdk_provisioned": sdk is not None if sandbox_name in {"java", "go", "dotnet", "rust"} else None})
    return {"status": "completed", "programs": results, "executed": False, "permissions_changed": False,
            "path_directories_inspected": len(path_dirs), "note": "Candidate presence is not an execution guarantee; existing policy and selected root are checked when actually invoking. No PATH changes or shell shims executed."}

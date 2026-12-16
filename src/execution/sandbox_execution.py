"""Disposable, offline sandbox jobs with explicit staged inputs and text outputs.

No live workspace ACL changes, automatic publication, or host execution fallback.
The Runner independently validates every input against the current root policy.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import stat
import tempfile

from execution.reviewed_shell import _shell_argv
from execution.windows_appcontainer import launch_appcontainer, SandboxUnavailable
from runtime.paths import data_root, state_root

MAX_FILES = 32
MAX_INPUT_BYTES = 16 * 1024 * 1024
MAX_SCRIPT = 8000
MAX_OUTPUT_BYTES = 96 * 1024
MAX_TIMEOUT = 120


def sandbox_policy(storage=None):
    path = (data_root() if storage is None else storage) / "config" / "sandbox_policy.json"
    if not path.exists():
        return {"enabled": False, "config_sha256": None}
    if not path.is_file() or path.stat().st_size > 256:
        raise ValueError("Invalid sandbox authorization policy")
    raw = path.read_bytes()
    value = json.loads(raw)
    if not isinstance(value, dict) or set(value) != {"version", "enabled"} or value["version"] != 1 or type(value["enabled"]) is not bool:
        raise ValueError("Invalid sandbox authorization policy")
    return {"enabled": value["enabled"], "config_sha256": hashlib.sha256(raw).hexdigest()}


def set_sandbox_policy(storage, *, enabled, expected_sha256):
    if type(enabled) is not bool or sandbox_policy(storage)["config_sha256"] != expected_sha256:
        raise ValueError("Invalid or stale sandbox authorization")
    from desktop_runtime.config import atomic_write
    path = storage / "config" / "sandbox_policy.json"
    atomic_write(path, json.dumps({"version": 1, "enabled": enabled}).encode("utf-8"))
    return sandbox_policy(storage)


def require_sandbox_enabled():
    if not sandbox_policy()["enabled"]:
        raise SandboxUnavailable("Sandbox disabled in PLA Desktop; enable locally before submitting a new job")


def _relative(value):
    if not isinstance(value, str) or not value or len(value) > 240 or "\x00" in value:
        raise ValueError("Expected a bounded relative sandbox path")
    path = PureWindowsPath(value)
    if path.anchor or not path.parts or any(p in {".", ".."} or p.endswith((".", " ")) or
            any(ord(c) < 32 or c in '<>:"|?*' for c in p) or PureWindowsPath(p).is_reserved() or
            p.casefold().startswith(".pla-sandbox-") for p in path.parts):
        raise ValueError("Unsafe or reserved relative sandbox path")
    return Path(*path.parts)


def validate_spec(spec):
    if not isinstance(spec, dict) or set(spec) - {"cmd", "engine", "root", "cwd", "inputs", "outputs", "timeout"}:
        raise ValueError("Invalid sandbox request fields")
    cmd = spec.get("cmd")
    if not isinstance(cmd, str) or not cmd.strip() or "\x00" in cmd or len(cmd) > MAX_SCRIPT:
        raise ValueError("Sandbox script must be nonempty and bounded")
    engine = spec.get("engine", "powershell")
    if engine not in {"powershell", "python"}:
        raise ValueError("Choose a supported sandbox engine")
    timeout = spec.get("timeout", 60)
    if type(timeout) is not int or not 1 <= timeout <= MAX_TIMEOUT:
        raise ValueError("Invalid sandbox timeout")
    root = spec.get("root", "workspace")
    cwd = spec.get("cwd", ".")
    if not isinstance(root, str) or not root or root.casefold() == "pla" or not isinstance(cwd, str) or not cwd:
        raise ValueError("Choose an executable workspace root; private PLA resources are excluded")
    result = {"cmd": cmd, "engine": engine, "root": root, "cwd": cwd, "timeout": timeout}
    for key in ("inputs", "outputs"):
        values = spec.get(key, [])
        if not isinstance(values, list) or len(values) > MAX_FILES:
            raise ValueError("Too many sandbox paths")
        paths = [_relative(x).as_posix() for x in values]
        if len({x.casefold() for x in paths}) != len(paths):
            raise ValueError("Duplicate sandbox paths")
        result[key] = paths
    return result


def _regular_file(base: Path, relative: Path):
    """Reject reparse points at each component, hard links and non-regular files."""
    current = base
    for part in (None, *relative.parts):
        if part is not None:
            current = current / part
        meta = current.lstat()
        if getattr(meta, "st_file_attributes", 0) & 0x400 or stat.S_ISLNK(meta.st_mode):
            raise ValueError("Reparse points are not allowed in sandbox transfers")
        if current != base / relative and not stat.S_ISDIR(meta.st_mode):
            raise ValueError("Sandbox path ancestor must be a directory")
    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or not current.resolve().is_relative_to(base.resolve()):
        raise ValueError("Sandbox transfers require regular unlinked files")
    return current, meta.st_size


def _stage_python(work: Path):
    """Copy only the fixed standalone Python shipped with PLA, never a user environment."""
    configured = os.environ.get("PLA_EXECUTION_PYTHON")
    if not configured:
        raise SandboxUnavailable("Bundled Python unavailable for sandbox; use Windows PowerShell")
    executable = Path(configured).resolve()
    source = executable.parent
    if executable.name.casefold() != "python.exe" or not list(source.glob("python*._pth")):
        raise SandboxUnavailable("Sandbox Python requires PLA's standalone distribution")
    files = sorted(source.iterdir())
    if len(files) > 128 or any(not p.is_file() or p.is_symlink() for p in files):
        raise SandboxUnavailable("Unexpected bundled Python directory layout")
    target = work / ".pla-sandbox-python"
    target.mkdir()
    total = 0
    for file in files:
        checked, size = _regular_file(source, Path(file.name))
        total += size
        if total > 64 * 1024 * 1024:
            raise SandboxUnavailable("Bundled Python exceeds sandbox staging budget")
        shutil.copyfile(checked, target / file.name)
    return target / "python.exe"


def _outputs(work, names):
    result = []
    remaining = MAX_OUTPUT_BYTES
    for name in names:
        try:
            file, size = _regular_file(work, _relative(name))
            if size > remaining:
                result.append({"path": name, "status": "size_limit", "size": size})
                continue
            with file.open("rb") as stream:
                raw = stream.read(remaining + 1)
            if len(raw) != size:
                raise ValueError("Sandbox output changed during capture")
            remaining -= len(raw)
            item = {"path": name, "size": size, "sha256": hashlib.sha256(raw).hexdigest()}
            try:
                item.update(status="ok", content=raw.decode("utf-8-sig"))
                if "\x00" in item["content"]:
                    raise UnicodeDecodeError("utf-8", raw, 0, min(1, len(raw)), "binary")
            except UnicodeDecodeError:
                item.pop("content", None)
                item.update(status="binary_metadata_only")
            result.append(item)
        except (OSError, ValueError) as exc:
            result.append({"path": name, "status": "unavailable", "error": type(exc).__name__})
    return result


def execute_sandbox(spec, policy, *, storage=None, cancelled=None, admission=None):
    spec = validate_spec(spec)
    if os.name != "nt":
        raise SandboxUnavailable("AppContainer sandbox requires Windows")
    target = policy.resolve(spec["root"], spec["cwd"], "execute").target
    readable = policy.resolve(spec["root"], spec["cwd"], "read").target
    if target != readable or not target.is_dir():
        raise ValueError("Sandbox input directory requires read and execute permission")
    private = (state_root() if storage is None else storage).resolve()
    base = private / "sandbox-jobs"
    base.mkdir(parents=True, exist_ok=True)
    job = Path(tempfile.mkdtemp(prefix="job-", dir=base)).resolve()
    work = job / "work"
    work.mkdir()
    result = None
    try:
        total = 0
        for name in spec["inputs"]:
            relative = _relative(name)
            source, size = _regular_file(target, relative)
            # Re-check the actual file against the live root, not just its directory.
            if policy.resolve(spec["root"], str(source), "read").target != source:
                raise ValueError("Sandbox input escaped root")
            total += size
            if total > MAX_INPUT_BYTES:
                raise ValueError("Sandbox staged inputs exceed byte budget")
            destination = work / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with source.open("rb") as src, destination.open("xb") as dst:
                raw = src.read(size + 1)
                if len(raw) != size:
                    raise ValueError("Sandbox input changed during staging")
                dst.write(raw)
        if cancelled is not None and cancelled():
            return {"status": "cancelled", "host_fallback": False}
        if spec["engine"] == "powershell":
            preamble = "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; New-PSDrive -Name PLA -PSProvider FileSystem -Root $env:PLA_SANDBOX_WORK -Scope Global | Out-Null; Set-Location PLA:\\; "
            argv = _shell_argv("powershell", preamble + spec["cmd"])
        else:
            python = _stage_python(work)
            argv = [str(python), "-I", "-B", "-X", "utf8", "-c", spec["cmd"]]
        if admission is not None:
            admission()
        if cancelled is not None and cancelled():
            return {"status": "cancelled", "host_fallback": False}
        result = launch_appcontainer(argv, job, timeout=spec["timeout"], cancelled=cancelled)
        result.update(engine=spec["engine"], inputs_staged=len(spec["inputs"]),
                      filesystem="disposable_staged_copy", host_workspace_modified=False,
                      outputs=_outputs(work, spec["outputs"]) if result["status"] == "completed" else [])
        return result
    finally:
        try:
            shutil.rmtree(job)
        except OSError:
            if result is not None:
                result["cleanup_warning"] = "Disposable sandbox directory could not be fully cleaned; local maintenance required"

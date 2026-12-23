"""Project snapshots for the existing AppContainer Runner.

The host owns immutable generations and metadata. A child only sees a fresh
disposable copy. A generation is promoted only after verified Job termination.
No model-supplied path can address metadata or choose a native executable.
"""
from __future__ import annotations

from runtime.windows_file_identity import handle_stat

import hashlib
import base64
import codecs
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time
from threading import Lock
from uuid import uuid4

from execution.sandbox_execution import _relative, _stage_python, require_sandbox_enabled
from execution.windows_appcontainer import launch_appcontainer, SandboxUnavailable, cleanup_interrupted_profile
from execution.reviewed_shell import _shell_argv
from runtime.paths import state_root, data_root
from runtime.ownership import LOCAL_OWNER, valid_owner, owner_matches

MAX_PROJECT_BYTES = 256 * 1024 * 1024
MAX_PROJECT_ENTRIES = 16000
MAX_PROJECTS = 8
MAX_PROJECT_TIMEOUT = 3600
MAX_PROJECT_SCRIPT = 65536
MAX_PROJECT_OUTPUT = 8 * 1024 * 1024
PROJECT_TOOLCHAINS = ("python", "node", "git", "java", "go", "dotnet", "rust")
PROJECT_SHELLS = ("powershell", "pwsh", "cmd")
MAX_SDK_BYTES = 3 * 1024 * 1024 * 1024
MAX_SDK_ENTRIES = 60000
ID = re.compile(r"[0-9a-f]{32}\Z")
_LOCK = Lock()
_ACTIVE = set()
_EXCLUDE = {".git", ".ssh", ".gnupg", ".aws", ".azure", ".venv", "venv",
            ".npmrc", ".pypirc", ".gitconfig", ".netrc", ".credentials",
            "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
_SECRET_EXT = {".pem", ".key", ".pfx", ".p12", ".secret"}


def validate_id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("Invalid sandbox project or generation ID")
    return value


def _protected(name):
    folded = name.casefold()
    return (folded in _EXCLUDE or folded == ".env" or folded.startswith(".env.")
            or Path(folded).suffix in _SECRET_EXT or folded.startswith(".pla-sandbox-"))


def _ordinary_stat(st, *, directory=False):
    if (getattr(st, "st_file_attributes", 0) & 0x400 or stat.S_ISLNK(st.st_mode)
            or not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode))
            or (not directory and st.st_nlink != 1)):
        raise ValueError("Project snapshot requires ordinary unlinked files/directories")
    return st


def _ordinary(path, *, directory=False):
    return _ordinary_stat(_fs_path(path).lstat(), directory=directory)


def _file_snapshot_stat(path):
    """Use the same timestamp source for Windows file-change checks.

    NTFS directory-entry metadata may report a stale change time in lstat,
    whereas fstat on an open handle reports the actual change time. Validate
    the ordinary pathname and stable file identity on both sides of opening
    the handle; retain full handle change-time comparisons in _copy_file.
    """
    path = _fs_path(path)
    before = _ordinary(path)
    if os.name != "nt":
        return before

    def path_identity(st):
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns,
                getattr(st, "st_birthtime_ns", None))

    with path.open("rb") as handle:
        actual = _ordinary_stat(handle_stat(handle))
        after = _ordinary(path)
        if path_identity(before) != path_identity(actual) or path_identity(after) != path_identity(actual):
            raise ValueError("Project input changed while opening")
        return actual


def _identity(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _fs_path(path):
    """Win32 extended path spelling for validated host-side file I/O only."""
    path = Path(path)
    if os.name != "nt" or str(path).startswith("\\\\?\\"):
        return path
    name = str(path.absolute())
    return Path("\\\\?\\UNC\\" + name[2:] if name.startswith("\\\\") else "\\\\?\\" + name)


def _copy_file(source, target, budget):
    source = _fs_path(source)
    if target is not None:
        target = _fs_path(target)
    before = _file_snapshot_stat(source)
    if before.st_size > budget:
        raise ValueError("Project snapshot byte budget exceeded")
    digest = hashlib.sha256()
    count = 0
    with source.open("rb") as src:
        if _identity(_ordinary_stat(handle_stat(src))) != _identity(before):
            raise ValueError("Project input changed while opening")
        with (target.open("xb") if target is not None else tempfile.TemporaryFile()) as dst:
            while chunk := src.read(1024 * 1024):
                count += len(chunk)
                if count > budget:
                    raise ValueError("Project snapshot byte budget exceeded")
                digest.update(chunk)
                if target is not None:
                    dst.write(chunk)
            if _identity(_ordinary_stat(handle_stat(src))) != _identity(before):
                raise ValueError("Project input changed while reading")
    if count != before.st_size or _identity(_file_snapshot_stat(source)) != _identity(before):
        raise ValueError("Project input changed during snapshot")
    return {"sha256": digest.hexdigest(), "size": count}


def snapshot_tree(source, destination=None, *, host=False, policy=None, root=None,
                  cancelled=None, budget=MAX_PROJECT_BYTES, entries=MAX_PROJECT_ENTRIES, _entry_count=None):
    """Copy and hash a bounded tree. Host capture excludes sensitive metadata;
    internal generations permit sandbox-created .git but never publish it."""
    source = Path(source)
    _ordinary(source, directory=True)
    if destination is not None:
        _fs_path(destination).mkdir(parents=True, exist_ok=False)
    manifest = {}
    skipped = []
    dirs = [Path(".")]
    count = total = 0
    seen = set()
    while dirs:
        rel = dirs.pop()
        path = source / rel
        _ordinary(path, directory=True)
        for entry in sorted(_fs_path(path).iterdir(), key=lambda p: p.name.casefold()):
            child = path / entry.name
            if cancelled and cancelled():
                raise InterruptedError("Project snapshot cancelled")
            item = rel / child.name
            name = item.as_posix()
            count += 1
            if count > entries:
                raise ValueError("Project snapshot entry budget exceeded")
            if host and _protected(child.name):
                if len(skipped) < 100:
                    skipped.append(name)
                continue
            if not host and child.name.casefold().startswith(".pla-sandbox-"):
                raise ValueError("Unexpected reserved sandbox path")
            _relative(name)
            folded = name.casefold()
            if folded in seen:
                raise ValueError("Case-insensitive project path collision")
            seen.add(folded)
            if policy is not None and policy.resolve(root, str(child), "read").target != child:
                raise ValueError("Project source escaped authorized root")
            st = _fs_path(child).lstat()
            if stat.S_ISDIR(st.st_mode):
                _ordinary(child, directory=True)
                if destination is not None:
                    _fs_path(destination / item).mkdir()
                dirs.append(item)
            else:
                meta = _copy_file(child, destination / item if destination is not None else None, budget - total)
                total += meta["size"]
                manifest[name] = meta
        _ordinary(path, directory=True)
    if _entry_count is not None:
        _entry_count.append(count)
    return manifest, skipped


def _store(storage=None):
    base = (Path(storage) if storage is not None else state_root()) / "sandbox-projects"
    base.mkdir(parents=True, exist_ok=True)
    _ordinary(base, directory=True)
    return base


def _project(project_id, storage=None):
    path = _store(storage) / validate_id(project_id)
    _ordinary(path, directory=True)
    return path


def _write_meta(project, meta):
    from desktop_runtime.config import atomic_write
    atomic_write(project / "manifest.json", json.dumps(meta, ensure_ascii=False, sort_keys=True).encode("utf-8"))


def _read_meta(project):
    path = project / "manifest.json"
    _ordinary(path)
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Invalid project metadata size")
    meta = json.loads(path.read_text(encoding="utf-8"))
    if meta.get("version") != 1 or meta.get("project_id") != project.name:
        raise ValueError("Invalid project metadata")
    validate_id(meta["generation"])
    return meta


def _check_owner(meta, owner):
    # Exact opaque IDs are still required. An attributed project cannot be
    # taken over by a different or unattributed conversation.
    if not owner_matches(meta.get("conversation_number"), owner):
        raise PermissionError("Project belongs to another conversation")


def _resolve(policy, meta, access="read"):
    target = policy.resolve(meta["root"], meta["cwd"], access).target
    if str(target) != meta["source"] or not target.is_dir():
        raise ValueError("Project authorization or source identity changed")
    st = _ordinary(target, directory=True)
    if [st.st_dev, st.st_ino] != meta["source_identity"]:
        raise ValueError("Project source directory identity changed")
    return target


def _current_policy(meta, policy_loader, *, write=False):
    require_sandbox_enabled()
    policy = policy_loader(meta["root"])
    source = _resolve(policy, meta, "read")
    if _resolve(policy, meta, "execute") != source:
        raise ValueError("Project execute access changed")
    if write and _resolve(policy, meta, "write") != source:
        raise ValueError("Project write access changed")
    return policy, source


def open_project(spec, policy_loader, project_id, *, storage=None, cancelled=None, owner=LOCAL_OWNER):
    validate_id(project_id)
    if not valid_owner(owner):
        raise PermissionError("Authenticated project owner required")
    require_sandbox_enabled()
    root, cwd = spec["root"], spec["cwd"]
    policy = policy_loader(root)
    readable = policy.resolve(root, cwd, "read")
    source = readable.target
    if policy.resolve(root, cwd, "execute").target != source:
        raise ValueError("Project needs read and execute permissions")
    st = _ordinary(source, directory=True)
    # Never snapshot PLA's private directory or source, even through a broad root.
    for private in (data_root(), Path(__file__).resolve().parents[2]):
        if source == private or source.is_relative_to(private) or private.is_relative_to(source):
            raise ValueError("Project snapshots cannot overlap PLA private data or source")
    base = _store(storage)
    with _LOCK:
        if sum(1 for p in base.iterdir() if ID.fullmatch(p.name)) >= MAX_PROJECTS:
            raise ValueError("Project snapshot limit reached; close an existing project")
        project = base / project_id
        project.mkdir()
    generation = uuid4().hex
    try:
        original, skipped = snapshot_tree(source, project / generation, host=True,
                                          policy=policy, root=root, cancelled=cancelled)
        meta = {"version": 1, "project_id": project_id, "generation": generation,
                "root": readable.root.name, "cwd": readable.relative, "source": str(source),
                "source_identity": [st.st_dev, st.st_ino], "original": original,
                "current": original, "opened": time.time(), "last_execution": None,
                "skipped": skipped, "conversation_number": owner}
        _check_owner(meta, owner)
        _current_policy(meta, policy_loader)
        _write_meta(project, meta)
        return {"status": "completed", "project_id": project_id, "generation": generation,
                "files": len(original), "bytes": sum(x["size"] for x in original.values()),
                "excluded_paths": skipped, "host_workspace_modified": False}
    except BaseException:
        shutil.rmtree(_fs_path(project), ignore_errors=True)
        raise


def project_diff(meta):
    original, current = meta["original"], meta["current"]
    changes = []
    for path in sorted(set(original) | set(current)):
        if any(_protected(p) for p in Path(path).parts):
            continue
        before, after = original.get(path), current.get(path)
        if before != after:
            changes.append({"path": path, "before": before, "after": after,
                            "operation": "create" if before is None else "delete" if after is None else "modify"})
    return changes


def project_status(project_id, policy_loader, *, storage=None, offset=0, owner=LOCAL_OWNER):
    project = _project(project_id, storage)
    meta = _read_meta(project)
    _check_owner(meta, owner)
    _current_policy(meta, policy_loader)
    changes = project_diff(meta)
    return {"status": "completed", "project_id": project_id, "generation": meta["generation"],
            "files": len(meta["current"]), "change_count": len(changes), "changes": changes[offset:offset+100],
            "next_offset": min(offset + 100, len(changes)), "last_execution": meta["last_execution"],
            "last_publication": meta.get("last_publication"), "publication_pending": meta.get("publication_pending"),
            "pending_execution": meta.get("pending_execution"),
            "host_workspace_modified": False}


def close_project(project_id, policy_loader, *, storage=None, owner=LOCAL_OWNER):
    project = _project(project_id, storage)
    with _LOCK:
        if project_id in _ACTIVE:
            raise ValueError("Project has an active command; cancel and observe it first")
        # Closing only removes the private copy. Never write host project files.
        _check_owner(_read_meta(project), owner)
        shutil.rmtree(_fs_path(project))
    return {"status": "completed", "project_id": project_id, "closed": True}


def validate_project_spec(spec):
    if not isinstance(spec, dict):
        raise ValueError("Invalid project request")
    action = spec.get("action")
    if action == "open":
        if set(spec) - {"action", "root", "cwd"}:
            raise ValueError("Unexpected project open fields")
        root, cwd = spec.get("root"), spec.get("cwd", ".")
        if not isinstance(root, str) or not root or root.casefold() == "pla" or not isinstance(cwd, str) or not cwd:
            raise ValueError("Choose an authorized non-private project root")
        if cwd != ".":
            cwd = _relative(cwd).as_posix()
        return {"action": action, "root": root, "cwd": cwd}
    if action == "run":
        if set(spec) - {"action", "project_id", "cmd", "timeout", "toolchains", "stdin", "interactive", "shell"}:
            raise ValueError("Unexpected project run fields")
        project_id = validate_id(spec.get("project_id"))
        cmd = spec.get("cmd")
        timeout = spec.get("timeout", 300)
        toolchains = spec.get("toolchains", ["python"])
        stdin = spec.get("stdin", "")
        interactive = spec.get("interactive", False)
        shell = spec.get("shell", "powershell")
        if shell not in PROJECT_SHELLS:
            raise ValueError("Unsupported isolated project shell")
        if type(interactive) is not bool:
            raise ValueError("Invalid interactive mode")
        if not isinstance(cmd, str) or not cmd.strip() or len(cmd) > MAX_PROJECT_SCRIPT or "\0" in cmd:
            raise ValueError("Invalid bounded shell script")
        if type(timeout) is not int or not 1 <= timeout <= MAX_PROJECT_TIMEOUT:
            raise ValueError("Invalid project timeout")
        if not isinstance(toolchains, list) or len(toolchains) > len(PROJECT_TOOLCHAINS) or any(t not in PROJECT_TOOLCHAINS for t in toolchains) or len(set(toolchains)) != len(toolchains):
            raise ValueError("Invalid project toolchains")
        if not isinstance(stdin, str) or len(stdin.encode("utf-8")) > 65536 or "\0" in stdin:
            raise ValueError("Invalid project stdin")
        return {"action": action, "project_id": project_id, "cmd": cmd, "timeout": timeout,
                "toolchains": toolchains, "stdin": stdin, "interactive": interactive, "shell": shell}
    if action == "publish":
        if set(spec) != {"action", "project_id", "generation", "paths"}:
            raise ValueError("Exact project, generation and selected paths required")
        project_id = validate_id(spec["project_id"])
        generation = validate_id(spec["generation"])
        paths = spec["paths"]
        if not isinstance(paths, list) or not 1 <= len(paths) <= 32:
            raise ValueError("Select 1–32 changed files")
        paths = [_relative(path).as_posix() for path in paths]
        if len({path.casefold() for path in paths}) != len(paths) or any(_protected(part) for path in paths for part in Path(path).parts):
            raise ValueError("Duplicate or protected publication path")
        return {"action": action, "project_id": project_id, "generation": generation, "paths": paths}
    raise ValueError("Unknown project request")


_SDK_LAYOUT = {
    "java": (("bin/java.exe", "bin/javac.exe", "lib/modules"), ("bin", "conf", "lib", "jmods", "release", "legal")),
    "go": (("bin/go.exe", "pkg/tool/windows_amd64/compile.exe", "src/runtime"), ("bin", "pkg", "src", "lib", "go.env", "VERSION", "LICENSE")),
    "dotnet": (("dotnet.exe", "host", "sdk", "packs", "shared"), ("dotnet.exe", "host", "sdk", "packs", "shared", "sdk-manifests", "templates", "LICENSE.txt", "ThirdPartyNotices.txt")),
    "rust": (("bin/rustc.exe", "bin/cargo.exe", "lib/rustlib/x86_64-pc-windows-gnu/lib"), ("bin", "lib")),
}


def sdk_home(name):
    """Trusted process configuration or fixed local installation layout only.

    No MCP argument may specify a host path. No PATH shims, user caches,
    credentials, registry changes or new host rights are involved.
    """
    required, _ = _SDK_LAYOUT[name]
    configured = os.environ.get("PLA_SANDBOX_" + name.upper() + "_HOME")
    candidates = []
    if configured:
        candidates.append(Path(configured))
    else:
        variable = {"java": "JAVA_HOME", "go": "GOROOT", "dotnet": "DOTNET_ROOT"}.get(name)
        if variable and os.environ.get(variable):
            candidates.append(Path(os.environ[variable]))
        base = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        if name == "java":
            for vendor in ("Java", "Eclipse Adoptium", "Microsoft"):
                try:
                    candidates.extend(sorted((p for p in (base / vendor).iterdir()
                                      if p.name.casefold().startswith("jdk")), reverse=True)[:32])
                except OSError:
                    pass
        elif name == "go":
            candidates.append(base / "Go")
        elif name == "dotnet":
            candidates.append(base / "dotnet")
        else:
            rustup = Path(os.environ.get("RUSTUP_HOME") or (Path.home() / ".rustup"))
            try:
                candidates.extend(sorted((p for p in (rustup / "toolchains").iterdir()
                                  if p.name.endswith("-x86_64-pc-windows-gnu")), reverse=True)[:16])
            except OSError:
                pass
    for path in candidates:
        try:
            if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
                continue
            _ordinary(path, directory=True)
            if all((path / marker).exists() for marker in required):
                return path
        except (OSError, ValueError):
            continue
    return None


def _stage_sdk(work, name, budget, entries, cancelled=None):
    source = sdk_home(name)
    if source is None:
        raise SandboxUnavailable(f"Local {name} SDK not available; provision an ordinary official SDK directory")
    target = work / (".pla-sandbox-sdk-" + name)
    target.mkdir()
    count, size = 1, 0
    for member in _SDK_LAYOUT[name][1]:
        if cancelled and cancelled():
            raise InterruptedError("SDK staging cancelled")
        origin, output = source / member, target / member
        if not origin.exists():
            continue
        if origin.is_dir():
            actual = []
            manifest, _ = snapshot_tree(origin, output, budget=budget-size, entries=entries-count-1,
                                        cancelled=cancelled, _entry_count=actual)
            size += sum(item["size"] for item in manifest.values())
            count += 1 + actual[0]
        else:
            size += _copy_file(origin, output, budget-size)["size"]
            count += 1
        if count > entries or size > budget:
            raise SandboxUnavailable("SDK staging budget exceeded")
    if not all((target / marker).exists() for marker in _SDK_LAYOUT[name][0]):
        raise SandboxUnavailable("Incomplete SDK staging")
    return target, size, count


def _toolchains(work, requested, cancelled=None):
    """Only fixed runtimes and selected SDK subtrees copied into this run."""
    paths = []
    env = {}
    sdk_bytes = sdk_entries = 0
    if "python" in requested:
        python = _stage_python(work)
        paths.append(str(python.parent))
        # Offline dependencies are copied with the project, never resolved in a
        # host venv or from a user profile. This modifies only the staged runtime.
        for config in python.parent.glob("python*._pth"):
            with config.open("a", encoding="utf-8") as handle:
                handle.write("\n../project\n../project/vendor\n")
    if "node" in requested:
        configured = os.environ.get("PLA_EXECUTION_NODE")
        if not configured:
            raise SandboxUnavailable("Desktop bundled Node unavailable")
        source = Path(configured).resolve()
        if source.name.casefold() != "node.exe":
            raise SandboxUnavailable("Invalid bundled Node path")
        target = work / ".pla-sandbox-node"
        target.mkdir()
        _copy_file(source, target / "node.exe", 128 * 1024 * 1024)
        runtime = source.parent / "node-runtime"
        if runtime.is_dir():
            snapshot_tree(runtime, target / "runtime", budget=128 * 1024 * 1024)
        paths.append(str(target))
        if runtime.is_dir():
            paths.append(str(target / "runtime"))
        # Node's ordinary realpath walker probes inaccessible drive ancestors.
        # Within the copied tree, resolving modules without canonicalizing symlinks
        # is safe: snapshot/transfer reject links and the OS still enforces access.
        env["NODE_OPTIONS"] = "--preserve-symlinks --preserve-symlinks-main"
        # Each sandbox job has a fresh private Node tree; the compile cache is
        # not reused across jobs. Its initialization hung in a real long-path
        # AppContainer npm run. Disable it only in this job's child environment.
        env["NODE_DISABLE_COMPILE_CACHE"] = "1"
        env["PLA_SANDBOX_NODE_EXE"] = str(target / "node.exe")
        npm_bin = target / "runtime" / "node_modules" / "npm" / "bin"
        env["PLA_SANDBOX_NPM_CLI"] = str(npm_bin / "npm-cli.js")
        env["PLA_SANDBOX_NPX_CLI"] = str(npm_bin / "npx-cli.js")
        # Do not inherit credentials, shared caches, or host npm settings.
        user_config = work / ".pla-sandbox-npmrc-user"
        global_config = work / ".pla-sandbox-npmrc-global"
        user_config.touch()
        global_config.touch()
        env.update(npm_config_offline="true", npm_config_cache=str(work / ".pla-sandbox-npm-cache"),
                   npm_config_userconfig=str(user_config), npm_config_globalconfig=str(global_config))
    if "git" in requested:
        # Git for Windows under Program Files is a fixed system installation.
        # No PATH lookup or caller-supplied executable, global config or credentials.
        git = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "mingw64" / "bin" / "git.exe"
        if not git.is_file():
            raise SandboxUnavailable("Fixed Git for Windows installation unavailable")
        paths.append(str(git.parent))
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(work / ".pla-sandbox-empty-gitconfig"),
                   GIT_TERMINAL_PROMPT="0", GIT_TEMPLATE_DIR=str(work / ".pla-sandbox-git-template"))
        env["GIT_CEILING_DIRECTORIES"] = str(work)
        (work / ".pla-sandbox-empty-gitconfig").touch()
        (work / ".pla-sandbox-git-template").mkdir()
    for name in (item for item in requested if item in _SDK_LAYOUT):
        sdk, size, count = _stage_sdk(work, name, MAX_SDK_BYTES-sdk_bytes, MAX_SDK_ENTRIES-sdk_entries, cancelled)
        sdk_bytes += size
        sdk_entries += count
        paths.append(str(sdk if name == "dotnet" else sdk / "bin"))
        if name == "java":
            env.update(JAVA_HOME=str(sdk), JAVA_TOOL_OPTIONS='-Xmx512m -XX:ActiveProcessorCount=2 -Djava.io.tmpdir="' + str(work) + '"')
        elif name == "go":
            env.update(GOROOT=str(sdk), GOPATH=str(work / ".pla-sandbox-gopath"), GOCACHE=str(work / ".pla-sandbox-go-cache"),
                       GOMODCACHE=str(work / ".pla-sandbox-go-mod"), GOENV="off", GOPROXY="off", GOSUMDB="off",
                       GOTOOLCHAIN="local", GOMAXPROCS="2", CGO_ENABLED="0", GOTMPDIR=str(work))
        elif name == "dotnet":
            # NuGet.Core on Windows derives machine-wide configuration from
            # these environment variables, not DOTNET_CLI_HOME. Point them at
            # an empty private directory, never the host ProgramData/config.
            machine_config = work / ".pla-sandbox-dotnet-machine"
            machine_config.mkdir()
            env.update(DOTNET_ROOT=str(sdk), DOTNET_CLI_HOME=str(work), DOTNET_MULTILEVEL_LOOKUP="0",
                       DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_SKIP_FIRST_TIME_EXPERIENCE="1", DOTNET_NOLOGO="1",
                       DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE="true", DOTNET_ADD_GLOBAL_TOOLS_TO_PATH="0",
                       DOTNET_CLI_UI_LANGUAGE="en-US", MSBUILDENABLEWORKLOADRESOLVER="false",
                       MSBUILDDISABLENODEREUSE="1",
                       NUGET_PACKAGES=str(work / ".pla-sandbox-nuget"), NUGET_HTTP_CACHE_PATH=str(work / ".pla-sandbox-nuget-http"))
            env.update({"PROGRAMDATA": str(machine_config), "ALLUSERSPROFILE": str(machine_config),
                        "PROGRAMFILES": str(machine_config), "PROGRAMFILES(X86)": str(machine_config),
                        "NUGET_SCRATCH": str(work / ".pla-sandbox-nuget-scratch")})
            config = work / ".pla-sandbox-NuGet.Config"
            config.write_text('<?xml version="1.0" encoding="utf-8"?><configuration><packageSources><clear /></packageSources></configuration>', encoding="utf-8")
            env["PLA_SANDBOX_NUGET_CONFIG"] = str(config)
        else:
            linker = sdk / "lib/rustlib/x86_64-pc-windows-gnu/bin/self-contained"
            paths.append(str(linker))
            env.update(CARGO_HOME=str(work / ".pla-sandbox-cargo"), CARGO_NET_OFFLINE="true", CARGO_BUILD_JOBS="2",
                       CARGO_TARGET_DIR=str(work / ".pla-sandbox-rust-target"),
                       RUSTC=str(sdk / "bin/rustc.exe"), RUSTUP_HOME=str(work / ".pla-sandbox-rustup"))
            if (linker / "x86_64-w64-mingw32-gcc.exe").is_file():
                env["CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER"] = str(linker / "x86_64-w64-mingw32-gcc.exe")
    return paths, env, (sdk_bytes, sdk_entries)


def _seed_git_repository(tree):
    """Initialize only the detached sandbox copy, without host Git metadata.

    Native Git init probes inaccessible drive ancestors in AppContainer. A
    minimal standard repository structure is sufficient for normal local Git
    operations, avoiding those probes without changing any ACL.
    """
    metadata = tree / ".git"
    if metadata.exists():
        _ordinary(metadata, directory=True)
        return
    for name in ("objects", "refs/heads", "refs/tags"):
        (metadata / name).mkdir(parents=True, exist_ok=True)
    (metadata / "HEAD").write_text("ref: refs/heads/main\n", encoding="ascii")
    (metadata / "config").write_text("[core]\nrepositoryformatversion = 0\nbare = false\n", encoding="ascii")


def output_page(raw, cursor, oldest, end, terminal, encoding):
    """Advance byte cursors only over complete decoded code units."""
    if encoding not in ("utf-8", "cp936", "base64"):
        raise ValueError("Unsupported output encoding")
    start = max(cursor, oldest)
    consumed = len(raw)
    if encoding == "base64":
        content = base64.b64encode(raw).decode("ascii")
    else:
        decoder = codecs.getincrementaldecoder(encoding)(errors="replace")
        content = decoder.decode(raw, final=terminal and start + len(raw) == end)
        consumed -= len(decoder.getstate()[0])
    return {"content": content, "encoding": encoding, "cursor": start + consumed,
            "available_until": end, "truncated_before": cursor < oldest}


def _save_terminal_output(project, job, request_id):
    """Retain only latest verified run output inside the private project store."""
    remaining = MAX_PROJECT_OUTPUT
    evidence = {}
    for channel in ("stdout", "stderr"):
        path = job / (channel + ".bin")
        size = _ordinary(path).st_size
        kept = min(size, remaining)
        with path.open("rb") as src:
            src.seek(size - kept)
            raw = src.read(kept)
        if len(raw) != kept:
            raise ValueError("Verified execution output changed")
        target = project / ("output-" + validate_id(request_id) + "." + channel)
        with target.open("xb") as dst:
            dst.write(raw)
            dst.flush()
            os.fsync(dst.fileno())
        evidence[channel] = {"size": kept, "oldest": size - kept, "end": size,
                             "sha256": hashlib.sha256(raw).hexdigest()}
        remaining -= kept
    return evidence


def _prune_terminal_output(project, keep):
    for name in project.iterdir():
        if re.fullmatch(r"output-[0-9a-f]{32}\.(stdout|stderr)", name.name) and not name.name.startswith("output-" + keep + "."):
            try:
                _ordinary(name)
                name.unlink()
            except OSError:
                pass


def read_project_execution(request_id, policy_loader, request, *, storage=None, owner=LOCAL_OWNER):
    validate_id(request_id)
    for project in _store(storage).iterdir():
        if not ID.fullmatch(project.name):
            continue
        try:
            _ordinary(project, directory=True)
            meta = _read_meta(project)
        except (OSError, ValueError):
            continue
        receipt = meta.get("last_execution") or {}
        if receipt.get("execution_request_id") != request_id:
            continue
        _check_owner(meta, owner)
        _current_policy(meta, policy_loader)
        if not receipt.get("output"):
            raise KeyError("No verified terminal output retained for this receipt")
        streams = {}
        for channel in ("stdout", "stderr"):
            evidence = receipt["output"][channel]
            oldest, end = evidence["oldest"], evidence["end"]
            cursor = request.get(channel + "_cursor", 0)
            if type(cursor) is not int or not 0 <= cursor <= end:
                raise ValueError("Invalid output cursor")
            path = project / ("output-" + request_id + "." + channel)
            if _ordinary(path).st_size != evidence["size"]:
                raise ValueError("Retained output size changed")
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != evidence["sha256"]:
                raise ValueError("Retained output integrity check failed")
            offset = max(cursor, oldest) - oldest
            streams[channel] = output_page(data[offset:offset+32768], cursor, oldest, end, True,
                                           request.get("output_encoding", "utf-8"))
        return {"status": receipt["status"], "execution_request_id": request_id, "project_id": project.name,
                "generation": receipt.get("result_generation", receipt["generation"]),
                "returncode": receipt.get("returncode"), "token_verified": receipt.get("token_verified", False),
                "snapshot_promoted": receipt.get("snapshot_promoted", False),
                "host_workspace_modified": False, "host_fallback": False, "retry_safe": False,
                "incremental_output": streams, "retained_terminal_output": True}
    raise KeyError("Unknown project execution or retained terminal output")


def run_project(spec, policy_loader, request_id, *, storage=None, cancelled=None, progress=None, input_queue=None, owner=LOCAL_OWNER):
    project_id = spec["project_id"]
    project = _project(project_id, storage)
    with _LOCK:
        if project_id in _ACTIVE:
            raise ValueError("Project already has an active execution")
        _ACTIVE.add(project_id)
    job = None
    try:
        meta = _read_meta(project)
        _check_owner(meta, owner)
        _current_policy(meta, policy_loader)
        if meta.get("pending_execution"):
            raise ValueError("Project has an interrupted execution; recover the exact pending receipt first")
        runs = _store(storage).parent / "sandbox-runs"
        runs.mkdir(exist_ok=True)
        _ordinary(runs, directory=True)
        job = Path(tempfile.mkdtemp(prefix="r-", dir=runs))
        work = job / "work"
        work.mkdir()
        tree = work / "project"
        generation = meta["generation"]
        copied, _ = snapshot_tree(project / generation, tree, cancelled=cancelled)
        if copied != meta["current"]:
            raise ValueError("Private project snapshot integrity mismatch")
        paths, env, staged_sdk = _toolchains(work, spec["toolchains"], cancelled)
        if "git" in spec["toolchains"]:
            _seed_git_repository(tree)
        env["PLA_SANDBOX_PROJECT"] = str(tree)
        preamble = "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; New-PSDrive -Name PLA -PSProvider FileSystem -Root $env:PLA_SANDBOX_PROJECT -Scope Global | Out-Null; Set-Location PLA:\\; "
        if "node" in spec["toolchains"]:
            # Bind to the staged Node/CLI paths; never resolve a host npm shim.
            preamble += ("function npm { & $env:PLA_SANDBOX_NODE_EXE $env:PLA_SANDBOX_NPM_CLI @args; $global:LASTEXITCODE=$LASTEXITCODE }; "
                         "function npx { & $env:PLA_SANDBOX_NODE_EXE $env:PLA_SANDBOX_NPX_CLI @args; $global:LASTEXITCODE=$LASTEXITCODE }; ")
        shell = spec.get("shell", "powershell")
        if shell == "cmd":
            executable = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe"
            if not executable.is_file():
                raise SandboxUnavailable("Fixed Windows CMD unavailable")
            command_file = work / ".pla-sandbox-command.cmd"
            command_file.write_bytes(("@echo off\r\nchcp 65001 >nul\r\n" + spec["cmd"].replace("\r\n", "\n").replace("\n", "\r\n") + "\r\n").encode("utf-8"))
            # Fixed relative path, no command-line quoting of model text.
            argv = [str(executable), "/d", "/q", "/c", r"..\.pla-sandbox-command.cmd"]
        elif len(spec["cmd"].encode("utf-16-le")) <= 16000:
            argv = _shell_argv(shell, preamble + spec["cmd"])
        else:
            # Large scripts travel as UTF-8 data in the disposable workspace,
            # not as a Windows command line. The same contained PowerShell
            # language mode evaluates them; no host-side invocation.
            command_file = work / ".pla-sandbox-command.ps1"
            command_file.write_text(spec["cmd"], encoding="utf-8-sig")
            argv = _shell_argv(shell, preamble + "New-PSDrive -Name PLA_SCRIPT -PSProvider FileSystem -Root $env:PLA_SANDBOX_WORK -Scope Global | Out-Null; Invoke-Expression (Get-Content -Raw -LiteralPath 'PLA_SCRIPT:\\.pla-sandbox-command.ps1')")
        next_check = 0.0
        revoked_latched = False
        def revoked():
            nonlocal next_check, revoked_latched
            if revoked_latched or (cancelled and cancelled()):
                return True
            if time.monotonic() < next_check:
                return False
            next_check = time.monotonic() + .25
            try:
                _current_policy(meta, policy_loader)
                return False
            except Exception:
                revoked_latched = True
                return True
        _current_policy(meta, policy_loader)
        if revoked():
            raise SandboxUnavailable("Project authorization revoked before launch")
        profile_id = uuid4().hex
        meta["pending_execution"] = {"execution_request_id":request_id, "generation":generation,
                                     "command_sha256":hashlib.sha256(spec["cmd"].encode("utf-8")).hexdigest(),
                                     "run_directory":job.name, "profile_id":profile_id, "submitted":time.time(), "shell":shell}
        _write_meta(project, meta)
        result = launch_appcontainer(argv, job, timeout=spec["timeout"], cancelled=revoked,
            max_capture=MAX_PROJECT_OUTPUT, cwd=tree, tool_paths=paths, tool_env=env,
            stdin=spec["stdin"], progress=progress, project=True, input_queue=input_queue, profile_id=profile_id,
            staged_sdk=staged_sdk)
        retained = _save_terminal_output(project, job, request_id) if result.get("process_tree") == "job_confirmed_empty" else None
        if result["status"] in {"completed", "failed"} and result.get("process_tree") == "job_confirmed_empty" and not revoked():
            new_generation = uuid4().hex
            destination = project / new_generation
            try:
                current, _ = snapshot_tree(tree, destination, cancelled=revoked)
                _current_policy(meta, policy_loader)
                meta.update(generation=new_generation, current=current,
                            last_execution={**meta.pop("pending_execution"), "status": result["status"],
                                            "time": time.time(), "returncode": result["returncode"],
                                            "token_verified": result["token_verified"], "result_generation":new_generation,
                                            "snapshot_promoted":True, "output":retained})
                _write_meta(project, meta)
            except BaseException:
                shutil.rmtree(_fs_path(destination), ignore_errors=True)
                raise
            # Retain only current generation; old generation cannot be modified by a child.
            shutil.rmtree(_fs_path(project / generation), ignore_errors=True)
            result.update(generation=new_generation, changes=len(project_diff(meta)), snapshot_promoted=True)
        else:
            result.update(generation=generation, snapshot_promoted=False)
            meta["last_execution"] = {**meta.pop("pending_execution"), "status":result["status"],
                                      "time":time.time(), "snapshot_promoted":False, "output":retained,
                                      "returncode":result.get("returncode"), "token_verified":result.get("token_verified", False)}
            _write_meta(project, meta)
        _prune_terminal_output(project, request_id)
        return {**result, "project_id": project_id, "host_workspace_modified": False}
    finally:
        if job is not None:
            shutil.rmtree(_fs_path(job), ignore_errors=True)
        with _LOCK:
            _ACTIVE.discard(project_id)


def recover_project(project_id, execution_request_id, policy_loader, *, storage=None, owner=LOCAL_OWNER):
    """Discard only an interrupted disposable run; never rerun a script.

    The same Runner serializes operations; a replacement Runner holds the
    existing state mutex and the dead Runner's kill-on-close Job is gone.
    """
    project = _project(project_id, storage)
    with _LOCK:
        if project_id in _ACTIVE:
            raise ValueError("Execution is still active; poll or cancel it")
        meta = _read_meta(project)
        _check_owner(meta, owner)
        _current_policy(meta, policy_loader)
        pending = meta.get("pending_execution")
        if not pending or pending["execution_request_id"] != validate_id(execution_request_id):
            raise ValueError("No matching interrupted execution receipt")
        dirname = pending["run_directory"]
        if not isinstance(dirname, str) or not re.fullmatch(r"r-[A-Za-z0-9_-]{8}", dirname):
            raise ValueError("Invalid private run directory identity")
        interrupted = _store(storage).parent / "sandbox-runs" / dirname
        if interrupted.exists():
            _ordinary(interrupted, directory=True)
            shutil.rmtree(_fs_path(interrupted))
        warning = cleanup_interrupted_profile(validate_id(pending["profile_id"])) if pending.get("profile_id") else None
        meta["last_execution"] = {**pending, "status":"indeterminate_discarded", "time":time.time(), "snapshot_promoted":False}
        if warning:
            meta["last_execution"]["profile_cleanup_warning"] = warning
        meta.pop("pending_execution")
        _write_meta(project, meta)
        _prune_terminal_output(project, "")
    return {"status":"completed", "project_id":project_id, "generation":meta["generation"],
            "recovered_execution":execution_request_id, "replayed":False, "snapshot_promoted":False,
            "profile_cleanup_warning":warning}


def publish_project(spec, policy_loader, request_id, *, storage=None, cancelled=None, owner=LOCAL_OWNER):
    """Use PLA's existing transactional changeset with verified snapshot bytes.

    Publication is explicit, generation-bound, and requires the live root's
    write authorization. Neither commands nor binary contents execute on host.
    """
    from project.changeset_manager import apply_changeset, MAX_TOTAL_OUTPUT_BYTES
    from runtime.file_publication_checkpoints import file_evidence
    project_id = spec["project_id"]
    project = _project(project_id, storage)
    with _LOCK:
        if project_id in _ACTIVE:
            raise ValueError("Project has an active operation")
        _ACTIVE.add(project_id)
    try:
        meta = _read_meta(project)
        _check_owner(meta, owner)
        policy, source = _current_policy(meta, policy_loader, write=True)
        if meta["generation"] != spec["generation"]:
            raise ValueError("Stale project generation; inspect current changes")
        if meta.get("pending_execution"):
            raise ValueError("Recover the interrupted execution before publication")
        if meta.get("publication_pending"):
            raise ValueError("Previous publication outcome uncertain; inspect host files manually before closing snapshot")
        diff = {item["path"]: item for item in project_diff(meta)}
        changes, raw, evidence = [], {}, []
        total = 0
        for name in spec["paths"]:
            if name not in diff:
                raise ValueError("Selected path is not a current publishable change")
            item = diff[name]
            relative = _relative(name)
            target = source / relative
            # Resolve root-relative paths, never caller-supplied destinations.
            supplied = (Path(meta["cwd"]) / relative).as_posix()
            if policy.resolve(meta["root"], supplied, "write").target != target:
                raise ValueError("Publication destination escaped source directory")
            if target.exists():
                _ordinary(target)
            # Do not follow links, even a link within the authorized root.
            parent = target.parent
            while parent != source:
                if parent.exists():
                    _ordinary(parent, directory=True)
                parent = parent.parent
            actual = file_evidence(target)
            if actual != item["before"]:
                return {"status":"conflict", "project_id":project_id, "path":name,
                        "expected":item["before"], "actual":actual, "host_workspace_modified":False}
            if item["after"] is not None:
                staged = project / meta["generation"] / relative
                size = _ordinary(staged).st_size
                total += size
                if total > MAX_TOTAL_OUTPUT_BYTES:
                    raise ValueError("Publication exceeds transaction byte budget")
                with staged.open("rb") as stream:
                    payload = stream.read(size + 1)
                if len(payload) != size or hashlib.sha256(payload).hexdigest() != item["after"]["sha256"]:
                    raise ValueError("Private snapshot artifact integrity mismatch")
                raw[supplied] = payload
            changes.append({"path":supplied, "operation":item["operation"],
                            "expected_sha256":item["before"]["sha256"] if item["before"] else None})
            evidence.append(item)
        if cancelled and cancelled():
            return {"status":"cancelled", "host_workspace_modified":False}
        _current_policy(meta, policy_loader, write=True)
        receipt = {"execution_request_id":request_id, "generation":meta["generation"],
                   "status":"dispatch_uncertain", "changes":evidence, "timestamp":time.time()}
        meta["publication_pending"] = receipt
        _write_meta(project, meta)
        def admit_publication():
            if cancelled and cancelled():
                raise InterruptedError("Project publication cancelled before commit")
            return _current_policy(meta, policy_loader, write=True)
        result = apply_changeset(changes, meta["root"], _snapshot_bytes=raw,
                                 _snapshot_admission=admit_publication)
        receipt["transaction"] = result
        if result["status"] == "completed":
            verified = all(file_evidence(source / _relative(item["path"])) == item["after"] for item in evidence)
            receipt["status"] = "destination_verified" if verified else "publication_returned_unverified"
            if verified:
                for item in evidence:
                    if item["after"] is None:
                        meta["original"].pop(item["path"], None)
                    else:
                        meta["original"][item["path"]] = item["after"]
        else:
            receipt["status"] = "rolled_back_or_not_dispatched" if not result.get("unrestored_paths") else "rollback_incomplete"
        meta["last_publication"] = receipt
        if receipt["status"] in {"destination_verified", "rolled_back_or_not_dispatched"}:
            meta.pop("publication_pending", None)
        _write_meta(project, meta)
        return {"status":"completed" if receipt["status"] == "destination_verified" else "failed",
                "project_id":project_id, "receipt":receipt, "retry_safe":False,
                "host_workspace_modified":bool(result.get("files_applied"))}
    finally:
        with _LOCK:
            _ACTIVE.discard(project_id)


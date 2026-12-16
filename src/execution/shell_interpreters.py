"""Discovery and launch construction for explicitly reviewed Windows shells.

This module is the single interpreter registry shared by one-shot reviewed
commands and persistent Host Shell sessions. It never grants permission and
never launches a shell merely because it was discovered.
"""
from __future__ import annotations

from dataclasses import dataclass
import base64
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Callable
from uuid import uuid4


SHELLS = ("powershell", "pwsh", "cmd", "git-bash", "wsl")
MAX_SCRIPT_CHARACTERS = 10_000
_WSL_PGID_MARKER = "__PLA_WSL_PGID__"


class ShellUnavailable(RuntimeError):
    def __init__(self, shell: str, diagnostic: str):
        super().__init__(diagnostic)
        self.shell = shell
        self.diagnostic = diagnostic


@dataclass(frozen=True)
class ShellInterpreter:
    shell: str
    display_name: str
    executable: Path | None
    available: bool
    diagnostic: str | None = None
    distribution: str | None = None
    distributions: tuple[str, ...] = ()
    install_source: str | None = None
    git_root: Path | None = None


@dataclass
class ShellLaunch:
    interpreter: ShellInterpreter
    argv: tuple[str, ...]
    cwd: Path
    env: dict[str, str]
    metadata: dict[str, str | None]
    cleanup: Callable[[], None] | None = None
    terminate: Callable[[], None] | None = None


def _system_root() -> Path:
    return Path(os.environ.get("SystemRoot", r"C:\Windows"))


def _local_file(path: Path | None) -> Path | None:
    if path is None:
        return None
    try:
        resolved = path.resolve(strict=True)
        if not resolved.is_file() or str(resolved).startswith("\\\\"):
            return None
        return resolved
    except (OSError, RuntimeError, ValueError):
        return None


def _wsl_text(raw: bytes) -> str:
    if not raw:
        return ""
    # WSL's Windows console commands commonly emit UTF-16LE even when stdout
    # is redirected. Fall back to UTF-8 for newer implementations.
    if len(raw) >= 2 and raw[1] == 0:
        return raw.decode("utf-16-le", errors="replace").replace("\x00", "").lstrip("\ufeff")
    return raw.decode("utf-8", errors="replace").replace("\x00", "").lstrip("\ufeff")


def _wsl_distributions(executable: Path) -> tuple[tuple[str, ...], str | None]:
    try:
        result = subprocess.run(
            [str(executable), "--list", "--quiet"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=8, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return (), "WSL distribution discovery timed out"
    except OSError as exc:
        return (), f"WSL could not be queried: {type(exc).__name__}"
    if result.returncode != 0:
        detail = (_wsl_text(result.stderr) or _wsl_text(result.stdout)).strip()
        return (), (detail[:500] or f"wsl.exe --list --quiet exited with code {result.returncode}")
    rows = []
    for line in _wsl_text(result.stdout).splitlines():
        value = line.strip().lstrip("* ").strip()
        folded = value.casefold()
        if value and folded != "name" and "no installed distribution" not in folded:
            rows.append(value)
    return tuple(dict.fromkeys(rows)), None


def _git_bash_candidates() -> list[tuple[Path, str, Path]]:
    candidates: list[tuple[Path, str, Path]] = []
    roots = []
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        value = os.environ.get(key)
        if value:
            roots.append(Path(value) / "Git")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(Path(local) / "Programs" / "Git")
    git = shutil.which("git.exe") or shutil.which("git")
    if git:
        git_path = Path(git)
        if git_path.parent.name.casefold() == "cmd":
            roots.insert(0, git_path.parent.parent)
    seen = set()
    for root in roots:
        for relative, source in ((Path("bin") / "bash.exe", "git_installation"),
                                 (Path("usr") / "bin" / "bash.exe", "git_installation")):
            path = _local_file(root / relative)
            if path is None or str(path).casefold() in seen:
                continue
            seen.add(str(path).casefold())
            candidates.append((path, source, root.resolve()))
    return candidates


def discover_shells() -> dict:
    """Report actual interpreter availability; no PATH mutation or permission change."""
    if os.name != "nt":
        return {
            "platform": os.name,
            "elevation": "unknown",
            "shells": [{"id": shell, "display_name": shell, "available": False,
                        "diagnostic": "PLA Host Shell currently supports Windows only"} for shell in SHELLS],
        }
    system = _system_root() / "System32"
    powershell = _local_file(system / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    cmd = _local_file(system / "cmd.exe")
    program_files = [Path(os.environ.get(key, "")) for key in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(key)]
    pwsh_candidates = [base / "PowerShell" / "7" / "pwsh.exe" for base in program_files]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        pwsh_candidates.append(Path(local) / "Programs" / "PowerShell" / "7" / "pwsh.exe")
    located_pwsh = shutil.which("pwsh.exe") or shutil.which("pwsh")
    if located_pwsh:
        pwsh_candidates.append(Path(located_pwsh))
    pwsh = next((item for candidate in pwsh_candidates if (item := _local_file(candidate)) is not None), None)
    git_candidates = _git_bash_candidates()
    wsl = _local_file(system / "wsl.exe")
    if wsl is None:
        located_wsl = shutil.which("wsl.exe")
        wsl = _local_file(Path(located_wsl)) if located_wsl else None
    distributions, wsl_error = _wsl_distributions(wsl) if wsl else ((), "wsl.exe is not installed")
    try:
        import ctypes
        elevated = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        elevated = None

    entries = [
        ShellInterpreter("powershell", "Windows PowerShell 5.1", powershell, powershell is not None,
                         None if powershell else "Windows PowerShell 5.1 executable was not found",
                         install_source="Windows system component"),
        ShellInterpreter("pwsh", "PowerShell 7", pwsh, pwsh is not None,
                         None if pwsh else "PowerShell 7 (pwsh.exe) is not installed in known locations or PATH",
                         install_source="PowerShell 7 installation"),
        ShellInterpreter("cmd", "Windows Command Prompt", cmd, cmd is not None,
                         None if cmd else "cmd.exe was not found under the Windows system directory",
                         install_source="Windows system component"),
    ]
    if git_candidates:
        path, source, root = git_candidates[0]
        entries.append(ShellInterpreter("git-bash", "Git Bash", path, True,
                                        install_source=source, git_root=root))
    else:
        entries.append(ShellInterpreter("git-bash", "Git Bash", None, False,
                                        "Git Bash was not found in standard Git installations or alongside git.exe"))
    wsl_available = wsl is not None and bool(distributions) and wsl_error is None
    if wsl is None:
        diagnostic = "Windows Subsystem for Linux (wsl.exe) is not installed"
    elif wsl_error:
        diagnostic = wsl_error
    elif not distributions:
        diagnostic = "WSL is installed, but no Linux distribution is registered; install a distribution before use"
    else:
        diagnostic = None
    entries.append(ShellInterpreter("wsl", "Windows Subsystem for Linux", wsl, wsl_available,
                                    diagnostic, distributions=distributions,
                                    install_source="Windows Subsystem for Linux"))
    return {
        "platform": "windows",
        "elevation": "elevated" if elevated else "standard" if elevated is False else "unknown",
        "admin_shell_supported": False,
        "admin_shell_diagnostic": "Administrator-token execution is not supported; PLA Desktop must run unelevated. No implicit UAC elevation is attempted.",
        "shells": [{
            "id": item.shell,
            "display_name": item.display_name,
            "available": item.available,
            "executable": str(item.executable) if item.executable else None,
            "install_source": item.install_source,
            "distribution_count": len(item.distributions) if item.shell == "wsl" else None,
            "distributions": list(item.distributions) if item.shell == "wsl" else None,
            "diagnostic": item.diagnostic,
        } for item in entries],
    }


def resolve_interpreter(shell: str, distribution: str | None = None) -> ShellInterpreter:
    if not isinstance(shell, str) or shell not in SHELLS:
        raise ValueError(f"shell must be one of: {', '.join(SHELLS)}")
    catalog = discover_shells()
    item = next(row for row in catalog["shells"] if row["id"] == shell)
    if not item["available"]:
        raise ShellUnavailable(shell, item.get("diagnostic") or f"{item['display_name']} is unavailable")
    distributions = tuple(item.get("distributions") or ())
    selected = None
    if shell == "wsl":
        if distribution is not None:
            if not isinstance(distribution, str) or not distribution.strip() or len(distribution) > 128:
                raise ValueError("WSL distribution must be a non-empty registered distribution name")
            if distribution not in distributions:
                raise ShellUnavailable("wsl", f"WSL distribution {distribution!r} is not registered; available: {', '.join(distributions)}")
            selected = distribution
        elif len(distributions) == 1:
            selected = distributions[0]
        else:
            raise ShellUnavailable("wsl", "Multiple WSL distributions are registered; choose one using runtime.shell_catalog")
    elif distribution is not None:
        raise ValueError("distribution is only valid when shell='wsl'")
    executable = Path(item["executable"]) if item.get("executable") else None
    root = None
    if shell == "git-bash" and executable:
        root = executable.parent.parent.parent if executable.parent.parent.name.casefold() == "usr" else executable.parent.parent
    return ShellInterpreter(shell, item["display_name"], executable, True,
                            distribution=selected, distributions=distributions,
                            install_source=item.get("install_source"), git_root=root)


def _child_environment(interpreter: ShellInterpreter) -> dict[str, str]:
    keep = {
        "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATH", "PATHEXT",
        "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA",
        "APPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA",
        "USERNAME", "USERDOMAIN", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
    }
    env = {key: value for key, value in os.environ.items() if key.upper() in keep}
    if interpreter.shell == "git-bash" and interpreter.git_root:
        profile = env.get("USERPROFILE")
        if profile:
            env["HOME"] = profile
        env.update({
            "MSYSTEM": "MINGW64",
            "MSYSTEM_PREFIX": "/mingw64",
            "MSYSTEM_CARCH": "x86_64",
            "MSYSTEM_CHOST": "x86_64-w64-mingw32",
            "MINGW_PREFIX": "/mingw64",
            "CHERE_INVOKING": "1",
            "MSYS2_PATH_TYPE": "inherit",
        })
        extra = [interpreter.git_root / "usr" / "bin", interpreter.git_root / "mingw64" / "bin",
                 interpreter.git_root / "cmd"]
        env["PATH"] = os.pathsep.join([*(str(p) for p in extra if p.is_dir()), env.get("PATH", "")])
    # WSLENV, PYTHONPATH, PYTHONHOME, PowerShell profile hooks and arbitrary
    # PLA/Tunnel credential variables are intentionally not inherited.
    return env


def _wsl_run(interpreter: ShellInterpreter, args: list[str], *, timeout: float = 10) -> subprocess.CompletedProcess:
    if interpreter.shell != "wsl" or not interpreter.executable or not interpreter.distribution:
        raise ValueError("A resolved WSL interpreter is required")
    return subprocess.run(
        [str(interpreter.executable), "--distribution", interpreter.distribution, "--exec", *args],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=timeout, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _wsl_path(interpreter: ShellInterpreter, windows_path: Path) -> str:
    result = _wsl_run(interpreter, ["/usr/bin/wslpath", "-u", str(windows_path)], timeout=12)
    if result.returncode != 0:
        detail = (_wsl_text(result.stderr) or _wsl_text(result.stdout)).strip()
        raise ShellUnavailable("wsl", detail[:500] or "The selected WSL distribution cannot translate this Windows working directory")
    value = _wsl_text(result.stdout).strip()
    if not value.startswith("/") or "\n" in value:
        raise ShellUnavailable("wsl", "WSL returned an invalid Linux working-directory path")
    return value


def _verify_wsl_runtime(interpreter: ShellInterpreter) -> None:
    result = _wsl_run(interpreter, ["/bin/bash", "-c",
        "test -x /usr/bin/setsid && test -x /usr/bin/wslpath && test -x /usr/bin/timeout && test -x /bin/kill"], timeout=12)
    if result.returncode != 0:
        raise ShellUnavailable("wsl", "The selected WSL distribution lacks one or more required tools: bash, setsid, wslpath, timeout or kill")


def _working_directory(interpreter: ShellInterpreter, cwd: Path) -> tuple[Path, str | None]:
    target = Path(cwd).resolve(strict=True)
    if not target.is_dir():
        raise ValueError("Host Shell working directory must be an existing directory")
    if interpreter.shell == "wsl":
        _verify_wsl_runtime(interpreter)
        return target, _wsl_path(interpreter, target)
    return target, None


def build_interactive_launch(shell: str, cwd: Path, *, distribution: str | None = None) -> ShellLaunch:
    interpreter = resolve_interpreter(shell, distribution)
    target, linux_cwd = _working_directory(interpreter, cwd)
    executable = interpreter.executable
    assert executable is not None
    if shell in {"powershell", "pwsh"}:
        argv = (str(executable), "-NoLogo", "-NoProfile", "-NoExit", "-Command",
                "$OutputEncoding=[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); chcp 65001 | Out-Null")
    elif shell == "cmd":
        argv = (str(executable), "/Q", "/D")
    elif shell == "git-bash":
        argv = (str(executable), "--noprofile", "--norc", "-i")
    else:
        wrapper = (f'cd "$1" || exit 126; printf "\\n{_WSL_PGID_MARKER}%s\\n" "$$"; '
                   'exec /bin/bash --noprofile --norc -i')
        argv = (str(executable), "--distribution", interpreter.distribution or "",
                "--exec", "/usr/bin/setsid", "/bin/bash", "-c", wrapper, "PLA_HOST_SHELL", linux_cwd or "/")
    return ShellLaunch(interpreter, argv, target, _child_environment(interpreter),
                       {"shell": shell, "distribution": interpreter.distribution,
                        "executable": str(executable), "elevation": "standard"})


def build_oneshot_launch(shell: str, script: str, cwd: Path, *, distribution: str | None = None,
                         temp_dir: Path | None = None, timeout: int = 300) -> ShellLaunch:
    if not isinstance(script, str) or not script.strip() or len(script) > MAX_SCRIPT_CHARACTERS or "\x00" in script:
        raise ValueError("Shell script must be nonempty, NUL-free and within the 10,000-character limit")
    if type(timeout) is not int or not 1 <= timeout <= 3600:
        raise ValueError("Shell timeout must be between 1 and 3600 seconds")
    interpreter = resolve_interpreter(shell, distribution)
    target, linux_cwd = _working_directory(interpreter, cwd)
    executable = interpreter.executable
    assert executable is not None
    cleanup = None
    terminate = None
    if shell in {"powershell", "pwsh"}:
        wrapper = (
            "$ErrorActionPreference='Stop'; "
            "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
            "$OutputEncoding=[Console]::OutputEncoding; "
            "try {\n" + script + "\n" +
            "if ($null -ne $LASTEXITCODE) { exit $LASTEXITCODE }; exit 0\n" +
            "} catch { [Console]::Error.WriteLine($_.ToString()); exit 1 }"
        )
        encoded = base64.b64encode(wrapper.encode("utf-16-le")).decode("ascii")
        if len(encoded) > 30000:
            raise ValueError("Encoded PowerShell exceeds Windows command-line limit")
        argv = (str(executable), "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded)
    elif shell == "cmd":
        directory = Path(temp_dir) if temp_dir else Path(tempfile.gettempdir())
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / ("pla-shell-" + uuid4().hex + ".cmd")
        content = "@echo off\r\nchcp 65001 >nul\r\n" + script + "\r\nexit /b %ERRORLEVEL%\r\n"
        # cmd.exe does not reliably consume a UTF-8 BOM at the beginning of a
        # batch file: it becomes part of the first command (for example,
        # `\ufeff@echo off`). chcp 65001 above the user script establishes the
        # UTF-8 code page, so write UTF-8 without a BOM.
        path.write_bytes(content.encode("utf-8"))
        cleanup = lambda: path.unlink(missing_ok=True)
        # Pass the batch path as a distinct argument and let CreateProcess quote
        # it once. Pre-quoting here causes cmd.exe /S /C to see literal quotes.
        argv = (str(executable), "/D", "/C", str(path))
    elif shell == "git-bash":
        argv = (str(executable), "--noprofile", "--norc", "-c", script)
    else:
        directory = Path(temp_dir) if temp_dir else Path(tempfile.gettempdir())
        directory.mkdir(parents=True, exist_ok=True)
        pgid_file = directory / ("pla-wsl-pgid-" + uuid4().hex + ".txt")
        linux_pgid_file = _wsl_path(interpreter, pgid_file.parent) + "/" + pgid_file.name
        wrapper = (
            'cd "$3" || exit 126; '
            '/usr/bin/timeout --signal=TERM --kill-after=3s ' + str(timeout) + 's '
            '/bin/bash -c \'/usr/bin/setsid /bin/bash --noprofile --norc -c "$1" & '
            'child=$!; printf "%s\\n" "$child" > "$2"; wait "$child"; rc=$?; '
            '/bin/kill -TERM -- "-$child" 2>/dev/null || true; sleep 0.2; '
            '/bin/kill -KILL -- "-$child" 2>/dev/null || true; exit "$rc"\' PLA_ONESHOT "$1" "$2"'
        )
        argv = (str(executable), "--distribution", interpreter.distribution or "",
                "--exec", "/bin/bash", "-c", wrapper, "PLA_ONESHOT", script, linux_pgid_file, linux_cwd or "/")

        def terminate_wsl_group():
            deadline = __import__("time").monotonic() + 1.5
            pgid = None
            while __import__("time").monotonic() < deadline and pgid is None:
                try:
                    value = pgid_file.read_text(encoding="ascii").strip()
                    if value.isdigit() and int(value) > 1:
                        pgid = int(value)
                except OSError:
                    pass
                if pgid is None:
                    __import__("time").sleep(0.05)
            if pgid is not None:
                terminate_wsl_process_group(interpreter, pgid)

        terminate = terminate_wsl_group
        cleanup = lambda: pgid_file.unlink(missing_ok=True)
    return ShellLaunch(interpreter, argv, target, _child_environment(interpreter),
                       {"shell": shell, "distribution": interpreter.distribution,
                        "executable": str(executable), "elevation": "standard"},
                       cleanup=cleanup, terminate=terminate)


def terminate_wsl_process_group(interpreter: ShellInterpreter, process_group_id: int | None) -> None:
    if interpreter.shell != "wsl" or process_group_id is None or process_group_id <= 1:
        raise RuntimeError("WSL process group is not known; Linux child cleanup cannot be verified")
    script = (
        f'if /bin/kill -0 -- -{process_group_id} 2>/dev/null; then '
        f'/bin/kill -TERM -- -{process_group_id} 2>/dev/null || true; '
        'sleep 0.2; '
        f'/bin/kill -KILL -- -{process_group_id} 2>/dev/null || true; '
        'fi; '
        f'! /bin/kill -0 -- -{process_group_id} 2>/dev/null'
    )
    result = _wsl_run(interpreter, ["/bin/bash", "-c", script], timeout=8)
    if result.returncode != 0:
        detail = (_wsl_text(result.stderr) or _wsl_text(result.stdout)).strip()
        raise RuntimeError(detail[:500] or "WSL process group is still present or could not be inspected")

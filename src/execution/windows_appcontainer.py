"""Windows AppContainer one-shot launcher. No host fallback.

Only callers that create a dedicated disposable workspace may use this module.
The profile has no network capabilities. The child starts suspended, its token
is verified, and a kill-on-close Job is assigned before the first instruction.
"""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
import os
import locale
from pathlib import Path
import subprocess
import stat
import time
import re
from uuid import uuid4

from runtime.runtime_context import checkpoint


class SandboxUnavailable(RuntimeError):
    pass


class STARTUPINFO(C.Structure):
    _fields_ = [("cb", W.DWORD), ("lpReserved", W.LPWSTR), ("lpDesktop", W.LPWSTR),
                ("lpTitle", W.LPWSTR), ("dwX", W.DWORD), ("dwY", W.DWORD),
                ("dwXSize", W.DWORD), ("dwYSize", W.DWORD), ("dwXCountChars", W.DWORD),
                ("dwYCountChars", W.DWORD), ("dwFillAttribute", W.DWORD), ("dwFlags", W.DWORD),
                ("wShowWindow", W.WORD), ("cbReserved2", W.WORD), ("lpReserved2", C.c_void_p),
                ("hStdInput", W.HANDLE), ("hStdOutput", W.HANDLE), ("hStdError", W.HANDLE)]


class STARTUPINFOEX(C.Structure):
    _fields_ = [("StartupInfo", STARTUPINFO), ("lpAttributeList", C.c_void_p)]


class PROCESS_INFORMATION(C.Structure):
    _fields_ = [("hProcess", W.HANDLE), ("hThread", W.HANDLE), ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD)]


class SECURITY_CAPABILITIES(C.Structure):
    _fields_ = [("AppContainerSid", C.c_void_p), ("Capabilities", C.c_void_p),
                ("CapabilityCount", W.DWORD), ("Reserved", W.DWORD)]


class TOKEN_APPCONTAINER_INFORMATION(C.Structure):
    _fields_ = [("TokenAppContainer", C.c_void_p)]


class JOB_ACCOUNTING(C.Structure):
    _fields_ = [("TotalUserTime", C.c_longlong), ("TotalKernelTime", C.c_longlong),
                ("ThisPeriodTotalUserTime", C.c_longlong), ("ThisPeriodTotalKernelTime", C.c_longlong),
                ("TotalPageFaultCount", W.DWORD), ("TotalProcesses", W.DWORD),
                ("ActiveProcesses", W.DWORD), ("TotalTerminatedProcesses", W.DWORD)]


def _bind(dll, name, args, result):
    fn = getattr(dll, name)
    fn.argtypes, fn.restype = args, result
    return fn


def _checked(value, action):
    if not value:
        raise SandboxUnavailable(f"{action}: Win32 error {C.get_last_error()}")
    return value


def _native():
    if os.name != "nt":
        raise SandboxUnavailable("Windows AppContainer is unavailable on this platform")
    return (C.WinDLL("kernel32", use_last_error=True), C.WinDLL("advapi32", use_last_error=True),
            C.WinDLL("userenv", use_last_error=True))


def _verify_token(adv, kernel, process, expected_sid):
    open_token = _bind(adv, "OpenProcessToken", [W.HANDLE, W.DWORD, C.POINTER(W.HANDLE)], W.BOOL)
    get_token = _bind(adv, "GetTokenInformation", [W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.POINTER(W.DWORD)], W.BOOL)
    equal_sid = _bind(adv, "EqualSid", [C.c_void_p, C.c_void_p], W.BOOL)
    close = _bind(kernel, "CloseHandle", [W.HANDLE], W.BOOL)
    token = W.HANDLE()
    _checked(open_token(process, 0x0008, C.byref(token)), "OpenProcessToken")
    try:
        is_app = W.DWORD()
        needed = W.DWORD()
        _checked(get_token(token, 29, C.byref(is_app), C.sizeof(is_app), C.byref(needed)), "TokenIsAppContainer")
        if is_app.value != 1:
            raise SandboxUnavailable("Child is not an AppContainer; refusing to resume")
        needed = W.DWORD()
        get_token(token, 31, None, 0, C.byref(needed))
        if not 1 <= needed.value <= 4096:
            raise SandboxUnavailable("Invalid AppContainer token identity")
        data = C.create_string_buffer(needed.value)
        _checked(get_token(token, 31, data, len(data), C.byref(needed)), "TokenAppContainerSid")
        actual = C.cast(data, C.POINTER(TOKEN_APPCONTAINER_INFORMATION)).contents.TokenAppContainer
        if not actual or not equal_sid(actual, expected_sid):
            raise SandboxUnavailable("Child AppContainer SID mismatch; refusing to resume")
        needed = W.DWORD()
        get_token(token, 30, None, 0, C.byref(needed))
        if not 4 <= needed.value <= 65536:
            raise SandboxUnavailable("Invalid AppContainer capabilities")
        data = C.create_string_buffer(needed.value)
        _checked(get_token(token, 30, data, len(data), C.byref(needed)), "TokenCapabilities")
        if C.cast(data, C.POINTER(W.DWORD)).contents.value != 0:
            raise SandboxUnavailable("Unexpected AppContainer capability grant")
        # Elevation must not be inherited. AppContainer is a low-integrity token.
        elevated = W.DWORD()
        _checked(get_token(token, 20, C.byref(elevated), C.sizeof(elevated), C.byref(needed)), "TokenElevation")
        if elevated.value:
            raise SandboxUnavailable("Unexpected elevated sandbox token")
    finally:
        close(token)


def _acl(work: Path, sid_text: str, *, recursive=False, extended_sdk=False):
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    workspace = str(work)
    if recursive and not workspace.startswith("\\\\?\\"):
        workspace = ("\\\\?\\UNC\\" + workspace[2:] if workspace.startswith("\\\\") else "\\\\?\\" + workspace)
    for args in (["/grant:r", f"*{sid_text}:(OI)(CI)M"], ["/setintegritylevel", "(OI)(CI)L"]):
        # Explicitly grant each staged child in a project copy. The caller has
        # already rejected links and no sandbox process exists yet.
        result = subprocess.run([str(system / "icacls.exe"), workspace, *args, *(["/T", "/Q"] if recursive else [])], shell=False,
            stdin=subprocess.DEVNULL, capture_output=True, timeout=180 if extended_sdk else 60 if recursive else 15, creationflags=0x08000000)
        if result.returncode:
            raise SandboxUnavailable("Failed to assign sandbox-only workspace permissions")


def sandbox_environment(work: Path):
    system = str(Path(os.environ.get("SystemRoot", r"C:\Windows")))
    return {"SystemRoot": system, "WINDIR": system, "SystemDrive": Path(system).drive,
            "COMSPEC": str(Path(system) / "System32" / "cmd.exe"),
            "PATH": str(Path(system) / "System32") + ";" + str(Path(system) / "System32/WindowsPowerShell/v1.0"),
            "PATHEXT": ".COM;.EXE;.BAT;.CMD", "TEMP": str(work), "TMP": str(work),
            "USERPROFILE": str(work), "HOME": str(work), "LOCALAPPDATA": str(work), "APPDATA": str(work),
            "PLA_SANDBOX_WORK": str(work), "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1"}


def _stop_job(job):
    kernel = job._kernel32
    terminate_job = _bind(kernel, "TerminateJobObject", [W.HANDLE, W.UINT], W.BOOL)
    query = _bind(kernel, "QueryInformationJobObject", [W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.c_void_p], W.BOOL)
    _checked(terminate_job(job._handle, 1), "Terminate sandbox process tree")
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        info = JOB_ACCOUNTING()
        _checked(query(job._handle, 1, C.byref(info), C.sizeof(info), None), "Query sandbox process tree")
        if info.ActiveProcesses == 0:
            return
        time.sleep(.05)
    raise SandboxUnavailable("Sandbox process tree did not become empty; refusing output transfer")


def _workspace_over_budget(work, *, entry_limit=2048, byte_limit=128 * 1024 * 1024):
    """Soft quota only: bound traversal and refuse reparse paths, never follow them."""
    # SDK layouts (especially .NET packs) exceed legacy MAX_PATH under a
    # disposable workspace. Use extended local paths for the host scan only.
    if os.name == "nt" and not str(work).startswith("\\\\?\\"):
        work = Path("\\\\?\\" + str(work.absolute()))
    pending = [work]
    count = size = 0
    while pending:
        directory = pending.pop()
        try:
            meta = directory.lstat()
            if getattr(meta, "st_file_attributes", 0) & 0x400 or not stat.S_ISDIR(meta.st_mode):
                return True
            with os.scandir(directory) as entries:
                for entry in entries:
                    count += 1
                    if count > entry_limit:
                        return True
                    try:
                        meta = entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if getattr(meta, "st_file_attributes", 0) & 0x400 or stat.S_ISLNK(meta.st_mode):
                        return True
                    if stat.S_ISDIR(meta.st_mode):
                        pending.append(Path(entry.path))
                    elif stat.S_ISREG(meta.st_mode):
                        size += meta.st_size
                        if size > byte_limit:
                            return True
        except FileNotFoundError:
            if directory == work:
                return True
            continue
        except OSError:
            return True
    return False


def _profile_name(profile_id):
    if not isinstance(profile_id, str) or not re.fullmatch(r"[0-9a-f]{32}", profile_id):
        raise SandboxUnavailable("Invalid private AppContainer profile identity")
    return "PLA.Sandbox." + profile_id


def cleanup_interrupted_profile(profile_id):
    """Only a persisted Runner-owned profile; caller has verified Runner loss."""
    _, _, userenv = _native()
    delete_profile = _bind(userenv, "DeleteAppContainerProfile", [W.LPCWSTR], C.c_long)
    hr = delete_profile(_profile_name(profile_id)) & 0xffffffff
    return None if hr in (0, 0x80070002, 0x80070490) else f"AppContainer profile cleanup returned 0x{hr:08x}"


def launch_appcontainer(argv: list[str], job_dir: Path, *, timeout: int, max_capture: int = 2_000_000, cancelled=None,
                        cwd=None, tool_paths=(), tool_env=None, stdin="", progress=None, project=False, input_queue=None, profile_id=None, staged_sdk=(0, 0)):
    """Run in job_dir/work; stdout/err handles are the only inherited resources.

    The caller must have created a new private job directory. User inputs are
    staged in work, never granted access to actual project directories.
    """
    kernel, adv, userenv = _native()
    import msvcrt
    from types import SimpleNamespace
    from runtime.session_runtime import _WindowsKillOnCloseJob, _JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    if not argv or not Path(argv[0]).is_absolute() or not Path(argv[0]).is_file():
        raise SandboxUnavailable("Sandbox executable must be a fixed existing absolute path")
    if C.windll.shell32.IsUserAnAdmin():
        raise SandboxUnavailable("Sandbox launcher refuses elevated host process")
    sdk_bytes, sdk_entries = staged_sdk
    if (type(sdk_bytes) is not int or type(sdk_entries) is not int or not 0 <= sdk_bytes <= 3*1024**3
            or not 0 <= sdk_entries <= 60000 or (not project and (sdk_bytes or sdk_entries))):
        raise SandboxUnavailable("Invalid trusted SDK staging counters")
    work = job_dir / "work"
    if not work.is_dir() or work.is_symlink() or work.resolve() != work.absolute():
        raise SandboxUnavailable("Expected fresh non-reparse sandbox workspace")
    cwd = work if cwd is None else Path(cwd)
    if not cwd.is_dir() or cwd.resolve() != cwd.absolute() or not cwd.is_relative_to(work):
        raise SandboxUnavailable("Invalid isolated working directory")
    profile = _profile_name(profile_id or uuid4().hex)
    create_profile = _bind(userenv, "CreateAppContainerProfile", [W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, C.c_void_p, W.DWORD, C.POINTER(C.c_void_p)], C.c_long)
    delete_profile = _bind(userenv, "DeleteAppContainerProfile", [W.LPCWSTR], C.c_long)
    free_sid = _bind(adv, "FreeSid", [C.c_void_p], C.c_void_p)
    sid_string = _bind(adv, "ConvertSidToStringSidW", [C.c_void_p, C.POINTER(W.LPWSTR)], W.BOOL)
    local_free = _bind(kernel, "LocalFree", [C.c_void_p], C.c_void_p)
    initialize = _bind(kernel, "InitializeProcThreadAttributeList", [C.c_void_p, W.DWORD, W.DWORD, C.POINTER(C.c_size_t)], W.BOOL)
    update = _bind(kernel, "UpdateProcThreadAttribute", [C.c_void_p, W.DWORD, C.c_size_t, C.c_void_p, C.c_size_t, C.c_void_p, C.c_void_p], W.BOOL)
    delete_attrs = _bind(kernel, "DeleteProcThreadAttributeList", [C.c_void_p], None)
    create_process = _bind(kernel, "CreateProcessW", [W.LPCWSTR, W.LPWSTR, C.c_void_p, C.c_void_p, W.BOOL, W.DWORD, C.c_void_p, W.LPCWSTR, C.c_void_p, C.POINTER(PROCESS_INFORMATION)], W.BOOL)
    resume = _bind(kernel, "ResumeThread", [W.HANDLE], W.DWORD)
    wait = _bind(kernel, "WaitForSingleObject", [W.HANDLE, W.DWORD], W.DWORD)
    close = _bind(kernel, "CloseHandle", [W.HANDLE], W.BOOL)
    terminate = _bind(kernel, "TerminateProcess", [W.HANDLE, W.UINT], W.BOOL)
    exit_code = _bind(kernel, "GetExitCodeProcess", [W.HANDLE, C.POINTER(W.DWORD)], W.BOOL)
    sid = C.c_void_p()
    hr = create_profile(profile, profile, "PLA disposable execution sandbox", None, 0, C.byref(sid))
    if hr != 0 or not sid:
        raise SandboxUnavailable(f"CreateAppContainerProfile failed: 0x{hr & 0xffffffff:08x}")
    info = PROCESS_INFORMATION()
    attributes = None
    job = None
    files = []
    writer_fd = None
    writer = None
    writer_stop = None
    initialized = False
    result = None
    try:
        sid_text = W.LPWSTR()
        _checked(sid_string(sid, C.byref(sid_text)), "ConvertSidToStringSid")
        try:
            _acl(work, sid_text.value, recursive=project, extended_sdk=bool(sdk_bytes))
        finally:
            local_free(C.cast(sid_text, C.c_void_p))
        # Open files outside work. All other bridge handles remain private.
        input_path = job_dir / "stdin.bin"
        if input_queue is not None:
            read_fd, writer_fd = os.pipe()
            input_file = os.fdopen(read_fd, "rb", buffering=0)
        else:
            if stdin:
                input_path.write_bytes(stdin.encode("utf-8"))
            input_file = open(input_path if stdin else os.devnull, "rb")
        files = [input_file, open(job_dir / "stdout.bin", "w+b"), open(job_dir / "stderr.bin", "w+b")]
        handles = (W.HANDLE * 3)(*[msvcrt.get_osfhandle(f.fileno()) for f in files])
        for handle in handles:
            os.set_handle_inheritable(handle, True)
        size = C.c_size_t()
        initialize(None, 2, 0, C.byref(size))
        if not 1 <= size.value <= 65536:
            raise SandboxUnavailable("Invalid process attribute list size")
        attributes = C.create_string_buffer(size.value)
        _checked(initialize(attributes, 2, 0, C.byref(size)), "InitializeProcThreadAttributeList")
        initialized = True
        security = SECURITY_CAPABILITIES(sid, None, 0, 0)
        _checked(update(attributes, 0, 0x00020009, C.byref(security), C.sizeof(security), None, None), "SECURITY_CAPABILITIES")
        _checked(update(attributes, 0, 0x00020002, C.byref(handles), C.sizeof(handles), None, None), "HANDLE_LIST")
        si = STARTUPINFOEX()
        si.StartupInfo.cb = C.sizeof(si)
        si.StartupInfo.dwFlags = 0x100
        si.StartupInfo.hStdInput, si.StartupInfo.hStdOutput, si.StartupInfo.hStdError = handles
        si.lpAttributeList = C.cast(attributes, C.c_void_p)
        command = C.create_unicode_buffer(subprocess.list2cmdline(argv))
        environment = sandbox_environment(work)
        if project:
            environment["PATH"] = os.pathsep.join([*tool_paths, environment["PATH"]])
            environment.update(tool_env or {})
        env = C.create_unicode_buffer("\0".join(f"{k}={v}" for k, v in sorted(environment.items())) + "\0\0")
        flags = 0x00080000 | 0x00000004 | 0x08000000 | 0x00000400
        _checked(create_process(argv[0], command, None, None, True, flags, env, str(cwd), C.byref(si), C.byref(info)), "CreateProcessW AppContainer")
        for handle in handles:
            os.set_handle_inheritable(handle, False)
        _verify_token(adv, kernel, info.hProcess, sid)
        job = _WindowsKillOnCloseJob()
        limits = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        limits.BasicLimitInformation.LimitFlags = 0x2000 | 0x8 | 0x200
        limits.BasicLimitInformation.ActiveProcessLimit = 24 if project else 12
        limits.JobMemoryLimit = (1536 if project else 768) * 1024 * 1024
        _checked(job._kernel32.SetInformationJobObject(job._handle, 9, C.byref(limits), C.sizeof(limits)), "Set sandbox job limits")
        job.assign(SimpleNamespace(_handle=info.hProcess))
        if cancelled is not None and cancelled():
            return {"status": "cancelled", "sandbox_mode": "windows_appcontainer", "token_verified": True, "host_fallback": False}
        if resume(info.hThread) != 1:
            raise SandboxUnavailable("Unexpected suspended process state; refusing execution")
        if input_queue is not None:
            from queue import Empty
            from threading import Event, Thread
            writer_stop = Event()
            input_file.close()  # Only the contained child retains the read end.
            fd = writer_fd
            def deliver_input():
                try:
                    pending = stdin.encode("utf-8")
                    while not writer_stop.is_set():
                        if pending:
                            sent = os.write(fd, pending[:4096])
                            pending = pending[sent:]
                            continue
                        try:
                            item = input_queue.get(timeout=.1)
                        except Empty:
                            continue
                        if item is None:
                            break
                        pending = item
                except OSError:
                    pass  # Child exited, or pipe closed during cancellation.
                finally:
                    os.close(fd)
            writer = Thread(target=deliver_input, name="sandbox-input", daemon=True)
            writer.start()
            writer_fd = None
        deadline = time.monotonic() + timeout
        reason = None
        next_budget_check = 0.0
        cursors = [0, 0]
        def emit_progress(drain=False):
            if progress is None:
                return
            for i, name in enumerate(("stdout", "stderr")):
                with (job_dir / (name + ".bin")).open("rb") as reader:
                    reader.seek(cursors[i])
                    while chunk := reader.read(65536):
                        cursors[i] += len(chunk)
                        progress(name, chunk)
                        if not drain:
                            break
        while True:
            checkpoint()
            if cancelled is not None and cancelled():
                reason = "cancelled"
                break
            state = wait(info.hProcess, 50)
            sizes = [os.fstat(f.fileno()).st_size for f in files[1:]]
            if sum(sizes) > max_capture:
                reason = "output_limit"
                break
            if time.monotonic() >= next_budget_check or state == 0:
                next_budget_check = time.monotonic() + (1.0 if project else .25)
                emit_progress()
                if _workspace_over_budget(work, entry_limit=32000 + sdk_entries if project else 2048,
                                          byte_limit=(512 if project else 128) * 1024 * 1024 + sdk_bytes):
                    reason = "workspace_budget"
                    break
            if state == 0:
                break
            if state != 258:
                raise SandboxUnavailable("Waiting for AppContainer process failed")
            if time.monotonic() >= deadline:
                reason = "timeout"
                break
        code = W.DWORD()
        _checked(exit_code(info.hProcess, C.byref(code)), "GetExitCodeProcess")
        _stop_job(job)  # Verify all descendants are gone before reading artifacts.
        emit_progress(drain=True)
        job.close()
        job = None
        wait(info.hProcess, 5000)
        out = []
        for f in files[1:]:
            size = os.fstat(f.fileno()).st_size
            f.seek(max(0, size - 20_000))
            raw = f.read(20_000)
            try:
                content = raw.decode("utf-8")
                encoding = "utf-8"
            except UnicodeDecodeError:
                encoding = locale.getpreferredencoding(False)
                content = raw.decode(encoding, errors="replace")
            out.append({"content": content, "encoding": encoding, "original_bytes": size, "truncated": size > 20_000})
        result = {"status": reason or ("completed" if code.value == 0 else "failed"),
                "returncode": None if reason else code.value, "stdout": out[0], "stderr": out[1],
                "sandbox_mode": "windows_appcontainer", "token_verified": True, "network": "no_capabilities",
                "process_tree": "job_confirmed_empty", "host_fallback": False}
        return result
    finally:
        if info.hProcess:
            if job is not None:
                job.close()
            terminate(info.hProcess, 1)
            wait(info.hProcess, 5000)
            close(info.hProcess)
        if info.hThread:
            close(info.hThread)
        if writer_stop is not None:
            writer_stop.set()
        if writer is not None:
            writer.join(timeout=2)
        if writer_fd is not None:
            os.close(writer_fd)
        if initialized:
            delete_attrs(attributes)
        for f in files:
            f.close()
        free_sid(sid)
        hr = delete_profile(profile)
        if hr != 0 and result is not None:
            result["profile_cleanup_warning"] = f"AppContainer profile cleanup returned 0x{hr & 0xffffffff:08x}"

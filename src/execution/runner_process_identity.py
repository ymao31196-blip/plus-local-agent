"""Windows process identity helpers for the PLA Execution Runner.

PID alone is not a durable identity because Windows may reuse it.  The runner
records its creation timestamp and image path; the Control Plane re-queries the
OS before treating a durable state record as ownership evidence.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any


def current_process_identity() -> dict[str, Any]:
    identity = query_process_identity(os.getpid())
    if identity is None:
        raise RuntimeError("could not query current process identity")
    return identity


def query_process_identity(pid: int) -> dict[str, Any] | None:
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return None
    if os.name != "nt":
        return {"process_id": pid, "creation_time_100ns": None, "image_path": None}

    import ctypes
    from ctypes import wintypes

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        exit_code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            return None
        if exit_code.value != STILL_ACTIVE:
            return None

        creation = wintypes.FILETIME()
        exit_time = wintypes.FILETIME()
        kernel = wintypes.FILETIME()
        user = wintypes.FILETIME()
        if not kernel32.GetProcessTimes(
            handle,
            ctypes.byref(creation),
            ctypes.byref(exit_time),
            ctypes.byref(kernel),
            ctypes.byref(user),
        ):
            return None
        creation_value = (creation.dwHighDateTime << 32) | creation.dwLowDateTime

        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        image_path = None
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            image_path = str(Path(buffer.value).resolve())

        return {
            "process_id": pid,
            "creation_time_100ns": int(creation_value),
            "image_path": image_path,
        }
    finally:
        kernel32.CloseHandle(handle)


def identity_matches(recorded: dict[str, Any], actual: dict[str, Any] | None) -> bool:
    if actual is None:
        return False
    if recorded.get("process_id") != actual.get("process_id"):
        return False
    expected_creation = recorded.get("process_creation_time_100ns")
    if expected_creation is not None and expected_creation != actual.get("creation_time_100ns"):
        return False
    expected_image = recorded.get("process_image_path")
    actual_image = actual.get("image_path")
    if expected_image and actual_image:
        if os.path.normcase(str(expected_image)) != os.path.normcase(str(actual_image)):
            return False
    return True


def _windows_parent_pid(pid: int) -> int | None:
    """Read the immediate parent from a Windows process snapshot."""
    import ctypes
    from ctypes import wintypes

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    if not snapshot or snapshot == ctypes.c_void_p(-1).value:
        return None
    try:
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        found = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            if entry.th32ProcessID == pid:
                return int(entry.th32ParentProcessID)
            found = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        return None
    finally:
        kernel32.CloseHandle(snapshot)


def matches_spawned_runner(process, state: dict[str, Any]) -> bool:
    """Match the owned process, including Windows source-mode venv redirectors.

    The packaged executable remains a direct PID match. A venv redirector
    may spawn the base Python as its immediate child: accept that child only
    with live launcher ancestry and matching OS identity and image paths.
    The caller additionally authenticates and validates the Runner ping.
    """
    pid = state.get("process_id")
    if type(pid) is not int or pid <= 0 or process.poll() is not None:
        return False
    if pid == process.pid:
        return True
    if os.name != "nt" or getattr(sys, "frozen", False) or sys.prefix == sys.base_prefix:
        return False

    def same_image(first, second):
        return bool(first and second and os.path.normcase(str(Path(first).resolve())) ==
                    os.path.normcase(str(Path(second).resolve())))

    base = getattr(sys, "_base_executable", None)
    args = process.args
    if not isinstance(args, (list, tuple)) or not args or not same_image(args[0], sys.executable):
        return False
    launcher = query_process_identity(process.pid)
    child = query_process_identity(pid)
    if not launcher or not child or not same_image(launcher.get("image_path"), sys.executable):
        return False
    if not same_image(child.get("image_path"), base):
        return False
    creation = child.get("creation_time_100ns")
    launcher_creation = launcher.get("creation_time_100ns")
    if (not creation or not launcher_creation or creation < launcher_creation or
            state.get("process_creation_time_100ns") != creation or
            not same_image(state.get("process_image_path"), child.get("image_path"))):
        return False
    return (_windows_parent_pid(pid) == process.pid and process.poll() is None and
            query_process_identity(pid) == child and query_process_identity(process.pid) == launcher)

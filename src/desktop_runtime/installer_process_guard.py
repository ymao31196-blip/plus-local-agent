"""Windows installer process-tree ownership and mutation boundary.

This module is armed ONLY by dedicated installer/repository CLI processes.
The worker joins its own named, non-inheritable kill-on-close job before any
dependency execution. Descendants inherit membership; the worker owns the sole
long-lived handle until process exit (closing it would also kill the worker).
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import os
from pathlib import Path
import subprocess
import time

_KILL_ON_CLOSE = 0x2000
_EXTENDED_LIMIT_INFORMATION = 9
_BASIC_ACCOUNTING_INFORMATION = 1
_JOB_OBJECT_QUERY = 0x0004
_ERROR_FILE_NOT_FOUND = 2
_ERROR_ALREADY_EXISTS = 183
_ABORT_CODE = 74
_job = None


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits), ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _Accounting(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_longlong), ("TotalKernelTime", ctypes.c_longlong),
        ("ThisPeriodTotalUserTime", ctypes.c_longlong), ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
        ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    declarations = {
        "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
        "OpenJobObjectW": ([wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR], wintypes.HANDLE),
        "SetInformationJobObject": ([wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD], wintypes.BOOL),
        "QueryInformationJobObject": ([wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                      ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
        "AssignProcessToJobObject": ([wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
        "GetCurrentProcess": ([], wintypes.HANDLE),
        "TerminateJobObject": ([wintypes.HANDLE, wintypes.UINT], wintypes.BOOL),
        "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
    }
    for name, (args, result) in declarations.items():
        function = getattr(k, name)
        function.argtypes = args
        function.restype = result
    return k


def job_name(private_data: Path) -> str:
    identity = os.path.normcase(str(private_data.resolve()))
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return "Local\\PLA.ComponentInstall." + digest


def require_previous_job_gone(private_data: Path) -> None:
    """Call under both installer locks, before allowing new lifecycle mutation."""
    if os.name != "nt":
        return
    k = _kernel32()
    handle = k.OpenJobObjectW(_JOB_OBJECT_QUERY, False, job_name(private_data))
    if handle:
        k.CloseHandle(handle)
        raise ValueError("Previous Desktop installer process tree is still exiting; retry shortly")
    error = ctypes.get_last_error()
    if error != _ERROR_FILE_NOT_FOUND:
        raise OSError(error, "Could not verify previous Desktop installer process ownership")


def arm_installer_process_guard(private_data: Path) -> None:
    """Assign the exclusive installer worker itself before launching children."""
    global _job
    if os.name != "nt":
        return  # Source-mode non-Windows callers retain existing lock semantics.
    if _job is not None:
        raise RuntimeError("Installer process guard already armed")
    k = _kernel32()
    ctypes.set_last_error(0)
    handle = k.CreateJobObjectW(None, job_name(private_data))
    error = ctypes.get_last_error()
    if not handle:
        raise OSError(error, "Cannot create installer process containment")
    try:
        if error == _ERROR_ALREADY_EXISTS:
            raise ValueError("Previous Desktop installer process tree is still exiting; retry shortly")
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _KILL_ON_CLOSE
        if not k.SetInformationJobObject(handle, _EXTENDED_LIMIT_INFORMATION,
                                        ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not k.AssignProcessToJobObject(handle, k.GetCurrentProcess()):
            raise ctypes.WinError(ctypes.get_last_error())
    except BaseException:
        k.CloseHandle(handle)
        raise
    # No destructor or atexit close: closing the final handle kills the
    # worker too. Windows closes it when the dedicated CLI process exits.
    _job = (k, handle)


def _abort_worker(message: str) -> None:
    # Do not run recovery/rollback while a descendant might still write to
    # an install tree. Hard exit leaves the durable journal for the next job.
    try:
        print("INSTALLER CONTAINMENT: " + message, flush=True)
    finally:
        k, handle = _job
        try:
            k.TerminateJobObject(handle, _ABORT_CODE)
        finally:
            os._exit(_ABORT_CODE)


def require_quiescent(grace_seconds: float = 2.0) -> None:
    """At a dependency command boundary, never proceed with live descendants."""
    if _job is None:
        return
    k, handle = _job
    deadline = time.monotonic() + grace_seconds
    while True:
        info = _Accounting()
        if not k.QueryInformationJobObject(handle, _BASIC_ACCOUNTING_INFORMATION,
                                          ctypes.byref(info), ctypes.sizeof(info), None):
            _abort_worker("cannot verify descendant exit; recovery required")
        if info.ActiveProcesses == 1:
            return
        if time.monotonic() >= deadline:
            _abort_worker("dependency descendants remain after command; recovery required")
        time.sleep(0.025)


@contextmanager
def installer_command_boundary():
    try:
        yield
    finally:
        require_quiescent()


@contextmanager
def installer_process_lifetime(private_data: Path):
    arm_installer_process_guard(private_data)
    with installer_command_boundary():
        yield


def run_install_command(argv, *, timeout=None, check=False, capture_output=False, **kwargs):
    """Run a fixed installer command, with a bounded pipe timeout in armed workers.

    subprocess.run may wait again on inherited pipe handles after killing only
    the direct child on Windows. On timeout the armed worker instead aborts
    its whole job before any rollback can race an unfinished dependency.
    """
    if _job is None:
        return subprocess.run(argv, timeout=timeout, check=check,
                              capture_output=capture_output, **kwargs)
    if capture_output:
        if "stdout" in kwargs or "stderr" in kwargs:
            raise ValueError("capture_output conflicts with explicit streams")
        kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with installer_command_boundary():
        child = subprocess.Popen(argv, **kwargs)
        try:
            stdout, stderr = child.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _abort_worker("dependency command timed out; recovery required")
        result = subprocess.CompletedProcess(argv, child.returncode, stdout, stderr)
        if check:
            result.check_returncode()
        return result

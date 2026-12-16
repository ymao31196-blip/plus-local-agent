"""Read an actual Windows file handle's NTFS metadata change time.

Private R5 overlay input; copied into the V4 private source snapshot only.
CPython 3.11 Windows st_ctime_ns is creation time, not metadata change time.
No pathname reopen, privilege change, write operation, or error fallback.
"""
from __future__ import annotations

import os


class _HandleStat:
    __slots__ = ("_stat", "st_ctime_ns")

    def __init__(self, observed, changed_ns):
        self._stat = observed
        self.st_ctime_ns = changed_ns

    def __getattr__(self, name):
        return getattr(self._stat, name)


if os.name == "nt":
    import ctypes
    from ctypes import wintypes
    import msvcrt

    class _FileBasicInfo(ctypes.Structure):
        _fields_ = [
            ("CreationTime", ctypes.c_longlong),
            ("LastAccessTime", ctypes.c_longlong),
            ("LastWriteTime", ctypes.c_longlong),
            ("ChangeTime", ctypes.c_longlong),
            ("FileAttributes", wintypes.DWORD),
        ]

    _get_basic = ctypes.WinDLL("kernel32", use_last_error=True).GetFileInformationByHandleEx
    _get_basic.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    _get_basic.restype = wintypes.BOOL


def handle_stat(file):
    """Preserve fstat identity/mode/size and compare real handle ChangeTime."""
    observed = os.fstat(file.fileno())
    if os.name != "nt":
        return observed
    basic = _FileBasicInfo()
    handle = msvcrt.get_osfhandle(file.fileno())
    if not _get_basic(handle, 0, ctypes.byref(basic), ctypes.sizeof(basic)):
        raise ctypes.WinError(ctypes.get_last_error())
    # FILETIME is in 100 ns ticks since 1601; match Python's Unix ns units.
    if basic.ChangeTime <= 0:
        raise RuntimeError("Windows handle change time is unavailable")
    return _HandleStat(observed, (basic.ChangeTime - 116444736000000000) * 100)

"""Windows single-instance named mutex (64-bit HANDLE safe) and taskbar AppUserModelID setup."""

from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes

SINGLE_INSTANCE_MUTEX = "Local\\QuickShortcut_SingleInstance_Mutex"
APP_USER_MODEL_ID = "QuickShortcut.Desktop.1"
ERROR_ALREADY_EXISTS = 183


def _bind_kernel32_mutex() -> ctypes.WinDLL | None:
    if os.name != "nt":
        return None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    return k32


_KERNEL32 = _bind_kernel32_mutex()


def configure_windows_shell() -> None:
    """Assign a Windows AppUserModelID for proper taskbar grouping and notifications."""
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [wintypes.LPCWSTR]
        shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.HRESULT
        shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass


def acquire_single_instance_mutex(
    *,
    retries: int = 1,
    delay_sec: float = 0.0,
) -> int | None:
    """Acquire a named Windows mutex to prevent duplicate app instances."""
    if _KERNEL32 is None:
        return 1

    attempts = max(1, int(retries))
    for attempt in range(attempts):
        ctypes.set_last_error(0)
        handle = _KERNEL32.CreateMutexW(None, False, SINGLE_INSTANCE_MUTEX)
        if not handle:
            return None
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            _KERNEL32.CloseHandle(handle)
            if attempt + 1 < attempts and delay_sec > 0.0:
                time.sleep(delay_sec)
                continue
            return None
        return int(handle)
    return None


def release_mutex(handle: int | None) -> None:
    """Release the single-instance Windows mutex on exit."""
    if handle is None or _KERNEL32 is None:
        return
    try:
        _KERNEL32.CloseHandle(wintypes.HANDLE(handle))
    except (AttributeError, OSError, ValueError):
        pass

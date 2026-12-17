"""Windows single-instance named mutex and taskbar AppUserModelID setup."""

from __future__ import annotations

import ctypes

SINGLE_INSTANCE_MUTEX = "Local\\QuickShortcut_SingleInstance_Mutex"
APP_USER_MODEL_ID = "QuickShortcut.Desktop.1"
ERROR_ALREADY_EXISTS = 183


def configure_windows_shell() -> None:
    """Assign a Windows AppUserModelID for proper taskbar grouping and notifications."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass


def acquire_single_instance_mutex() -> int | None:
    """Acquire a named Windows mutex to prevent duplicate app instances."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, SINGLE_INSTANCE_MUTEX)
    if not handle:
        return None
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return int(handle)


def release_mutex(handle: int | None) -> None:
    """Release the single-instance Windows mutex on exit."""
    if handle is None:
        return
    try:
        ctypes.windll.kernel32.CloseHandle(handle)
    except (AttributeError, OSError):
        pass

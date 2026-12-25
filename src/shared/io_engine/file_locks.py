"""Win32 file-in-use detection and Restart Manager locking-process lookup.

Pure infrastructure module (zero UI imports) providing:
- ``FileInUseError`` (subclass of ``PermissionError`` preserving ``winerror``).
- ``find_locking_processes(path)`` via ``rstrtmgr.dll`` (Windows Restart Manager API).
- ``probe_path_in_use(path)`` to detect locked files (including inside a directory tree).
- ``is_file_in_use_error(exc, path)`` for reliable lock classification across Win32 & Python I/O.
"""

from __future__ import annotations

import ctypes
import errno
import os
import threading
from ctypes import wintypes
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, TypeVar

from src.shared.io_engine.formatting import to_long_path
from src.shared.io_engine.win32_api import (
    ERROR_LOCK_VIOLATION,
    ERROR_SHARING_VIOLATION,
    FILE_ATTRIBUTE_NORMAL,
    FILETIME,
    GENERIC_READ,
    GENERIC_WRITE,
    INVALID_HANDLE_VALUE,
    KERNEL32,
    OPEN_EXISTING,
    IOTransferCancelledError,
)
from src.utils.logger import get_logger

T = TypeVar("T")

logger = get_logger("shared.io_engine.file_locks")

ERROR_MORE_DATA = 234
CCH_RM_SESSION_KEY = 32
RM_MAX_APP_NAME = 255
RM_MAX_SVC_NAME = 63

_LOCK_WINERRORS = frozenset({ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION})


class FileInUseError(PermissionError):
    """Raised when a file or directory is locked/open in another process."""

    def __init__(
        self,
        path: str | Path,
        *,
        winerror: int = ERROR_SHARING_VIOLATION,
        message: str | None = None,
        locking_processes: tuple[str, ...] = (),
    ) -> None:
        path_str = str(path)
        detail = message or f"El archivo está en uso por otro programa (Win32 {winerror})"
        super().__init__(errno.EACCES, detail, path_str)
        self.winerror = winerror
        self.locking_processes = tuple(locking_processes)


class _RM_UNIQUE_PROCESS(ctypes.Structure):
    _fields_ = [
        ("dwProcessId", wintypes.DWORD),
        ("ProcessStartTime", FILETIME),
    ]


class _RM_PROCESS_INFO(ctypes.Structure):
    _fields_ = [
        ("Process", _RM_UNIQUE_PROCESS),
        ("strAppName", ctypes.c_wchar * (RM_MAX_APP_NAME + 1)),
        ("strServiceShortName", ctypes.c_wchar * (RM_MAX_SVC_NAME + 1)),
        ("ApplicationType", wintypes.DWORD),
        ("AppStatus", wintypes.ULONG),
        ("TSSessionId", wintypes.DWORD),
        ("bRestartable", wintypes.BOOL),
    ]


def _init_rstrtmgr() -> ctypes.WinDLL | None:
    """Bind Windows Restart Manager API (``rstrtmgr.dll``) once for process lock lookup."""
    if os.name != "nt":
        return None
    try:
        rm = ctypes.WinDLL("rstrtmgr", use_last_error=True)
    except OSError:
        return None

    rm.RmStartSession.argtypes = [
        ctypes.POINTER(wintypes.DWORD),
        wintypes.DWORD,
        wintypes.LPWSTR,
    ]
    rm.RmStartSession.restype = wintypes.DWORD

    rm.RmRegisterResources.argtypes = [
        wintypes.DWORD,
        wintypes.UINT,
        ctypes.POINTER(wintypes.LPCWSTR),
        wintypes.UINT,
        ctypes.c_void_p,
        wintypes.UINT,
        ctypes.c_void_p,
    ]
    rm.RmRegisterResources.restype = wintypes.DWORD

    rm.RmGetList.argtypes = [
        wintypes.DWORD,
        ctypes.POINTER(wintypes.UINT),
        ctypes.POINTER(wintypes.UINT),
        ctypes.POINTER(_RM_PROCESS_INFO),
        ctypes.POINTER(wintypes.DWORD),
    ]
    rm.RmGetList.restype = wintypes.DWORD

    rm.RmEndSession.argtypes = [wintypes.DWORD]
    rm.RmEndSession.restype = wintypes.DWORD
    return rm


RSTRTMGR: ctypes.WinDLL | None = _init_rstrtmgr()


def find_locking_processes(path: str | Path) -> list[str]:
    """Return human-readable names of Windows processes currently locking ``path``.

    Uses the native Windows Restart Manager API (``rstrtmgr.dll``) locally without
    elevated privileges. Returns an empty list on non-Windows or if no lock is found.
    """
    if RSTRTMGR is None:
        return []

    target = Path(path)
    if not target.exists() or target.is_dir():
        return []

    session_handle = wintypes.DWORD(0)
    session_key = ctypes.create_unicode_buffer(CCH_RM_SESSION_KEY + 1)
    if RSTRTMGR.RmStartSession(ctypes.byref(session_handle), 0, session_key) != 0:
        return []

    try:
        file_array = (wintypes.LPCWSTR * 1)(str(target))
        if (
            RSTRTMGR.RmRegisterResources(
                session_handle,
                1,
                file_array,
                0,
                None,
                0,
                None,
            )
            != 0
        ):
            return []

        needed = wintypes.UINT(0)
        count = wintypes.UINT(0)
        reboot_reasons = wintypes.DWORD(0)
        res = RSTRTMGR.RmGetList(
            session_handle,
            ctypes.byref(needed),
            ctypes.byref(count),
            None,
            ctypes.byref(reboot_reasons),
        )
        if res != ERROR_MORE_DATA or needed.value == 0:
            return []

        buf_len = int(needed.value)
        info_array = (_RM_PROCESS_INFO * buf_len)()
        count = wintypes.UINT(buf_len)
        res = RSTRTMGR.RmGetList(
            session_handle,
            ctypes.byref(needed),
            ctypes.byref(count),
            info_array,
            ctypes.byref(reboot_reasons),
        )
        if res != 0:
            return []

        seen: set[str] = set()
        results: list[str] = []
        current_pid = os.getpid()
        for idx in range(int(count.value)):
            entry = info_array[idx]
            pid = int(entry.Process.dwProcessId)
            if pid == current_pid:
                continue
            app_name = str(entry.strAppName).strip()
            svc_name = str(entry.strServiceShortName).strip()
            label = app_name or svc_name or f"Proceso (PID {pid})"
            if label not in seen:
                seen.add(label)
                results.append(label)
        return results
    except Exception as exc:  # noqa: BLE001
        logger.debug("Restart Manager lookup failed for %s: %s", target, exc)
        return []
    finally:
        try:
            RSTRTMGR.RmEndSession(session_handle)
        except Exception:  # noqa: BLE001
            pass


def _is_single_file_locked(path: Path) -> bool:
    """Quickly test whether another process holds an open handle blocking exclusive access."""
    if KERNEL32 is None or not path.exists() or path.is_dir():
        return False
    lp = to_long_path(str(path))
    ctypes.set_last_error(0)
    handle = KERNEL32.CreateFileW(
        lp,
        GENERIC_READ | GENERIC_WRITE,
        0,  # Exclusive access check: fails with ERROR_SHARING_VIOLATION if open elsewhere
        None,
        OPEN_EXISTING,
        FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if handle and handle != INVALID_HANDLE_VALUE:
        KERNEL32.CloseHandle(handle)
        return False
    win_err = ctypes.get_last_error()
    return win_err in _LOCK_WINERRORS


def probe_path_in_use(
    path: str | Path,
    *,
    max_dir_scan: int = 256,
) -> tuple[Path, list[str]] | None:
    """Inspect ``path`` (file or directory) and return ``(locked_path, processes)`` if in use."""
    target = Path(path)
    if not target.exists():
        return None

    if target.is_file():
        procs = find_locking_processes(target)
        if procs or _is_single_file_locked(target):
            return target, procs
        return None

    if target.is_dir():
        scanned = 0
        for root_str, _dirs, files in os.walk(str(target)):
            for fname in files:
                scanned += 1
                candidate = Path(root_str) / fname
                if _is_single_file_locked(candidate):
                    return candidate, find_locking_processes(candidate)
                if scanned >= max_dir_scan:
                    return None
    return None


def is_file_in_use_error(
    exc: BaseException,
    path: str | Path | None = None,
) -> bool:
    """Return True if ``exc`` represents a file/folder currently in use or locked by another app."""
    if isinstance(exc, FileInUseError):
        return True

    winerr = getattr(exc, "winerror", None)
    if isinstance(winerr, int) and winerr in _LOCK_WINERRORS:
        return True

    if isinstance(exc, PermissionError):
        msg = str(exc)
        if "Win32 32" in msg or "Win32 33" in msg:
            return True
        if path is not None and probe_path_in_use(path) is not None:
            return True

    return False


class FileLockAction(str, Enum):
    """User action chosen when a file or folder is locked/open in another program."""

    RETRY = "retry"
    CANCEL = "cancel"


@dataclass(slots=True)
class FileLockInfo:
    """Context describing a file-in-use conflict for interactive Retry / Cancel prompts."""

    path: Path
    operation: str
    detail: str
    is_dir: bool = False
    locking_processes: tuple[str, ...] = ()
    attempt: int = 1


FileLockResolver = Callable[[FileLockInfo], FileLockAction]


def run_with_lock_retry(
    operation_fn: Callable[[], T],
    *,
    target_path: Path | str,
    operation_label: str,
    lock_resolver: FileLockResolver | None,
    cancel_event: threading.Event | None = None,
    secondary_path: Path | str | None = None,
) -> T:
    """Execute ``operation_fn`` and prompt via ``lock_resolver`` when a file is in use.

    When ``lock_resolver`` is ``None`` (headless/API calls), any lock error is raised
    immediately without blocking. When provided, loops while the user chooses
    ``FileLockAction.RETRY`` and raises ``IOTransferCancelledError`` on ``CANCEL``.
    """
    primary = Path(target_path)
    secondary = Path(secondary_path) if secondary_path is not None else None
    attempt = 1

    while True:
        if cancel_event is not None and cancel_event.is_set():
            raise IOTransferCancelledError("Transferencia cancelada por el usuario.")
        try:
            return operation_fn()
        except OSError as exc:
            if lock_resolver is None:
                raise
            if not (
                is_file_in_use_error(exc, primary)
                or (secondary is not None and is_file_in_use_error(exc, secondary))
            ):
                raise

            # Identify exact locked path (e.g. a file inside a folder) and locking process names
            locked_path = primary
            procs: list[str] = []
            if isinstance(exc, FileInUseError) and exc.filename:
                locked_path = Path(exc.filename)
                procs = list(exc.locking_processes)

            if not procs:
                probe = probe_path_in_use(locked_path)
                if probe is None and secondary is not None:
                    probe = probe_path_in_use(secondary)
                if probe is not None:
                    locked_path, procs = probe
                else:
                    procs = find_locking_processes(locked_path)

            info = FileLockInfo(
                path=locked_path,
                operation=operation_label,
                detail=str(exc.strerror or exc),
                is_dir=locked_path.is_dir(),
                locking_processes=tuple(procs),
                attempt=attempt,
            )
            logger.warning(
                "File in use during %s on '%s' (attempt %d, processes=%s).",
                operation_label,
                locked_path,
                attempt,
                procs,
            )
            decision = lock_resolver(info)
            if decision is FileLockAction.RETRY:
                attempt += 1
                continue
            if cancel_event is not None:
                cancel_event.set()
            raise IOTransferCancelledError(
                f"Operación cancelada por el usuario ('{locked_path.name}' está en uso)."
            ) from exc


__all__ = [
    "FileInUseError",
    "FileLockAction",
    "FileLockInfo",
    "FileLockResolver",
    "find_locking_processes",
    "is_file_in_use_error",
    "probe_path_in_use",
    "run_with_lock_retry",
]

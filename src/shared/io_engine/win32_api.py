"""Pre-bound Win32 kernel32 APIs and constants for high-throughput file I/O.

Binding ``ctypes.WinDLL("kernel32", use_last_error=True)`` once at module load
eliminates per-file DLL resolution overhead and ensures Python releases the GIL
around every Win32 I/O syscall for true multi-threaded throughput.
"""

from __future__ import annotations

import ctypes
import errno
import os
from ctypes import wintypes

# --- Access / Share / Disposition flags ---
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000

FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
FILE_SHARE_DELETE = 0x00000004

CREATE_NEW = 1
CREATE_ALWAYS = 2
OPEN_EXISTING = 3

# --- File attribute & I/O caching flags ---
FILE_ATTRIBUTE_READONLY = 0x00000001
FILE_ATTRIBUTE_HIDDEN = 0x00000002
FILE_ATTRIBUTE_SYSTEM = 0x00000004
FILE_ATTRIBUTE_DIRECTORY = 0x00000010
FILE_ATTRIBUTE_ARCHIVE = 0x00000020
FILE_ATTRIBUTE_NORMAL = 0x00000080
FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400

FILE_FLAG_SEQUENTIAL_SCAN = 0x08000000
FILE_FLAG_NO_BUFFERING = 0x20000000
FILE_FLAG_OVERLAPPED = 0x40000000
FILE_FLAG_WRITE_THROUGH = 0x80000000

# --- CopyFile2 / CopyFileExW / MoveFileExW flags ---
COPY_FILE_FAIL_IF_EXISTS = 0x00000001
COPY_FILE_ALLOW_DECRYPTED_DESTINATION = 0x00000008
COPY_FILE_NO_BUFFERING = 0x00001000
COPY_FILE_ENABLE_SPARSE_COPY = 0x20000000
MOVEFILE_REPLACE_EXISTING = 0x00000001
MOVEFILE_COPY_ALLOWED = 0x00000002

# --- Progress routine return codes ---
PROGRESS_CONTINUE = 0
PROGRESS_CANCEL = 1
PROGRESS_STOP = 2
PROGRESS_QUIET = 3

# --- SetFileInformationByHandle classes ---
FILE_ALLOCATION_INFO_CLASS = 5
FILE_END_OF_FILE_INFO_CLASS = 6

# --- VirtualAlloc / VirtualFree flags (guarantees 4 KB page alignment) ---
MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
MEM_RELEASE = 0x8000
PAGE_READWRITE = 0x04

# --- Win32 error codes ---
ERROR_FILE_NOT_FOUND = 2
ERROR_PATH_NOT_FOUND = 3
ERROR_ACCESS_DENIED = 5
ERROR_SHARING_VIOLATION = 32
ERROR_LOCK_VIOLATION = 33
ERROR_FILE_EXISTS = 80
ERROR_DISK_FULL = 112
ERROR_ALREADY_EXISTS = 183
ERROR_REQUEST_ABORTED = 1235

INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF

# --- Default physical sector alignment (safe for both 512B and 4KB Advanced Format drives) ---
DEFAULT_SECTOR_ALIGNMENT = 4096


class FILETIME(ctypes.Structure):
    """Win32 ``FILETIME`` 64-bit 100-nanosecond timestamp structure."""

    _fields_ = [
        ("dwLowDateTime", wintypes.DWORD),
        ("dwHighDateTime", wintypes.DWORD),
    ]


class FILE_ALLOCATION_INFO(ctypes.Structure):
    """Win32 ``FILE_ALLOCATION_INFO`` for contiguous cluster pre-allocation."""

    _fields_ = [("AllocationSize", ctypes.c_int64)]


class FILE_END_OF_FILE_INFO(ctypes.Structure):
    """Win32 ``FILE_END_OF_FILE_INFO`` for exact EOF truncation after unbuffered writes."""

    _fields_ = [("EndOfFile", ctypes.c_int64)]


class COPYFILE2_EXTENDED_PARAMETERS(ctypes.Structure):
    """Win32 ``COPYFILE2_EXTENDED_PARAMETERS`` for Windows 10/11 ``CopyFile2``."""

    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("dwCopyFlags", wintypes.DWORD),
        ("pfCancel", ctypes.POINTER(wintypes.BOOL)),
        ("pProgressRoutine", ctypes.c_void_p),
        ("pvCallbackContext", ctypes.c_void_p),
    ]


LPPROGRESS_ROUTINE = ctypes.WINFUNCTYPE(
    wintypes.DWORD,
    ctypes.c_int64,  # TotalFileSize
    ctypes.c_int64,  # TotalBytesTransferred
    ctypes.c_int64,  # StreamSize
    ctypes.c_int64,  # StreamBytesTransferred
    wintypes.DWORD,  # dwStreamNumber
    wintypes.DWORD,  # dwCallbackReason
    wintypes.HANDLE,  # hSourceFile
    wintypes.HANDLE,  # hDestinationFile
    wintypes.LPVOID,  # lpData
)


class IOTransferCancelledError(RuntimeError):
    """Raised when an active native file transfer is cancelled via ``cancel_event``."""


def _init_kernel32() -> ctypes.WinDLL | None:
    """Bind Win32 kernel32 file I/O functions once with strict ctypes signatures."""
    if os.name != "nt":
        return None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    k32.CreateFileW.restype = ctypes.c_void_p

    k32.ReadFile.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    k32.ReadFile.restype = wintypes.BOOL

    k32.WriteFile.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    k32.WriteFile.restype = wintypes.BOOL

    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = wintypes.BOOL

    k32.VirtualAlloc.argtypes = [
        ctypes.c_void_p,
        ctypes.c_size_t,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    k32.VirtualAlloc.restype = ctypes.c_void_p

    k32.VirtualFree.argtypes = [
        ctypes.c_void_p,
        ctypes.c_size_t,
        wintypes.DWORD,
    ]
    k32.VirtualFree.restype = wintypes.BOOL

    k32.SetFileInformationByHandle.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    k32.SetFileInformationByHandle.restype = wintypes.BOOL

    k32.GetFileTime.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(FILETIME),
        ctypes.POINTER(FILETIME),
        ctypes.POINTER(FILETIME),
    ]
    k32.GetFileTime.restype = wintypes.BOOL

    k32.SetFileTime.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(FILETIME),
        ctypes.POINTER(FILETIME),
        ctypes.POINTER(FILETIME),
    ]
    k32.SetFileTime.restype = wintypes.BOOL

    k32.GetFileSizeEx.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int64)]
    k32.GetFileSizeEx.restype = wintypes.BOOL

    k32.SetFilePointerEx.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int64,
        ctypes.POINTER(ctypes.c_int64),
        wintypes.DWORD,
    ]
    k32.SetFilePointerEx.restype = wintypes.BOOL

    k32.SetEndOfFile.argtypes = [ctypes.c_void_p]
    k32.SetEndOfFile.restype = wintypes.BOOL

    k32.CopyFileW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.BOOL]
    k32.CopyFileW.restype = wintypes.BOOL

    if hasattr(k32, "CopyFile2"):
        k32.CopyFile2.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            ctypes.POINTER(COPYFILE2_EXTENDED_PARAMETERS),
        ]
        k32.CopyFile2.restype = ctypes.c_long

    k32.CopyFileExW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        LPPROGRESS_ROUTINE,
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.BOOL),
        wintypes.DWORD,
    ]
    k32.CopyFileExW.restype = wintypes.BOOL

    k32.MoveFileExW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    k32.MoveFileExW.restype = wintypes.BOOL

    k32.DeleteFileW.argtypes = [wintypes.LPCWSTR]
    k32.DeleteFileW.restype = wintypes.BOOL

    k32.GetFileAttributesW.argtypes = [wintypes.LPCWSTR]
    k32.GetFileAttributesW.restype = wintypes.DWORD

    k32.SetFileAttributesW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
    k32.SetFileAttributesW.restype = wintypes.BOOL

    k32.GetDiskFreeSpaceW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    k32.GetDiskFreeSpaceW.restype = wintypes.BOOL

    return k32


KERNEL32: ctypes.WinDLL | None = _init_kernel32()
_SECTOR_ALIGN_CACHE: dict[str, int] = {}


def get_sector_alignment(path_str: str) -> int:
    """Return cached safe sector alignment (>= 4096 B) for ``FILE_FLAG_NO_BUFFERING``."""
    if KERNEL32 is None:
        return DEFAULT_SECTOR_ALIGNMENT
    drive, _ = os.path.splitdrive(os.path.abspath(path_str))
    root = f"{drive}\\" if drive else None
    if not root:
        return DEFAULT_SECTOR_ALIGNMENT
    cache_key = root.lower()
    cached = _SECTOR_ALIGN_CACHE.get(cache_key)
    if cached is not None:
        return cached

    spc = wintypes.DWORD(0)
    bps = wintypes.DWORD(0)
    free_c = wintypes.DWORD(0)
    total_c = wintypes.DWORD(0)
    alignment = DEFAULT_SECTOR_ALIGNMENT
    if KERNEL32.GetDiskFreeSpaceW(
        root,
        ctypes.byref(spc),
        ctypes.byref(bps),
        ctypes.byref(free_c),
        ctypes.byref(total_c),
    ):
        logical = int(bps.value)
        if logical >= DEFAULT_SECTOR_ALIGNMENT and (logical & (logical - 1)) == 0:
            alignment = logical
    _SECTOR_ALIGN_CACHE[cache_key] = alignment
    return alignment


def clear_readonly_attribute(path_lp: str) -> None:
    """Clear blocking ``READONLY|HIDDEN|SYSTEM`` attributes via Win32 ``SetFileAttributesW``.

    Only invoked on ``ERROR_ACCESS_DENIED`` fallback paths (zero hot-path overhead)
    so overwriting or deleting read-only, hidden, or system files matches Windows Explorer.
    """
    if KERNEL32 is None:
        return
    blocking_mask = FILE_ATTRIBUTE_READONLY | FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM
    attrs = int(KERNEL32.GetFileAttributesW(path_lp))
    if attrs != INVALID_FILE_ATTRIBUTES and (attrs & blocking_mask):
        cleaned = attrs & ~blocking_mask
        KERNEL32.SetFileAttributesW(path_lp, cleaned or FILE_ATTRIBUTE_NORMAL)


def map_win32_error(win_err: int, path_str: str) -> Exception:
    """Map a Win32 error code into a standard Python exception with Spanish details."""
    if win_err == ERROR_REQUEST_ABORTED:
        return IOTransferCancelledError("Transferencia cancelada por el usuario.")
    if win_err in (ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION):
        from src.shared.io_engine.file_locks import FileInUseError

        return FileInUseError(path_str, winerror=win_err)
    if win_err == ERROR_ACCESS_DENIED:
        err = PermissionError(
            errno.EACCES,
            f"Archivo bloqueado o sin permisos (Win32 {win_err})",
            path_str,
        )
        err.winerror = win_err
        return err
    if win_err == ERROR_DISK_FULL:
        return OSError(errno.ENOSPC, "Espacio insuficiente en el disco destino.", path_str)
    if win_err in (ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND):
        return FileNotFoundError(
            errno.ENOENT,
            f"Ruta no encontrada (Win32 {win_err})",
            path_str,
        )
    if win_err in (ERROR_FILE_EXISTS, ERROR_ALREADY_EXISTS):
        return FileExistsError(errno.EEXIST, f"El archivo ya existe (Win32 {win_err})", path_str)
    return OSError(win_err, f"Error de transferencia Win32 ({win_err})", path_str)

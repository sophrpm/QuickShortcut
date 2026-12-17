"""Ultra-fast native Win32 filesystem scanner and path/macro resolver.

Uses ``kernel32.FindFirstFileExW`` with ``FindExInfoBasic`` (skips 8.3 short names)
and ``FIND_FIRST_EX_LARGE_FETCH`` (larger kernel directory read buffers), yielding
lightweight ``FastFileEntry`` tuples without extra ``stat()`` syscalls.
"""

from __future__ import annotations

import ctypes
import os
import re
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from typing import Iterator, NamedTuple

from src.shared.io_engine.formatting import to_long_path as _to_long_path

# Win32 FindFirstFileExW constants
_FIND_EX_INFO_BASIC = 1
_FIND_EX_SEARCH_NAME_MATCH = 0
_FIND_FIRST_EX_LARGE_FETCH = 0x00000002
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

# Win32 file attribute flags
FILE_ATTRIBUTE_DIRECTORY = 0x00000010
FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400

# Windows FILETIME epoch (1601-01-01) -> Unix epoch (1970-01-01) offset in 100ns ticks
_FILETIME_EPOCH_DIFF = 11644473600
_HUNDRED_NS_PER_SEC = 10_000_000.0

_VOLUME_LABEL_RE = re.compile(r"^\[([^\[\]\\/:*?\"<>|]+)\](.*)$")


class _FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", wintypes.DWORD),
        ("dwHighDateTime", wintypes.DWORD),
    ]


class _WIN32_FIND_DATAW(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", wintypes.DWORD),
        ("ftCreationTime", _FILETIME),
        ("ftLastAccessTime", _FILETIME),
        ("ftLastWriteTime", _FILETIME),
        ("nFileSizeHigh", wintypes.DWORD),
        ("nFileSizeLow", wintypes.DWORD),
        ("dwReserved0", wintypes.DWORD),
        ("dwReserved1", wintypes.DWORD),
        ("cFileName", wintypes.WCHAR * 260),
        ("cAlternateFileName", wintypes.WCHAR * 14),
    ]


class FastFileEntry(NamedTuple):
    """Compact tuple yielded by ``iter_dir_fast`` (minimal memory footprint)."""

    name: str
    full_path: str
    is_dir: bool
    is_symlink: bool
    size: int
    mtime: float


def _init_kernel32() -> ctypes.WinDLL | None:
    if os.name != "nt":
        return None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.FindFirstFileExW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        ctypes.POINTER(_WIN32_FIND_DATAW),
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    k32.FindFirstFileExW.restype = ctypes.c_void_p

    k32.FindNextFileW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WIN32_FIND_DATAW)]
    k32.FindNextFileW.restype = wintypes.BOOL

    k32.FindClose.argtypes = [ctypes.c_void_p]
    k32.FindClose.restype = wintypes.BOOL

    k32.GetLogicalDriveStringsW.argtypes = [wintypes.DWORD, wintypes.LPWSTR]
    k32.GetLogicalDriveStringsW.restype = wintypes.DWORD

    k32.GetVolumeInformationW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPWSTR,
        wintypes.DWORD,
    ]
    k32.GetVolumeInformationW.restype = wintypes.BOOL
    return k32


_KERNEL32 = _init_kernel32()


def _filetime_to_unix(ft: _FILETIME) -> float:
    ticks = (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)
    if ticks <= 0:
        return 0.0
    return (ticks / _HUNDRED_NS_PER_SEC) - _FILETIME_EPOCH_DIFF


def iter_dir_fast(directory: str) -> Iterator[FastFileEntry]:
    """Stream immediate children of ``directory`` using Win32 ``FindFirstFileExW``.

    Uses ``FindExInfoBasic`` + ``FIND_FIRST_EX_LARGE_FETCH`` on Windows for maximum
    throughput without extra ``stat()`` calls. Falls back to ``os.scandir`` on non-Windows.
    """
    if _KERNEL32 is None:
        with os.scandir(directory) as it:
            for de in it:
                is_link = de.is_symlink()
                is_dir = de.is_dir(follow_symlinks=False)
                st = de.stat(follow_symlinks=False)
                yield FastFileEntry(
                    name=de.name,
                    full_path=de.path,
                    is_dir=is_dir,
                    is_symlink=is_link,
                    size=0 if is_dir else st.st_size,
                    mtime=st.st_mtime,
                )
        return

    base = directory.rstrip("\\/")
    search_pattern = _to_long_path(base + "\\*")
    data = _WIN32_FIND_DATAW()
    handle = _KERNEL32.FindFirstFileExW(
        search_pattern,
        _FIND_EX_INFO_BASIC,
        ctypes.byref(data),
        _FIND_EX_SEARCH_NAME_MATCH,
        None,
        _FIND_FIRST_EX_LARGE_FETCH,
    )
    if not handle or handle == _INVALID_HANDLE_VALUE:
        err = ctypes.get_last_error()
        if err in (2, 18):
            return
        raise OSError(err, f"FindFirstFileExW falló en '{directory}' (Win32 {err})")

    try:
        while True:
            name = data.cFileName
            if name not in (".", ".."):
                attrs = int(data.dwFileAttributes)
                is_dir = bool(attrs & FILE_ATTRIBUTE_DIRECTORY)
                is_link = bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)
                size = 0 if is_dir else ((int(data.nFileSizeHigh) << 32) | int(data.nFileSizeLow))
                mtime = _filetime_to_unix(data.ftLastWriteTime)
                yield FastFileEntry(
                    name=name,
                    full_path=f"{base}\\{name}",
                    is_dir=is_dir,
                    is_symlink=is_link,
                    size=size,
                    mtime=mtime,
                )
            if not _KERNEL32.FindNextFileW(handle, ctypes.byref(data)):
                break
    finally:
        _KERNEL32.FindClose(handle)


def list_volume_labels() -> dict[str, str]:
    """Return mapping of ``lowercase_label -> drive_root`` (e.g. ``'backup' -> 'E:\\'``)."""
    if _KERNEL32 is None:
        return {}
    buf = ctypes.create_unicode_buffer(512)
    length = int(_KERNEL32.GetLogicalDriveStringsW(len(buf), buf))
    if length <= 0:
        return {}
    raw = buf[:length]
    drives = [d for d in raw.split("\x00") if d]
    labels: dict[str, str] = {}
    vol_name = ctypes.create_unicode_buffer(261)
    fs_name = ctypes.create_unicode_buffer(261)
    serial = wintypes.DWORD(0)
    max_comp = wintypes.DWORD(0)
    flags = wintypes.DWORD(0)
    for drive in drives:
        if _KERNEL32.GetVolumeInformationW(
            drive,
            vol_name,
            len(vol_name),
            ctypes.byref(serial),
            ctypes.byref(max_comp),
            ctypes.byref(flags),
            fs_name,
            len(fs_name),
        ):
            lbl = vol_name.value.strip()
            if lbl:
                labels[lbl.lower()] = drive
    return labels


def expand_syncer_macros(raw_path: str, *, now: datetime | None = None) -> str:
    """Expand FreeFileSync-compatible macros, Windows env vars, and ``[VolumeLabel]`` paths."""
    text = raw_path.strip()
    if not text:
        return ""

    dt = now or datetime.now()
    home = Path.home()
    macro_map: dict[str, str] = {
        "date": dt.strftime("%Y-%m-%d"),
        "time": dt.strftime("%H%M%S"),
        "timestamp": dt.strftime("%Y-%m-%d %H%M%S"),
        "year": dt.strftime("%Y"),
        "month": dt.strftime("%m"),
        "monthname": dt.strftime("%b"),
        "day": dt.strftime("%d"),
        "hour": dt.strftime("%H"),
        "min": dt.strftime("%M"),
        "sec": dt.strftime("%S"),
        "weekday": str(dt.isoweekday()),
        "weekdayname": dt.strftime("%a"),
        "week": dt.strftime("%W"),
        "csidl_desktop": str(home / "Desktop"),
        "csidl_documents": str(home / "Documents"),
        "csidl_downloads": str(home / "Downloads"),
        "csidl_pictures": str(home / "Pictures"),
        "csidl_music": str(home / "Music"),
        "csidl_videos": str(home / "Videos"),
    }

    def _replace_macro(match: re.Match[str]) -> str:
        key = match.group(1)
        low = key.lower()
        if low in macro_map:
            return macro_map[low]
        env_val = os.environ.get(key)
        if env_val is not None:
            return env_val
        return match.group(0)

    expanded = re.sub(r"%([^%]+)%", _replace_macro, text)

    vol_match = _VOLUME_LABEL_RE.match(expanded)
    if vol_match:
        label = vol_match.group(1).strip().lower()
        rest = vol_match.group(2).lstrip("\\/")
        labels = list_volume_labels()
        drive_root = labels.get(label)
        if drive_root:
            return str(Path(drive_root) / rest) if rest else drive_root

    return expanded


def get_device_root(path_str: str) -> str:
    """Return normalized drive/UNC root key for per-device parallelism grouping."""
    p = Path(path_str)
    anchor = p.anchor.upper() if p.anchor else ""
    return anchor or str(p.resolve().anchor).upper() or "DEFAULT"

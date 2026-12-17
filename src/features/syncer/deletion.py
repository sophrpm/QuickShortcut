"""Recycle Bin, Versioning archive, and permanent deletion helpers for Syncer."""

from __future__ import annotations

import ctypes
import os
import shutil
import stat
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Sequence

from src.features.syncer.models import (
    DeletionMode,
    SyncAction,
    SyncItem,
    SyncOptions,
    VersioningNaming,
)
from src.shared.io_engine import expand_syncer_macros

_FO_DELETE = 0x0003
_FOF_SILENT = 0x0004
_FOF_NOCONFIRMATION = 0x0010
_FOF_ALLOWUNDO = 0x0040
_FOF_NOERRORUI = 0x0400


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def clear_readonly_if_needed(path: Path) -> None:
    """Clear read-only bit on Windows destination files so atomic replace / delete succeeds."""
    try:
        if path.exists() and not path.is_symlink():
            mode = path.stat().st_mode
            if not (mode & stat.S_IWRITE):
                os.chmod(path, mode | stat.S_IWRITE)
    except OSError:
        pass


def send_to_recycle_bin(path: Path) -> bool:
    """Move ``path`` to the Windows Recycle Bin using ``SHFileOperationW``."""
    if os.name != "nt":
        return False
    op = _SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = _FO_DELETE
    op.pFrom = str(path) + "\0\0"
    op.pTo = None
    op.fFlags = _FOF_ALLOWUNDO | _FOF_NOCONFIRMATION | _FOF_SILENT | _FOF_NOERRORUI
    op.fAnyOperationsAborted = False
    op.hNameMappings = None
    op.lpszProgressTitle = None
    res = int(ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)))
    return res == 0 and not op.fAnyOperationsAborted


def archive_to_versioning(
    target_path: Path,
    rel_path: str,
    versioning_root: Path,
    naming: VersioningNaming,
    stamp: str,
) -> bool:
    """Preserve a file before overwrite/delete into the versioning directory."""
    if not target_path.exists() or target_path.is_dir():
        return False
    rel_p = Path(rel_path)
    if naming is VersioningNaming.REPLACE:
        dest = versioning_root / rel_p
    elif naming is VersioningNaming.TIMESTAMP_FOLDER:
        dest = versioning_root / stamp / rel_p
    else:
        stamped_name = f"{rel_p.stem} {stamp}{rel_p.suffix}"
        dest = versioning_root / rel_p.parent / stamped_name

    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(target_path, dest)
    return True


def delete_path(
    path: Path,
    rel_path: str,
    deletion_mode: DeletionMode,
    versioning_root: Path | None,
    versioning_naming: VersioningNaming,
    stamp: str,
) -> bool:
    """Delete ``path`` honoring Recycle Bin, Permanent, or Versioning. Returns True if versioned."""
    if not path.exists():
        return False
    versioned = False
    if deletion_mode is DeletionMode.VERSIONING and versioning_root is not None:
        versioned = archive_to_versioning(path, rel_path, versioning_root, versioning_naming, stamp)
    if deletion_mode is DeletionMode.RECYCLE_BIN and send_to_recycle_bin(path):
        return False
    clear_readonly_if_needed(path)
    if path.is_dir():

        def _handle_ro(func: Callable[..., Any], p_str: str, _exc: Any) -> None:
            clear_readonly_if_needed(Path(p_str))
            func(p_str)

        shutil.rmtree(path, onexc=_handle_ro)
    else:
        path.unlink()
    return versioned


def delete_sync_items_now(
    items: Sequence[SyncItem],
    side: str,
    options: SyncOptions,
) -> tuple[int, list[str]]:
    """Immediately delete selected items from ``'left'``, ``'right'``, or ``'both'``."""
    deleted = 0
    errors: list[str] = []
    stamp = datetime.now().strftime("%Y-%m-%d %H%M%S")
    versioning_root: Path | None = None
    if options.deletion_mode is DeletionMode.VERSIONING and options.versioning_folder.strip():
        versioning_root = Path(expand_syncer_macros(options.versioning_folder))

    ordered = sorted(items, key=lambda it: (1 if it.is_dir else 0, -len(Path(it.rel_path).parts)))
    for it in ordered:
        targets: list[tuple[str, Path]] = []
        if side in ("left", "both") and it.left_exists:
            targets.append(("left", it.left_path))
        if side in ("right", "both") and it.right_exists:
            targets.append(("right", it.right_path))
        for which, path in targets:
            try:
                clear_readonly_if_needed(path)
                delete_path(
                    path,
                    it.rel_path,
                    options.deletion_mode,
                    versioning_root,
                    options.versioning_naming,
                    stamp,
                )
                deleted += 1
                if which == "left":
                    it.left_exists = False
                    it.left_size = 0
                    it.left_mtime = 0.0
                else:
                    it.right_exists = False
                    it.right_size = 0
                    it.right_mtime = 0.0
            except OSError as exc:
                errors.append(f"{it.rel_path} ({which}): {exc.strerror or exc}")

        if not it.left_exists and not it.right_exists:
            it.action = SyncAction.SKIP
            it.diff_reason = "Eliminado"
            it.included = False
    return deleted, errors

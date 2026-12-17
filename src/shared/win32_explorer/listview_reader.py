"""Direct cross-process SysListView32 inspection and path resolution (Everything support)."""

from __future__ import annotations

import ctypes
import os
from typing import Callable

from src.shared.win32_explorer.structs import (
    EVERYTHING_LISTVIEW_CLASSES,
    HDM_GETITEMCOUNT,
    LVIF_TEXT,
    LVM_GETHEADER,
    LVM_GETITEMTEXTW,
    LVM_GETNEXTITEM,
    LVM_GETSELECTEDCOUNT,
    LVNI_SELECTED,
    MEM_COMMIT,
    MEM_RELEASE,
    MEM_RESERVE,
    PAGE_READWRITE,
    PROCESS_QUERY_INFORMATION,
    PROCESS_VM_OPERATION,
    PROCESS_VM_READ,
    PROCESS_VM_WRITE,
    ForegroundWindowContext,
    _LVITEMW_32,
    _LVITEMW_64,
)
from src.shared.win32_explorer.win32_bindings import _KERNEL32, send_message_timeout
from src.shared.win32_explorer.window_classifier import (
    find_child_window_by_classes,
    is_target_process_32bit,
)
from src.utils.logger import get_logger

logger = get_logger("shared.win32_explorer.listview_reader")


def is_absolute_windows_path(raw: str) -> bool:
    """Return True if ``raw`` is an absolute Windows drive or UNC path."""
    cleaned = raw.strip()
    if (
        len(cleaned) >= 3
        and cleaned[0].isalpha()
        and cleaned[1] == ":"
        and cleaned[2] in ("\\", "/")
    ):
        return True
    if cleaned.startswith("\\\\") and len(cleaned) > 4:
        return True
    return False


def normalize_directory_cell(raw: str) -> str | None:
    """Normalize a ListView directory cell (including bare drive roots like ``'C:'``)."""
    cleaned = raw.strip()
    if not cleaned:
        return None
    if len(cleaned) == 2 and cleaned[0].isalpha() and cleaned[1] == ":":
        return f"{cleaned}\\"
    if is_absolute_windows_path(cleaned):
        return cleaned
    return None


def deduplicate_existing_paths(
    paths: list[str],
    exists_fn: Callable[[str], bool] = os.path.exists,
) -> list[str]:
    """Filter to existing absolute paths and deduplicate case-insensitively on Windows."""
    seen: set[str] = set()
    result: list[str] = []
    for raw in paths:
        cleaned = str(raw).strip()
        if not cleaned or not is_absolute_windows_path(cleaned):
            continue
        if not exists_fn(cleaned):
            continue
        key = os.path.normcase(os.path.normpath(cleaned))
        if key not in seen:
            seen.add(key)
            result.append(cleaned)
    return result


def resolve_listview_row_path(
    cells: list[str],
    hint: tuple[int, int | None] | None = None,
    exists_fn: Callable[[str], bool] = os.path.exists,
    isdir_fn: Callable[[str], bool] = os.path.isdir,
) -> tuple[str | None, tuple[int, int | None] | None]:
    """Reconstruct a full existing filesystem path from a ListView row's column values."""
    cleaned_cells = [cell.strip() for cell in cells]

    if hint is not None:
        primary_idx, secondary_idx = hint
        if secondary_idx is None:
            if 0 <= primary_idx < len(cleaned_cells):
                candidate = cleaned_cells[primary_idx]
                if is_absolute_windows_path(candidate) and exists_fn(candidate):
                    return candidate, hint
        else:
            if 0 <= primary_idx < len(cleaned_cells) and 0 <= secondary_idx < len(cleaned_cells):
                dir_part = normalize_directory_cell(cleaned_cells[primary_idx])
                name_part = cleaned_cells[secondary_idx]
                if dir_part and name_part:
                    candidate = os.path.join(dir_part, name_part)
                    if is_absolute_windows_path(candidate) and exists_fn(candidate):
                        return candidate, hint

    for dir_idx, raw_dir in enumerate(cleaned_cells):
        norm_dir = normalize_directory_cell(raw_dir)
        if not norm_dir or not isdir_fn(norm_dir):
            continue
        for name_idx, name_val in enumerate(cleaned_cells):
            if name_idx == dir_idx or not name_val:
                continue
            if is_absolute_windows_path(name_val):
                continue
            candidate = os.path.join(norm_dir, name_val)
            if is_absolute_windows_path(candidate) and exists_fn(candidate):
                return candidate, (dir_idx, name_idx)

    for col_idx, cell in enumerate(cleaned_cells):
        if is_absolute_windows_path(cell) and exists_fn(cell):
            return cell, (col_idx, None)

    return None, hint


def read_remote_listview_cell(
    *,
    h_proc: int,
    lv_hwnd: int,
    lvitem_cls: type[_LVITEMW_64] | type[_LVITEMW_32],
    remote_buf: int,
    remote_text_addr: int,
    max_chars: int,
    item_idx: int,
    subitem_idx: int,
) -> str:
    """Read a single Unicode text cell from a remote ``SysListView32`` control."""
    lvitem = lvitem_cls()
    lvitem.mask = LVIF_TEXT
    lvitem.iItem = item_idx
    lvitem.iSubItem = subitem_idx
    lvitem.pszText = remote_text_addr
    lvitem.cchTextMax = max_chars

    written = ctypes.c_size_t(0)
    if not _KERNEL32.WriteProcessMemory(
        h_proc,
        ctypes.c_void_p(remote_buf),
        ctypes.byref(lvitem),
        ctypes.sizeof(lvitem),
        ctypes.byref(written),
    ):
        return ""

    zero_wchar = ctypes.c_uint16(0)
    _KERNEL32.WriteProcessMemory(
        h_proc,
        ctypes.c_void_p(remote_text_addr),
        ctypes.byref(zero_wchar),
        2,
        ctypes.byref(written),
    )

    ok_msg, raw_chars = send_message_timeout(
        lv_hwnd,
        LVM_GETITEMTEXTW,
        item_idx,
        remote_buf,
    )
    char_count = ctypes.c_int32(raw_chars & 0xFFFFFFFF).value
    if not ok_msg or char_count <= 0:
        return ""

    read_chars = min(char_count + 1, max_chars)
    local_buf = ctypes.create_string_buffer(read_chars * 2)
    bytes_read = ctypes.c_size_t(0)
    if not _KERNEL32.ReadProcessMemory(
        h_proc,
        ctypes.c_void_p(remote_text_addr),
        local_buf,
        read_chars * 2,
        ctypes.byref(bytes_read),
    ):
        return ""

    decoded = local_buf.raw[: bytes_read.value].decode("utf-16-le", errors="ignore")
    return decoded.split("\x00", 1)[0].strip()


def read_everything_listview(
    ctx: ForegroundWindowContext,
    *,
    on_elevation_mismatch: Callable[[ForegroundWindowContext], Exception],
    is_elevated_mismatch_fn: Callable[[int], bool],
) -> list[str] | None:
    """Read selected rows directly from Everything's ``SysListView32`` via Win32 IPC."""
    lv_hwnd = find_child_window_by_classes(ctx.hwnd, EVERYTHING_LISTVIEW_CLASSES)
    if not lv_hwnd:
        return None

    ok_count, raw_selected = send_message_timeout(lv_hwnd, LVM_GETSELECTEDCOUNT, 0, 0)
    if not ok_count:
        return None
    selected_count = ctypes.c_int32(raw_selected & 0xFFFFFFFF).value
    if selected_count <= 0:
        return []

    ok_hdr, header_hwnd = send_message_timeout(lv_hwnd, LVM_GETHEADER, 0, 0)
    col_count = 2
    if ok_hdr and header_hwnd:
        ok_cols, raw_cols = send_message_timeout(header_hwnd, HDM_GETITEMCOUNT, 0, 0)
        signed_cols = ctypes.c_int32(raw_cols & 0xFFFFFFFF).value
        if ok_cols and signed_cols > 0:
            col_count = min(signed_cols, 8)

    access = (
        PROCESS_VM_OPERATION
        | PROCESS_VM_READ
        | PROCESS_VM_WRITE
        | PROCESS_QUERY_INFORMATION
    )
    h_proc = _KERNEL32.OpenProcess(access, False, ctx.pid)
    if not h_proc:
        if is_elevated_mismatch_fn(ctx.pid):
            raise on_elevation_mismatch(ctx)
        logger.debug(
            "OpenProcess failed for Everything pid=%d (err=%d).",
            ctx.pid,
            ctypes.get_last_error(),
        )
        return None

    remote_buf = None
    try:
        is_32bit = is_target_process_32bit(h_proc)
        lvitem_cls = _LVITEMW_32 if is_32bit else _LVITEMW_64
        text_offset = 128
        max_chars = 4096
        total_size = text_offset + (max_chars * 2)

        remote_buf = _KERNEL32.VirtualAllocEx(
            h_proc,
            None,
            total_size,
            MEM_COMMIT | MEM_RESERVE,
            PAGE_READWRITE,
        )
        if not remote_buf:
            return None

        remote_text_addr = int(remote_buf) + text_offset
        paths: list[str] = []
        col_hint: tuple[int, int | None] | None = None
        item_idx = -1

        max_items = min(int(selected_count) + 16, 10_000)
        for _ in range(max_items):
            ok_next, next_idx = send_message_timeout(
                lv_hwnd,
                LVM_GETNEXTITEM,
                ctypes.c_size_t(item_idx).value,
                LVNI_SELECTED,
            )
            if not ok_next:
                break
            signed_idx = ctypes.c_int32(next_idx & 0xFFFFFFFF).value
            if signed_idx < 0 or signed_idx == item_idx:
                break
            item_idx = signed_idx

            row_cells: list[str] = [""] * col_count
            if col_hint is not None:
                cols_to_read = (
                    [col_hint[0]]
                    if col_hint[1] is None
                    else [col_hint[0], col_hint[1]]
                )
            else:
                cols_to_read = list(range(col_count))

            for sub_idx in cols_to_read:
                if 0 <= sub_idx < col_count:
                    row_cells[sub_idx] = read_remote_listview_cell(
                        h_proc=h_proc,
                        lv_hwnd=lv_hwnd,
                        lvitem_cls=lvitem_cls,
                        remote_buf=int(remote_buf),
                        remote_text_addr=remote_text_addr,
                        max_chars=max_chars,
                        item_idx=item_idx,
                        subitem_idx=sub_idx,
                    )

            resolved, col_hint = resolve_listview_row_path(row_cells, hint=col_hint)
            if resolved is None and col_hint is not None:
                for sub_idx in range(col_count):
                    if sub_idx not in cols_to_read:
                        row_cells[sub_idx] = read_remote_listview_cell(
                            h_proc=h_proc,
                            lv_hwnd=lv_hwnd,
                            lvitem_cls=lvitem_cls,
                            remote_buf=int(remote_buf),
                            remote_text_addr=remote_text_addr,
                            max_chars=max_chars,
                            item_idx=item_idx,
                            subitem_idx=sub_idx,
                        )
                resolved, col_hint = resolve_listview_row_path(row_cells, hint=None)

            if resolved is not None:
                paths.append(resolved)

        if not paths:
            return None

        return deduplicate_existing_paths(paths)
    finally:
        if remote_buf:
            _KERNEL32.VirtualFreeEx(h_proc, remote_buf, 0, MEM_RELEASE)
        _KERNEL32.CloseHandle(h_proc)

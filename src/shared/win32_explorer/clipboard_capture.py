"""Safe sequence-verified CF_HDROP clipboard capture, snapshot/restore, and clean Ctrl+C."""

from __future__ import annotations

import ctypes
import os
import time
from contextlib import contextmanager
from typing import Callable, Iterator

import pywintypes
import win32clipboard
import win32con

from src.shared.win32_explorer.listview_reader import (
    deduplicate_existing_paths,
    is_absolute_windows_path,
)
from src.shared.win32_explorer.structs import (
    CLIPBOARD_OPEN_RETRIES,
    CLIPBOARD_OPEN_RETRY_DELAY_SEC,
    GMEM_MOVEABLE,
    INPUT_KEYBOARD,
    KEYEVENTF_EXTENDEDKEY,
    KEYEVENTF_KEYUP,
    MAPVK_VK_TO_VSC,
    MAX_CLIPBOARD_FORMAT_BYTES,
    MODIFIER_POLL_INTERVAL_SEC,
    MODIFIER_RELEASE_WAIT_SEC,
    SAFE_STANDARD_CLIPBOARD_FORMATS,
    SKIPPED_REGISTERED_FORMAT_NAMES,
    VK_C,
    VK_CONTROL,
    VK_LMENU,
    VK_LSHIFT,
    VK_LWIN,
    VK_RMENU,
    VK_RSHIFT,
    VK_RWIN,
    _INPUT,
    _INPUT_UNION,
    _KEYBDINPUT,
)
from src.shared.win32_explorer.win32_bindings import _KERNEL32, _USER32
from src.utils.logger import get_logger

logger = get_logger("shared.win32_explorer.clipboard_capture")


def parse_clipboard_text_paths(
    text: str,
    exists_fn: Callable[[str], bool] = os.path.exists,
) -> list[str]:
    """Parse newline-separated absolute paths from clipboard text strictly."""
    lines = [line.strip().strip('"').strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    paths: list[str] = []
    for line in lines:
        if not is_absolute_windows_path(line) or not exists_fn(line):
            return []
        paths.append(line)
    return deduplicate_existing_paths(paths, exists_fn=exists_fn)


def make_key_input(vk: int, key_up: bool = False, extended: bool = False) -> _INPUT:
    """Build a Win32 ``INPUT`` keyboard event with scan code populated."""
    flags = 0
    if key_up:
        flags |= KEYEVENTF_KEYUP
    if extended:
        flags |= KEYEVENTF_EXTENDEDKEY
    scan = int(_USER32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC))
    return _INPUT(
        type=INPUT_KEYBOARD,
        u=_INPUT_UNION(
            ki=_KEYBDINPUT(
                wVk=vk,
                wScan=scan,
                dwFlags=flags,
                time=0,
                dwExtraInfo=0,
            )
        ),
    )


def is_vk_down(vk: int) -> bool:
    """Return True if virtual key ``vk`` is currently pressed down."""
    return bool(_USER32.GetAsyncKeyState(vk) & 0x8000)


def send_clean_ctrl_c() -> None:
    """Send ``Ctrl+C`` to the active window while neutralizing lingering hotkey modifiers."""
    deadline = time.monotonic() + MODIFIER_RELEASE_WAIT_SEC
    interfering_vks = (
        (VK_LMENU, False),
        (VK_RMENU, True),
        (VK_LSHIFT, False),
        (VK_RSHIFT, False),
        (VK_LWIN, True),
        (VK_RWIN, True),
    )
    while time.monotonic() < deadline:
        if not any(is_vk_down(vk) for vk, _ext in interfering_vks):
            break
        time.sleep(MODIFIER_POLL_INTERVAL_SEC)

    events: list[_INPUT] = [make_key_input(VK_CONTROL, key_up=False)]
    for vk, extended in interfering_vks:
        if is_vk_down(vk):
            events.append(make_key_input(vk, key_up=True, extended=extended))

    events.append(make_key_input(VK_C, key_up=False))
    events.append(make_key_input(VK_C, key_up=True))
    events.append(make_key_input(VK_CONTROL, key_up=True))

    arr = (_INPUT * len(events))(*events)
    _USER32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))


@contextmanager
def open_clipboard_with_retry() -> Iterator[bool]:
    """Open the Windows clipboard safely with retries and guaranteed close."""
    opened = False
    for _ in range(CLIPBOARD_OPEN_RETRIES):
        try:
            win32clipboard.OpenClipboard()
            opened = True
            break
        except pywintypes.error:
            time.sleep(CLIPBOARD_OPEN_RETRY_DELAY_SEC)
    try:
        yield opened
    finally:
        if opened:
            try:
                win32clipboard.CloseClipboard()
            except pywintypes.error:
                pass


def should_snapshot_clipboard_format(fmt: int) -> bool:
    """Return True if ``fmt`` is an HGLOBAL-backed clipboard format safe to copy/restore."""
    if fmt in SAFE_STANDARD_CLIPBOARD_FORMATS:
        return True
    if fmt >= 0xC000:
        try:
            name = win32clipboard.GetClipboardFormatName(fmt)
        except pywintypes.error:
            return False
        return name not in SKIPPED_REGISTERED_FORMAT_NAMES
    return False


def snapshot_clipboard() -> list[tuple[int, bytes]]:
    """Capture all safe HGLOBAL-backed formats currently on the Windows clipboard."""
    snapshot: list[tuple[int, bytes]] = []
    with open_clipboard_with_retry() as opened:
        if not opened:
            return snapshot
        fmt = 0
        while True:
            try:
                fmt = win32clipboard.EnumClipboardFormats(fmt)
            except pywintypes.error:
                break
            if not fmt:
                break
            if not should_snapshot_clipboard_format(fmt):
                continue

            h_data = _USER32.GetClipboardData(fmt)
            if not h_data:
                continue
            size = int(_KERNEL32.GlobalSize(h_data))
            if size <= 0 or size > MAX_CLIPBOARD_FORMAT_BYTES:
                continue
            ptr = _KERNEL32.GlobalLock(h_data)
            if not ptr:
                continue
            try:
                raw_bytes = ctypes.string_at(ptr, size)
                snapshot.append((fmt, raw_bytes))
            finally:
                _KERNEL32.GlobalUnlock(h_data)
    return snapshot


def restore_clipboard(snapshot: list[tuple[int, bytes]]) -> None:
    """Restore a previously captured clipboard snapshot without polluting Win+V history."""
    with open_clipboard_with_retry() as opened:
        if not opened:
            logger.debug("Could not reopen clipboard to restore snapshot.")
            return
        try:
            win32clipboard.EmptyClipboard()
        except pywintypes.error:
            return

        if not snapshot:
            return

        for fmt, raw_bytes in snapshot:
            if not raw_bytes:
                continue
            h_mem = _KERNEL32.GlobalAlloc(GMEM_MOVEABLE, len(raw_bytes))
            if not h_mem:
                continue
            ptr = _KERNEL32.GlobalLock(h_mem)
            if not ptr:
                _KERNEL32.GlobalFree(h_mem)
                continue
            try:
                ctypes.memmove(ptr, raw_bytes, len(raw_bytes))
            finally:
                _KERNEL32.GlobalUnlock(h_mem)

            if not _USER32.SetClipboardData(fmt, h_mem):
                _KERNEL32.GlobalFree(h_mem)

        zero_dword = (0).to_bytes(4, "little")
        for flag_name in (
            "ExcludeClipboardContentFromMonitorProcessing",
            "CanIncludeInClipboardHistory",
        ):
            flag_fmt = int(_USER32.RegisterClipboardFormatW(flag_name))
            if not flag_fmt:
                continue
            h_flag = _KERNEL32.GlobalAlloc(GMEM_MOVEABLE, len(zero_dword))
            if not h_flag:
                continue
            ptr = _KERNEL32.GlobalLock(h_flag)
            if not ptr:
                _KERNEL32.GlobalFree(h_flag)
                continue
            try:
                ctypes.memmove(ptr, zero_dword, len(zero_dword))
            finally:
                _KERNEL32.GlobalUnlock(h_flag)
            if not _USER32.SetClipboardData(flag_fmt, h_flag):
                _KERNEL32.GlobalFree(h_flag)


def read_paths_from_clipboard(allow_text_paths: bool) -> list[str]:
    """Read file paths from the current clipboard (``CF_HDROP`` primary, text optional)."""
    with open_clipboard_with_retry() as opened:
        if not opened:
            return []

        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_HDROP):
            try:
                raw_drop = win32clipboard.GetClipboardData(win32con.CF_HDROP)
                if isinstance(raw_drop, (tuple, list)):
                    return deduplicate_existing_paths([str(p) for p in raw_drop])
            except pywintypes.error as exc:
                logger.debug("Failed reading CF_HDROP from clipboard: %s", exc)

        if allow_text_paths and win32clipboard.IsClipboardFormatAvailable(
            win32con.CF_UNICODETEXT
        ):
            try:
                raw_text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
                if isinstance(raw_text, str):
                    return parse_clipboard_text_paths(raw_text)
            except pywintypes.error as exc:
                logger.debug("Failed reading CF_UNICODETEXT from clipboard: %s", exc)

    return []

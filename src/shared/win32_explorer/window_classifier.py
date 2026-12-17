"""Window classification, child window discovery, and UIPI elevation detection."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

import pywintypes
import win32gui

from src.shared.win32_explorer.structs import (
    COMMON_DIALOG_CLASS,
    DESKTOP_WINDOW_CLASSES,
    EVERYTHING_CLASS_PREFIX,
    EVERYTHING_EXES,
    EXCLUDED_UNIVERSAL_EXES,
    IGNORED_SHELL_CLASSES,
    KNOWN_FILE_EXPLORER_CLASS_PREFIXES,
    KNOWN_FILE_EXPLORER_CLASSES,
    KNOWN_FILE_EXPLORER_EXES,
    NATIVE_EXPLORER_CLASSES,
    PROCESS_QUERY_INFORMATION,
    PROCESS_QUERY_LIMITED_INFORMATION,
    TERMINAL_WINDOW_CLASSES,
    TOKEN_ELEVATION,
    TOKEN_QUERY,
    ExplorerKind,
    _GUITHREADINFO,
    _TOKEN_ELEVATION,
)
from src.shared.win32_explorer.win32_bindings import _ADVAPI32, _KERNEL32, _USER32


def classify_foreground_window(
    class_name: str,
    process_name: str,
    pid: int,
    *,
    current_pid: int | None = None,
    has_shell_defview: bool = False,
) -> ExplorerKind:
    """Classify a foreground window into a concrete extraction strategy."""
    own_pid = os.getpid() if current_pid is None else current_pid
    if pid and pid == own_pid:
        return ExplorerKind.IGNORED

    if class_name in IGNORED_SHELL_CLASSES or class_name in TERMINAL_WINDOW_CLASSES:
        return ExplorerKind.IGNORED

    proc_lower = process_name.lower().strip()

    if class_name in NATIVE_EXPLORER_CLASSES:
        return ExplorerKind.NATIVE_EXPLORER

    if class_name in DESKTOP_WINDOW_CLASSES:
        return ExplorerKind.DESKTOP if has_shell_defview else ExplorerKind.IGNORED

    if class_name.upper().startswith(EVERYTHING_CLASS_PREFIX) or proc_lower in EVERYTHING_EXES:
        return ExplorerKind.EVERYTHING

    if class_name == COMMON_DIALOG_CLASS and has_shell_defview:
        return ExplorerKind.SHELL_DIALOG

    if (
        proc_lower in KNOWN_FILE_EXPLORER_EXES
        or class_name in KNOWN_FILE_EXPLORER_CLASSES
        or any(class_name.startswith(prefix) for prefix in KNOWN_FILE_EXPLORER_CLASS_PREFIXES)
    ):
        return ExplorerKind.KNOWN_THIRD_PARTY

    if has_shell_defview:
        return ExplorerKind.SHELL_DIALOG

    if proc_lower in EXCLUDED_UNIVERSAL_EXES:
        return ExplorerKind.IGNORED

    return ExplorerKind.UNKNOWN


def is_current_process_elevated() -> bool:
    """Return True if the current QuickShortcut process runs elevated (Admin)."""
    token = wintypes.HANDLE()
    if not _ADVAPI32.OpenProcessToken(
        _KERNEL32.GetCurrentProcess(),
        TOKEN_QUERY,
        ctypes.byref(token),
    ):
        return False
    try:
        elevation = _TOKEN_ELEVATION()
        ret_len = wintypes.DWORD(0)
        ok = _ADVAPI32.GetTokenInformation(
            token,
            TOKEN_ELEVATION,
            ctypes.byref(elevation),
            ctypes.sizeof(elevation),
            ctypes.byref(ret_len),
        )
        return bool(ok and elevation.TokenIsElevated)
    finally:
        _KERNEL32.CloseHandle(token)


def is_target_process_elevated_mismatch(pid: int) -> bool:
    """Detect whether ``pid`` is running at a higher integrity level than us (UIPI)."""
    if not pid or is_current_process_elevated():
        return False

    ctypes.set_last_error(0)
    full_handle = _KERNEL32.OpenProcess(PROCESS_QUERY_INFORMATION, False, pid)
    if full_handle:
        _KERNEL32.CloseHandle(full_handle)
        return False

    err = ctypes.get_last_error()
    if err != 5:  # ERROR_ACCESS_DENIED
        return False

    limited_handle = _KERNEL32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if limited_handle:
        _KERNEL32.CloseHandle(limited_handle)
        return True
    return False


def get_process_executable_name(pid: int) -> str:
    """Resolve the lowercase basename of ``pid`` (works across elevation via LIMITED query)."""
    if not pid:
        return ""
    handle = _KERNEL32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf_len = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(buf_len.value)
        if _KERNEL32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        _KERNEL32.CloseHandle(handle)


def is_target_process_32bit(process_handle: int) -> bool:
    """Determine whether an opened target process uses 32-bit pointer sizes."""
    if ctypes.sizeof(ctypes.c_void_p) == 4:
        return True
    is_wow64 = wintypes.BOOL(False)
    if _KERNEL32.IsWow64Process(process_handle, ctypes.byref(is_wow64)):
        return bool(is_wow64.value)
    return False


def find_child_window_by_classes(parent_hwnd: int, class_names: frozenset[str]) -> int | None:
    """Search direct and nested child windows of ``parent_hwnd`` for matching class names."""
    for cls_name in class_names:
        try:
            direct = int(win32gui.FindWindowEx(parent_hwnd, 0, cls_name, None))
            if direct:
                return direct
        except pywintypes.error:
            pass

    found: list[int] = []

    def _enum_cb(child_hwnd: int, _extra: object) -> bool:
        try:
            child_cls = win32gui.GetClassName(child_hwnd)
        except pywintypes.error:
            return True
        if child_cls in class_names:
            found.append(int(child_hwnd))
            return False
        return True

    try:
        win32gui.EnumChildWindows(parent_hwnd, _enum_cb, None)
    except pywintypes.error:
        pass

    return found[0] if found else None


def get_focused_control_class(thread_id: int) -> str:
    """Return the Win32 class name of the focused child control in ``thread_id``."""
    if not thread_id:
        return ""
    info = _GUITHREADINFO()
    info.cbSize = ctypes.sizeof(_GUITHREADINFO)
    if not _USER32.GetGUIThreadInfo(thread_id, ctypes.byref(info)):
        return ""
    focused_hwnd = int(info.hwndFocus or 0)
    if not focused_hwnd:
        return ""
    try:
        return str(win32gui.GetClassName(focused_hwnd) or "")
    except pywintypes.error:
        return ""

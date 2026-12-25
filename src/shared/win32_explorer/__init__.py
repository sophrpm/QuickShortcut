"""Public API for the universal Windows File Explorer selection bridge."""

from src.shared.win32_explorer.bridge import (
    ElevationMismatchError,
    ExplorerBridge,
    ExplorerBridgeError,
    ExplorerKind,
    ForegroundWindowContext,
    classify_foreground_window,
    cleanup_thread_com_shell,
    deduplicate_existing_paths,
    init_thread_com_shell,
    is_absolute_windows_path,
    normalize_directory_cell,
    parse_clipboard_text_paths,
    resolve_listview_row_path,
)

__all__ = [
    "ElevationMismatchError",
    "ExplorerBridge",
    "ExplorerBridgeError",
    "ExplorerKind",
    "ForegroundWindowContext",
    "classify_foreground_window",
    "cleanup_thread_com_shell",
    "deduplicate_existing_paths",
    "init_thread_com_shell",
    "is_absolute_windows_path",
    "normalize_directory_cell",
    "parse_clipboard_text_paths",
    "resolve_listview_row_path",
]

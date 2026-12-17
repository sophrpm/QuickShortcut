"""Backward-compatible facade delegating to ``features.sistema`` and ``features.programas``."""

from __future__ import annotations

try:
    import win32con
    import win32gui
except ImportError:  # pragma: no cover
    win32con = None  # type: ignore[assignment]
    win32gui = None  # type: ignore[assignment]

from src.features.programas import ProgramLauncherService, launch_program
from src.features.sistema import (
    PROTECTED_WINDOW_CLASSES,
    STARTUP_REG_PATH,
    STARTUP_TASK_NAME,
    STARTUP_VALUE_NAME,
    SystemActionResult,
    build_startup_command,
    build_startup_task_xml,
    execute_power_action,
    execute_system_shortcut,
    is_running_as_admin,
    is_startup_enabled,
    is_startup_task_registered,
    open_path_in_explorer,
    set_startup_enabled,
)
from src.features.sistema.elevation import relaunch_as_administrator as _relaunch_impl
from src.features.sistema.windows import (
    close_window_by_hwnd as _close_window_impl,
    get_foreground_window_info as _get_fg_impl,
)


def get_foreground_window_info() -> tuple[int, str, str] | None:
    """Delegate to ``features.sistema.windows.get_foreground_window_info``."""
    return _get_fg_impl(win32gui_mod=win32gui)


def close_window_by_hwnd(
    hwnd: int,
    window_title: str = "",
    class_name: str = "",
) -> SystemActionResult:
    """Delegate to ``features.sistema.windows.close_window_by_hwnd``."""
    return _close_window_impl(
        hwnd,
        window_title,
        class_name,
        win32gui_mod=win32gui,
        win32con_mod=win32con,
    )


def relaunch_as_administrator() -> SystemActionResult:
    """Delegate to ``features.sistema.elevation.relaunch_as_administrator``."""
    return _relaunch_impl(is_admin_fn=is_running_as_admin)


__all__ = [
    "PROTECTED_WINDOW_CLASSES",
    "STARTUP_REG_PATH",
    "STARTUP_TASK_NAME",
    "STARTUP_VALUE_NAME",
    "ProgramLauncherService",
    "SystemActionResult",
    "build_startup_command",
    "build_startup_task_xml",
    "close_window_by_hwnd",
    "execute_power_action",
    "execute_system_shortcut",
    "get_foreground_window_info",
    "is_running_as_admin",
    "is_startup_enabled",
    "is_startup_task_registered",
    "launch_program",
    "open_path_in_explorer",
    "relaunch_as_administrator",
    "set_startup_enabled",
]

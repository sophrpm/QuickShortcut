"""Public API for the Sistema feature package (power, windows, startup, elevation)."""

from src.features.sistema.elevation import is_running_as_admin, relaunch_as_administrator
from src.features.sistema.models import SystemActionResult
from src.features.sistema.power import execute_power_action
from src.features.sistema.service import execute_system_shortcut
from src.features.sistema.startup import (
    STARTUP_REG_PATH,
    STARTUP_TASK_NAME,
    STARTUP_VALUE_NAME,
    build_startup_command,
    build_startup_task_xml,
    is_startup_enabled,
    is_startup_task_registered,
    set_startup_enabled,
)
from src.features.sistema.windows import (
    PROTECTED_WINDOW_CLASSES,
    close_window_by_hwnd,
    get_foreground_window_info,
    open_path_in_explorer,
)

__all__ = [
    "PROTECTED_WINDOW_CLASSES",
    "STARTUP_REG_PATH",
    "STARTUP_TASK_NAME",
    "STARTUP_VALUE_NAME",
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
    "open_path_in_explorer",
    "relaunch_as_administrator",
    "set_startup_enabled",
]

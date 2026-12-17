"""Sistema feature service dispatching window, power, and program actions."""

from __future__ import annotations

from src.config.models import ActionType, Shortcut
from src.features.programas.launcher import launch_program
from src.features.sistema.models import SystemActionResult
from src.features.sistema.power import execute_power_action
from src.features.sistema.windows import close_window_by_hwnd, get_foreground_window_info


def execute_system_shortcut(
    shortcut: Shortcut,
    target_hwnd: int | None = None,
    target_window_title: str = "",
    target_window_class: str = "",
) -> SystemActionResult:
    """Dispatch a non-file shortcut (program launcher, close window, or power action)."""
    if shortcut.action is ActionType.RUN_PROGRAM:
        return launch_program(shortcut.destination, shortcut.arguments)
    if shortcut.action is ActionType.CLOSE_WINDOW:
        if target_hwnd is None:
            info = get_foreground_window_info()
            if info is None:
                return SystemActionResult(
                    success=False,
                    title="Sin ventana activa",
                    message="No se detectó ninguna ventana activa para cerrar.",
                )
            target_hwnd, target_window_title, target_window_class = info
        return close_window_by_hwnd(target_hwnd, target_window_title, target_window_class)
    return execute_power_action(shortcut.action)

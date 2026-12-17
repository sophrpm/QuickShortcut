"""Active window inspection, safe WM_CLOSE closing, and File Explorer reveal helpers."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

try:
    import win32con
    import win32gui
except ImportError:  # pragma: no cover - optional in non-Windows CI
    win32con = None  # type: ignore[assignment]
    win32gui = None  # type: ignore[assignment]

from src.features.sistema.models import SystemActionResult
from src.utils.logger import get_logger

logger = get_logger("features.sistema.windows")

# Core Windows shell window classes that must never be closed by Close Active Window.
PROTECTED_WINDOW_CLASSES: frozenset[str] = frozenset(
    {
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "NotifyIconOverflowWindow",
        "Windows.UI.Core.CoreWindow",
    }
)


def get_foreground_window_info(win32gui_mod: Any = None) -> tuple[int, str, str] | None:
    """Return ``(hwnd, title, class_name)`` of the current foreground window."""
    gui = win32gui if win32gui_mod is None else win32gui_mod
    if gui is None:
        return None
    try:
        hwnd = int(gui.GetForegroundWindow())
        if not hwnd:
            return None
        title = str(gui.GetWindowText(hwnd) or "").strip()
        class_name = str(gui.GetClassName(hwnd) or "").strip()
        return hwnd, title, class_name
    except Exception as exc:  # noqa: BLE001
        logger.debug("Unable to inspect foreground window: %s", exc)
        return None


def close_window_by_hwnd(
    hwnd: int,
    window_title: str = "",
    class_name: str = "",
    *,
    win32gui_mod: Any = None,
    win32con_mod: Any = None,
) -> SystemActionResult:
    """Send a polite ``WM_CLOSE`` message to ``hwnd``, protecting Windows shell windows."""
    gui = win32gui if win32gui_mod is None else win32gui_mod
    con = win32con if win32con_mod is None else win32con_mod

    if gui is None or con is None:
        return SystemActionResult(
            success=False,
            title="Error de Windows",
            message="Las utilidades Win32 no están disponibles para cerrar ventanas.",
        )

    if not hwnd or not gui.IsWindow(hwnd):
        return SystemActionResult(
            success=False,
            title="Sin ventana activa",
            message="No hay una ventana válida en primer plano para cerrar.",
        )

    resolved_class = class_name or str(gui.GetClassName(hwnd) or "")
    if resolved_class in PROTECTED_WINDOW_CLASSES:
        return SystemActionResult(
            success=False,
            title="Acción protegida",
            message="No se permite cerrar el escritorio ni la barra de tareas de Windows.",
        )

    label = window_title or str(gui.GetWindowText(hwnd) or "").strip() or "la ventana activa"

    try:
        gui.PostMessage(hwnd, con.WM_CLOSE, 0, 0)
        logger.info("Sent WM_CLOSE to hwnd=%d (%s)", hwnd, label)
        return SystemActionResult(
            success=True,
            title="Ventana cerrada",
            message=f"Se envió la orden de cierre a '{label}'.",
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to post WM_CLOSE to hwnd=%d: %s", hwnd, exc)
        return SystemActionResult(
            success=False,
            title="No se pudo cerrar la ventana",
            message=f"Windows rechazó cerrar '{label}' (puede requerir privilegios de administrador).",
        )


def open_path_in_explorer(target_path: str | Path) -> SystemActionResult:
    """Open a folder in Windows File Explorer safely."""
    path = Path(target_path)
    try:
        if not path.exists():
            return SystemActionResult(
                success=False,
                title="Ruta no disponible",
                message=f"La carpeta '{path}' no existe o la unidad está desconectada.",
            )
        os.startfile(str(path))  # type: ignore[attr-defined]
        return SystemActionResult(
            success=True,
            title="Carpeta abierta",
            message=f"Se abrió '{path}' en el Explorador de Windows.",
        )
    except OSError as exc:
        logger.error("Failed to open folder %s: %s", path, exc)
        return SystemActionResult(
            success=False,
            title="Error al abrir carpeta",
            message=f"No se pudo abrir '{path}': {exc}",
        )

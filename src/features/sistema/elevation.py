"""Windows UAC administrator privilege detection and elevated relaunch."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path
from typing import Callable

from src.features.sistema.models import SystemActionResult
from src.utils.logger import get_logger

logger = get_logger("features.sistema.elevation")


def is_running_as_admin() -> bool:
    """Return True if the current process has Windows Administrator privileges."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def relaunch_as_administrator(
    *,
    is_admin_fn: Callable[[], bool] | None = None,
) -> SystemActionResult:
    """Request Windows UAC elevation to relaunch QuickShortcut as Administrator."""
    check_admin = is_running_as_admin if is_admin_fn is None else is_admin_fn
    if check_admin():
        return SystemActionResult(
            success=True,
            title="Privilegios de Administrador",
            message="QuickShortcut ya se está ejecutando como Administrador.",
        )

    try:
        if getattr(sys, "frozen", False):
            executable = str(Path(sys.executable).resolve())
            parameters = ""
            working_dir = str(Path(executable).parent)
        else:
            python_exe = Path(sys.executable).resolve()
            pythonw = python_exe.with_name("pythonw.exe")
            launcher = pythonw if pythonw.exists() else python_exe
            # src/features/sistema/elevation.py -> parents[2] == src/
            main_script = Path(__file__).resolve().parents[2] / "main.py"
            executable = str(launcher)
            parameters = f'"{main_script}"'
            working_dir = str(main_script.parents[1])

        ret = int(
            ctypes.windll.shell32.ShellExecuteW(
                None,
                "runas",
                executable,
                parameters,
                working_dir,
                1,  # SW_SHOWNORMAL
            )
        )
        if ret <= 32:
            if ret == 5:
                return SystemActionResult(
                    success=False,
                    title="Elevación cancelada",
                    message="La solicitud de Administrador (UAC) fue cancelada o denegada.",
                )
            return SystemActionResult(
                success=False,
                title="Error al elevar privilegios",
                message=f"No se pudo reiniciar como Administrador (código ShellExecute {ret}).",
            )

        logger.info("Requested elevated relaunch via UAC: %s %s", executable, parameters)
        return SystemActionResult(
            success=True,
            title="Reiniciando como Administrador",
            message="Se inició una nueva instancia con privilegios de Administrador.",
        )
    except OSError as exc:
        logger.error("Failed to relaunch as administrator: %s", exc)
        return SystemActionResult(
            success=False,
            title="Error al elevar privilegios",
            message=f"No se pudo solicitar elevación de Windows: {exc}",
        )

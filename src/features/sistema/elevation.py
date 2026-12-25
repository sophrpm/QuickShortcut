"""Windows UAC administrator privilege detection and 64-bit-safe elevated relaunch."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Callable

from src.features.sistema.models import SystemActionResult
from src.utils.logger import get_logger

logger = get_logger("features.sistema.elevation")

ELEVATED_RESTART_FLAG = "--elevated-restart"


def is_running_as_admin() -> bool:
    """Return True if the current process has Windows Administrator privileges."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def _shell_execute_runas(
    executable: str,
    parameters: str,
    working_dir: str,
) -> int:
    """Invoke ``ShellExecuteW("runas", ...)`` safely on 64-bit Windows without HINSTANCE truncation."""
    shell32 = ctypes.windll.shell32
    fn = shell32.ShellExecuteW
    # Configure 64-bit-safe signature when calling the real ctypes WinDLL function (not a test mock).
    if isinstance(fn, ctypes._CFuncPtr):
        fn.argtypes = [
            wintypes.HWND,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            ctypes.c_int,
        ]
        fn.restype = ctypes.c_void_p

    raw_ret = fn(
        None,
        "runas",
        executable,
        parameters,
        working_dir,
        1,  # SW_SHOWNORMAL
    )
    if raw_ret is None:
        return 0
    return int(raw_ret)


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
            executable = str(Path(sys.executable))
            parameters = ELEVATED_RESTART_FLAG
            working_dir = str(Path(executable).parent)
        else:
            # Keep sys.executable without .resolve() so symlinked .venv launchers stay in the venv.
            python_exe = Path(sys.executable)
            pythonw = python_exe.with_name("pythonw.exe")
            launcher = pythonw if pythonw.exists() else python_exe
            # src/features/sistema/elevation.py -> parents[2] == src/
            main_script = Path(__file__).resolve().parents[2] / "main.py"
            executable = str(launcher)
            parameters = f'"{main_script}" {ELEVATED_RESTART_FLAG}'
            working_dir = str(main_script.parents[1])

        ret = _shell_execute_runas(executable, parameters, working_dir)
        # Per Microsoft Learn: ShellExecuteW returns a value > 32 on success, or error code 0..32 on failure.
        if 0 <= ret <= 32:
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

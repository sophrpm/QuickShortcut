"""Windows power and session commands (restart, shutdown, sleep, lock)."""

from __future__ import annotations

import ctypes
import subprocess

from src.config.models import ActionType
from src.features.sistema.models import SystemActionResult
from src.utils.logger import get_logger

logger = get_logger("features.sistema.power")
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def execute_power_action(action: ActionType) -> SystemActionResult:
    """Execute a Windows session or power command (restart, shutdown, sleep, lock)."""
    try:
        if action is ActionType.SYSTEM_LOCK:
            ok = bool(ctypes.windll.user32.LockWorkStation())
            if not ok:
                return SystemActionResult(
                    success=False,
                    title="Error al bloquear",
                    message="Windows no permitió bloquear la estación de trabajo.",
                )
            logger.info("Locked workstation.")
            return SystemActionResult(
                success=True,
                title="Sesión bloqueada",
                message="La sesión de Windows se bloqueó correctamente.",
            )

        if action is ActionType.SYSTEM_SLEEP:
            ok = bool(ctypes.windll.powrprof.SetSuspendState(False, False, False))
            if not ok:
                return SystemActionResult(
                    success=False,
                    title="Error al suspender",
                    message="No se pudo suspender el equipo. Verifica el plan de energía de Windows.",
                )
            logger.info("Triggered system sleep.")
            return SystemActionResult(
                success=True,
                title="Suspendiendo equipo",
                message="El equipo entró en modo suspensión.",
            )

        if action is ActionType.SYSTEM_RESTART:
            result = subprocess.run(
                ["shutdown", "/r", "/t", "0"],
                capture_output=True,
                text=True,
                check=False,
                creationflags=CREATE_NO_WINDOW,
            )
            if result.returncode != 0:
                detail = result.stderr.strip() or f"código {result.returncode}"
                return SystemActionResult(
                    success=False,
                    title="Error al reiniciar",
                    message=f"No se pudo reiniciar Windows: {detail}",
                )
            logger.info("Triggered system restart.")
            return SystemActionResult(
                success=True,
                title="Reiniciando equipo",
                message="Windows se reiniciará ahora.",
            )

        if action is ActionType.SYSTEM_SHUTDOWN:
            result = subprocess.run(
                ["shutdown", "/s", "/t", "0"],
                capture_output=True,
                text=True,
                check=False,
                creationflags=CREATE_NO_WINDOW,
            )
            if result.returncode != 0:
                detail = result.stderr.strip() or f"código {result.returncode}"
                return SystemActionResult(
                    success=False,
                    title="Error al apagar",
                    message=f"No se pudo apagar Windows: {detail}",
                )
            logger.info("Triggered system shutdown.")
            return SystemActionResult(
                success=True,
                title="Apagando equipo",
                message="Windows se apagará ahora.",
            )

        return SystemActionResult(
            success=False,
            title="Acción no soportada",
            message=f"La acción '{action.value}' no es un comando de energía.",
        )
    except PermissionError as exc:
        logger.error("Permission denied executing %s: %s", action.value, exc)
        return SystemActionResult(
            success=False,
            title="Permisos insuficientes",
            message=f"Tu usuario no tiene permisos para ejecutar '{action.display_label}'.",
        )
    except OSError as exc:
        logger.error("OS error executing %s: %s", action.value, exc)
        return SystemActionResult(
            success=False,
            title="Error del sistema",
            message=f"No se pudo ejecutar '{action.display_label}': {exc}",
        )

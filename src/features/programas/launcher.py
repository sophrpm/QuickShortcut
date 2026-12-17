"""Programas feature: launch executables, shortcuts (.lnk/.url), and scripts cleanly."""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

from src.shared.results import SystemActionResult
from src.utils.logger import get_logger

logger = get_logger("features.programas.launcher")


def launch_program(target: str, arguments: str = "") -> SystemActionResult:
    """Launch an executable, script, or shortcut without blocking the GUI."""
    cleaned_target = target.strip()
    if not cleaned_target:
        return SystemActionResult(
            success=False,
            title="Error al ejecutar programa",
            message="La ruta del programa está vacía.",
        )

    target_path = Path(cleaned_target)
    if target_path.is_absolute() and not target_path.exists():
        return SystemActionResult(
            success=False,
            title="Programa no encontrado",
            message=f"No existe el archivo o programa: {cleaned_target}",
        )

    display_name = target_path.name or cleaned_target
    args_text = arguments.strip()

    try:
        if target_path.suffix.lower() in {".lnk", ".url"} and not args_text:
            os.startfile(str(target_path))  # type: ignore[attr-defined]
        else:
            parsed_args = shlex.split(args_text, posix=False) if args_text else []
            cmd = [cleaned_target, *parsed_args]
            working_dir = (
                str(target_path.parent)
                if target_path.is_absolute() and target_path.parent.exists()
                else None
            )
            subprocess.Popen(
                cmd,
                cwd=working_dir,
                close_fds=True,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        logger.info("Launched program: %s (args=%r)", cleaned_target, args_text)
        return SystemActionResult(
            success=True,
            title="QuickShortcut",
            message=f"Programa ejecutado: {display_name}",
        )
    except PermissionError as exc:
        logger.error("Permission denied launching %s: %s", cleaned_target, exc)
        return SystemActionResult(
            success=False,
            title="Permiso denegado",
            message=f"Sin permisos para ejecutar '{display_name}'. Puede requerir administrador.",
        )
    except FileNotFoundError as exc:
        logger.error("Program not found %s: %s", cleaned_target, exc)
        return SystemActionResult(
            success=False,
            title="Programa no encontrado",
            message=f"No se pudo encontrar '{display_name}'. Verifica la ruta.",
        )
    except (ValueError, OSError) as exc:
        logger.error("Failed to launch %s: %s", cleaned_target, exc)
        return SystemActionResult(
            success=False,
            title="Error al ejecutar programa",
            message=f"No se pudo iniciar '{display_name}': {exc}",
        )


class ProgramLauncherService:
    """Service wrapper for launching configured desktop programs."""

    def launch(self, target: str, arguments: str = "") -> SystemActionResult:
        """Launch ``target`` with optional command-line ``arguments``."""
        return launch_program(target, arguments)

"""Windows startup registration via HKCU Run registry key and elevated Task Scheduler."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

try:
    import winreg
except ImportError:  # pragma: no cover - Windows-only module
    winreg = None  # type: ignore[assignment]

from src.features.sistema.elevation import is_running_as_admin
from src.utils.logger import get_logger

logger = get_logger("features.sistema.startup")

STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_VALUE_NAME = "QuickShortcut"
STARTUP_TASK_NAME = "QuickShortcut"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def _build_launch_parts() -> tuple[str, str]:
    """Return ``(executable, arguments)`` used to start the app (frozen or dev mode)."""
    if getattr(sys, "frozen", False):
        return str(Path(sys.executable).resolve()), ""

    python_exe = Path(sys.executable).resolve()
    pythonw = python_exe.with_name("pythonw.exe")
    launcher = pythonw if pythonw.exists() else python_exe
    # src/features/sistema/startup.py -> parents[2] == src/
    main_script = Path(__file__).resolve().parents[2] / "main.py"
    return str(launcher), f'"{main_script}"'


def _run_schtasks(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["schtasks", *args],
        capture_output=True,
        text=True,
        check=False,
        creationflags=CREATE_NO_WINDOW,
    )


def is_startup_task_registered() -> bool:
    """Return True if the elevated logon scheduled task exists."""
    try:
        return _run_schtasks(["/Query", "/TN", STARTUP_TASK_NAME]).returncode == 0
    except OSError:
        return False


def build_startup_task_xml(executable: str, arguments: str, user: str) -> str:
    """Build Task Scheduler XML launching the app elevated at logon without UAC prompts."""
    args_xml = f"<Arguments>{xml_escape(arguments)}</Arguments>" if arguments else ""
    working_dir = xml_escape(str(Path(executable).parent))
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\n'
        '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
        "  <Triggers><LogonTrigger><Enabled>true</Enabled>"
        f"<UserId>{xml_escape(user)}</UserId></LogonTrigger></Triggers>\n"
        f'  <Principals><Principal id="Author"><UserId>{xml_escape(user)}</UserId>'
        "<LogonType>InteractiveToken</LogonType><RunLevel>HighestAvailable</RunLevel>"
        "</Principal></Principals>\n"
        "  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>"
        "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>"
        "<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>"
        "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit><Enabled>true</Enabled></Settings>\n"
        f'  <Actions Context="Author"><Exec><Command>{xml_escape(executable)}</Command>'
        f"{args_xml}<WorkingDirectory>{working_dir}</WorkingDirectory></Exec></Actions>\n"
        "</Task>\n"
    )


def _create_startup_task() -> tuple[bool, str]:
    executable, arguments = _build_launch_parts()
    domain = os.environ.get("USERDOMAIN", "")
    username = os.environ.get("USERNAME", "")
    user = f"{domain}\\{username}" if domain and username else username
    xml = build_startup_task_xml(executable, arguments, user)

    xml_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", suffix=".xml", delete=False, encoding="utf-16"
        ) as handle:
            handle.write(xml)
            xml_path = handle.name
        result = _run_schtasks(["/Create", "/TN", STARTUP_TASK_NAME, "/XML", xml_path, "/F"])
    except OSError as exc:
        logger.error("Could not create startup scheduled task: %s", exc)
        return False, f"No se pudo crear la tarea programada: {exc}"
    finally:
        if xml_path:
            try:
                os.remove(xml_path)
            except OSError:
                pass

    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        logger.error("schtasks /Create failed: %s", detail)
        return False, f"No se pudo crear la tarea programada: {detail}"
    return True, ""


def _delete_startup_task() -> bool:
    if not is_startup_task_registered():
        return True
    try:
        _run_schtasks(["/Delete", "/TN", STARTUP_TASK_NAME, "/F"])
    except OSError:
        return False
    return not is_startup_task_registered()


def build_startup_command() -> str:
    """Build the command string registered under Windows Run startup key."""
    executable, arguments = _build_launch_parts()
    return f'"{executable}" {arguments}'.strip()


def is_startup_enabled() -> bool:
    """Check whether QuickShortcut is registered to start with Windows."""
    if is_startup_task_registered():
        return True
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_READ
        ) as key:
            value, _ = winreg.QueryValueEx(key, STARTUP_VALUE_NAME)
            return bool(str(value).strip())
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.warning("Could not query Windows startup registry entry: %s", exc)
        return False


def _remove_run_key_value() -> None:
    if winreg is None:
        return
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, STARTUP_VALUE_NAME)
    except OSError:
        pass


def _set_run_key_startup(enabled: bool) -> tuple[bool, str]:
    if winreg is None:
        return False, "El registro de Windows no está disponible en este sistema."
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            STARTUP_REG_PATH,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            if enabled:
                command = build_startup_command()
                winreg.SetValueEx(key, STARTUP_VALUE_NAME, 0, winreg.REG_SZ, command)
                logger.info("Enabled Windows startup entry: %s", command)
                return True, "Inicio automático con Windows activado."
            try:
                winreg.DeleteValue(key, STARTUP_VALUE_NAME)
            except FileNotFoundError:
                pass
            logger.info("Disabled Windows startup entry.")
            return True, "Inicio automático con Windows desactivado."
    except PermissionError as exc:
        logger.error("Permission denied modifying startup registry: %s", exc)
        return False, "Permisos insuficientes para modificar el inicio automático de Windows."
    except OSError as exc:
        logger.error("OS error modifying startup registry: %s", exc)
        return False, f"No se pudo actualizar el inicio automático: {exc}"


def set_startup_enabled(enabled: bool, elevated: bool = False) -> tuple[bool, str]:
    """Enable or disable launching the application automatically on Windows login."""
    if enabled and elevated and is_running_as_admin():
        created, detail = _create_startup_task()
        if created:
            _remove_run_key_value()
            logger.info("Enabled elevated startup scheduled task.")
            return True, "Inicio automático con Windows (como Administrador) activado."
        logger.warning("Falling back to Run key startup: %s", detail)

    if not enabled:
        task_removed = _delete_startup_task()
        ok, message = _set_run_key_startup(False)
        if ok and not task_removed:
            return False, (
                "No se pudo quitar la tarea programada de inicio. "
                "Desactívala desde una instancia ejecutada como Administrador."
            )
        return ok, message

    if not elevated:
        _delete_startup_task()
    return _set_run_key_startup(True)

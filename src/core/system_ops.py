"""Windows system commands: program launcher, active window closing, power, and startup."""

from __future__ import annotations

import ctypes
import os
import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

try:
    import winreg
except ImportError:  # pragma: no cover - Windows-only module
    winreg = None  # type: ignore[assignment]

try:
    import pywintypes
    import win32con
    import win32gui
except ImportError:  # pragma: no cover - optional in non-Windows CI
    pywintypes = None  # type: ignore[assignment]
    win32con = None  # type: ignore[assignment]
    win32gui = None  # type: ignore[assignment]

from src.config.models import ActionType, Shortcut
from src.utils.logger import get_logger

logger = get_logger("core.system_ops")

STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_VALUE_NAME = "QuickShortcut"
STARTUP_TASK_NAME = "QuickShortcut"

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

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


@dataclass(slots=True)
class SystemActionResult:
    """Structured outcome of executing a program or Windows system command."""

    success: bool
    title: str
    message: str


def _build_launch_parts() -> tuple[str, str]:
    """Return ``(executable, arguments)`` used to start the app (frozen or dev mode)."""
    if getattr(sys, "frozen", False):
        return str(Path(sys.executable).resolve()), ""

    python_exe = Path(sys.executable).resolve()
    pythonw = python_exe.with_name("pythonw.exe")
    launcher = pythonw if pythonw.exists() else python_exe
    main_script = Path(__file__).resolve().parents[1] / "main.py"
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
    """Build Task Scheduler XML launching the app elevated at logon without UAC prompts.

    Battery and execution-time limits are disabled so the tray app always starts on
    laptops and is never killed after the default 72 hours.
    """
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
    """Register the elevated logon task (requires the current process to be elevated)."""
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
    """Delete the elevated logon task. Returns True if it no longer exists."""
    if not is_startup_task_registered():
        return True
    try:
        _run_schtasks(["/Delete", "/TN", STARTUP_TASK_NAME, "/F"])
    except OSError:
        return False
    return not is_startup_task_registered()


def build_startup_command() -> str:
    """Build the command string registered under Windows Run startup key.

    Uses the compiled executable path when bundled with PyInstaller, or
    ``pythonw.exe`` + ``src/main.py`` when running in a development environment.

    Returns:
        Quoted Windows command line string.
    """
    executable, arguments = _build_launch_parts()
    return f'"{executable}" {arguments}'.strip()


def is_startup_enabled() -> bool:
    """Check whether QuickMove Shortcuts is registered to start with Windows."""
    if is_startup_task_registered():
        return True
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, STARTUP_VALUE_NAME)
            return bool(str(value).strip())
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.warning("Could not query Windows startup registry entry: %s", exc)
        return False


def set_startup_enabled(enabled: bool, elevated: bool = False) -> tuple[bool, str]:
    """Enable or disable launching the application automatically on Windows login.

    When ``elevated`` is True and the process is already Administrator, an elevated
    scheduled task (no UAC prompt at logon) is registered instead of the ``Run`` key.

    Returns:
        Tuple ``(ok, detail_message)``.
    """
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
        # Switching away from elevated startup: drop the scheduled task if we can.
        _delete_startup_task()
    return _set_run_key_startup(True)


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
    """Add or remove the HKCU Run startup value.

    Args:
        enabled: True to register in ``HKCU\\...\\Run``, False to remove.

    Returns:
        Tuple ``(ok, detail_message)``.
    """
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


def get_foreground_window_info() -> tuple[int, str, str] | None:
    """Return ``(hwnd, title, class_name)`` of the current foreground window."""
    if win32gui is None:
        return None
    try:
        hwnd = int(win32gui.GetForegroundWindow())
        if not hwnd:
            return None
        title = str(win32gui.GetWindowText(hwnd) or "").strip()
        class_name = str(win32gui.GetClassName(hwnd) or "").strip()
        return hwnd, title, class_name
    except Exception as exc:  # noqa: BLE001
        logger.debug("Unable to inspect foreground window: %s", exc)
        return None


def launch_program(target: str, arguments: str = "") -> SystemActionResult:
    """Launch an executable, script, or shortcut without blocking the GUI.

    Args:
        target: Absolute path or executable name.
        arguments: Optional command-line arguments string.

    Returns:
        ``SystemActionResult`` with outcome details.
    """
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
            working_dir = str(target_path.parent) if target_path.is_absolute() and target_path.parent.exists() else None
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


def close_window_by_hwnd(hwnd: int, window_title: str = "", class_name: str = "") -> SystemActionResult:
    """Send a polite ``WM_CLOSE`` message to the specified window handle.

    Refuses to close protected Windows shell components (desktop/taskbar).

    Args:
        hwnd: Target window handle.
        window_title: Optional cached window title for user notifications.
        class_name: Optional cached window class name.

    Returns:
        ``SystemActionResult`` describing whether the close request was sent.
    """
    if win32gui is None or win32con is None:
        return SystemActionResult(
            success=False,
            title="Error de Windows",
            message="Las utilidades Win32 no están disponibles para cerrar ventanas.",
        )

    if not hwnd or not win32gui.IsWindow(hwnd):
        return SystemActionResult(
            success=False,
            title="Sin ventana activa",
            message="No hay una ventana válida en primer plano para cerrar.",
        )

    resolved_class = class_name or str(win32gui.GetClassName(hwnd) or "")
    if resolved_class in PROTECTED_WINDOW_CLASSES:
        return SystemActionResult(
            success=False,
            title="Acción protegida",
            message="No se permite cerrar el escritorio ni la barra de tareas de Windows.",
        )

    label = window_title or str(win32gui.GetWindowText(hwnd) or "").strip() or "la ventana activa"

    try:
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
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


def execute_power_action(action: ActionType) -> SystemActionResult:
    """Execute a Windows session or power command (restart, shutdown, sleep, lock).

    Args:
        action: One of ``SYSTEM_RESTART``, ``SYSTEM_SHUTDOWN``,
            ``SYSTEM_SLEEP``, or ``SYSTEM_LOCK``.

    Returns:
        ``SystemActionResult`` describing success or specific OS error.
    """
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


def is_running_as_admin() -> bool:
    """Return True if the current process has Windows Administrator privileges."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def relaunch_as_administrator() -> SystemActionResult:
    """Request Windows UAC elevation to relaunch QuickMove Shortcuts as Administrator.

    Uses the official Win32 ``ShellExecuteW("runas")`` flow so Windows prompts the
    user with standard UAC consent. Required when interacting with elevated file
    explorers such as Everything configured with ``run_as_admin=1``.
    """
    if is_running_as_admin():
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
            main_script = Path(__file__).resolve().parents[1] / "main.py"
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


def open_path_in_explorer(target_path: str | Path) -> SystemActionResult:
    """Open a folder in Windows File Explorer safely.

    Args:
        target_path: Directory path to reveal in File Explorer.

    Returns:
        ``SystemActionResult`` indicating success or a Spanish error message.
    """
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

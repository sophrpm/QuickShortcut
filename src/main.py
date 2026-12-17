"""PySide6 application entry point wiring persistence, core services, GUI, and tray."""

from __future__ import annotations

import ctypes
import sys
import threading
from collections import deque
from pathlib import Path
from uuid import uuid4

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from src.config.models import ActionType, ActivityEntry, AppSettings, Shortcut, ThemeMode
from src.config.storage import ShortcutStorage
from src.core.explorer_bridge import ElevationMismatchError, ExplorerBridge, ExplorerBridgeError
from src.core.file_ops import (
    DestinationUnavailableError,
    TransferItemResult,
    TransferProgress,
    TransferReport,
    create_directory,
    execute_transfer,
    undo_move_batch,
    validate_folder_name,
)
from src.core.hotkey_manager import HotkeyManager
from src.core.system_ops import (
    SystemActionResult,
    execute_system_shortcut,
    get_foreground_window_info,
    is_running_as_admin,
    is_startup_enabled,
    is_startup_task_registered,
    launch_program,
    open_path_in_explorer,
    relaunch_as_administrator,
    set_startup_enabled,
)
from src.ui.main_window import MainWindow
from src.ui.progress_dialog import TransferProgressDialog
from src.ui.tray_icon import APP_NAME, TrayIconManager, load_tray_qicon
from src.utils.logger import get_log_file_path, get_logger, setup_logging

SINGLE_INSTANCE_MUTEX = "Local\\QuickShortcut_SingleInstance_Mutex"
APP_USER_MODEL_ID = "QuickShortcut.Desktop.1"
ERROR_ALREADY_EXISTS = 183
MAX_HISTORY_ITEMS = 50

logger = get_logger("main")


def _configure_windows_shell() -> None:
    """Assign a Windows AppUserModelID for proper taskbar grouping and notifications."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass


def _acquire_single_instance_mutex() -> int | None:
    """Acquire a named Windows mutex to prevent duplicate app instances."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, SINGLE_INSTANCE_MUTEX)
    if not handle:
        return None
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return int(handle)


def _release_mutex(handle: int | None) -> None:
    """Release the single-instance Windows mutex on exit."""
    if handle is None:
        return
    try:
        ctypes.windll.kernel32.CloseHandle(handle)
    except (AttributeError, OSError):
        pass


class _UiSignalBridge(QObject):
    """Thread-safe Qt signal bridge marshalling worker-thread events onto the Qt GUI thread."""

    ui_state_dirty = Signal()
    restart_admin_requested = Signal()
    notify_requested = Signal(str, str)
    confirm_requested = Signal(str, str, str, object)
    pick_folder_requested = Signal(str, str, object)
    create_folder_requested = Signal(str, object)
    progress_open_requested = Signal(str, object)
    progress_update_requested = Signal(str, object)
    progress_finish_requested = Signal(str, object)


class QuickMoveApplication:
    """Coordinates storage, hotkeys, COM bridge, system commands, undo history, and Qt 6 UI."""

    def __init__(
        self,
        qt_app: QApplication,
        on_release_mutex: object | None = None,
        on_reacquire_mutex: object | None = None,
    ) -> None:
        self._qt_app = qt_app
        self._on_release_mutex = on_release_mutex
        self._on_reacquire_mutex = on_reacquire_mutex
        self._storage = ShortcutStorage()
        self._explorer_bridge = ExplorerBridge()
        self._state_lock = threading.Lock()
        self._confirm_lock = threading.Lock()
        self._shortcuts: list[Shortcut] = []
        self._settings = AppSettings()
        self._conflicts: dict[str, str] = {}
        self._history: deque[ActivityEntry] = deque(maxlen=MAX_HISTORY_ITEMS)
        self._last_move_items: list[TransferItemResult] = []
        self._progress_dialogs: dict[str, TransferProgressDialog] = {}
        self._tray_hint_shown = False
        self._admin_prompt_declined = False
        self._elevation_failure: SystemActionResult | None = None
        self._shutting_down = False

        self._bridge = _UiSignalBridge()
        self._bridge.restart_admin_requested.connect(
            self._enable_admin_and_restart,
            Qt.ConnectionType.QueuedConnection,
        )
        self._bridge.ui_state_dirty.connect(
            self._push_ui_state,
            Qt.ConnectionType.QueuedConnection,
        )
        self._bridge.notify_requested.connect(
            self._notify_on_ui_thread,
            Qt.ConnectionType.QueuedConnection,
        )
        self._bridge.confirm_requested.connect(
            self._prompt_confirmation_on_ui_thread,
            Qt.ConnectionType.QueuedConnection,
        )
        self._bridge.pick_folder_requested.connect(
            self._pick_folder_on_ui_thread,
            Qt.ConnectionType.QueuedConnection,
        )
        self._bridge.create_folder_requested.connect(
            self._prompt_create_folder_on_ui_thread,
            Qt.ConnectionType.QueuedConnection,
        )
        self._bridge.progress_open_requested.connect(
            self._open_progress_on_ui_thread,
            Qt.ConnectionType.QueuedConnection,
        )
        self._bridge.progress_update_requested.connect(
            self._update_progress_on_ui_thread,
            Qt.ConnectionType.QueuedConnection,
        )
        self._bridge.progress_finish_requested.connect(
            self._finish_progress_on_ui_thread,
            Qt.ConnectionType.QueuedConnection,
        )

        self._hotkey_manager = HotkeyManager(on_trigger=self._handle_hotkey_trigger)
        self._window = MainWindow(
            on_add_or_update=self._save_shortcut,
            on_delete=self._delete_shortcut,
            on_toggle_action=self._toggle_shortcut_action,
            on_toggle_shortcut_enabled=self._toggle_shortcut_enabled,
            on_toggle_shortcut_confirm=self._toggle_shortcut_confirm,
            on_toggle_global_confirm=self._toggle_global_confirm,
            on_toggle_pause=self._toggle_pause,
            on_quick_theme_switch=self._quick_theme_switch,
            on_apply_settings=self._apply_settings,
            on_accept_terms=self._accept_terms,
            on_export_config=self._export_config,
            on_import_config=self._import_config,
            on_open_folder=self._open_folder,
            on_test_program=self._test_program,
            on_open_logs_folder=self._open_logs_folder,
            on_undo_last_move=self._undo_last_move,
            on_clear_history=self._clear_history,
            is_startup_enabled_provider=is_startup_enabled,
            on_minimize_to_tray=self._minimize_to_tray,
            on_restart_as_admin=self._restart_as_admin,
            is_admin_provider=is_running_as_admin,
            on_toggle_always_admin=self._toggle_always_admin,
        )
        self._tray = TrayIconManager(
            on_open=self._window.show_window,
            on_open_settings=self._window.open_settings,
            on_toggle_pause=self._toggle_pause,
            on_exit=self.shutdown,
            is_paused_provider=lambda: self._hotkey_manager.is_paused,
            parent=self._window,
        )

    def run(self) -> int:
        """Load persisted configuration, start background services, and run Qt event loop."""
        load_result = self._storage.load_with_status()
        with self._state_lock:
            self._shortcuts = load_result.shortcuts
            self._settings = load_result.settings
            self._settings.run_on_startup = is_startup_enabled()

        if self._relaunch_elevated_if_requested():
            return 0

        self._refresh_elevated_startup_task()

        self._tray.start()
        self._hotkey_manager.start()
        self._window.show_window()
        self._sync_hotkeys(notify_conflicts=True)

        if self._elevation_failure is not None:
            self._window.show_warning(
                self._elevation_failure.title,
                self._elevation_failure.message,
            )

        if load_result.recovered_from_corruption:
            backup_name = (
                load_result.backup_path.name
                if load_result.backup_path is not None
                else "shortcuts_config.json.bak"
            )
            self._window.show_warning(
                "Configuración recuperada",
                (
                    "El archivo shortcuts_config.json estaba dañado. "
                    f"Se creó un respaldo ({backup_name}) y se generó una "
                    "configuración limpia."
                ),
            )

        logger.info("%s (PySide6 Qt 6) initialized and ready.", APP_NAME)
        try:
            return self._qt_app.exec()
        finally:
            self.shutdown()

    def _relaunch_elevated_if_requested(self) -> bool:
        """Relaunch elevated (UAC) at startup when the user enabled 'always run as admin'.

        Returns:
            True if an elevated instance was launched and this process should exit.
        """
        with self._state_lock:
            wants_admin = self._settings.always_run_as_admin
        if not wants_admin or is_running_as_admin():
            return False

        if callable(self._on_release_mutex):
            self._on_release_mutex()
        result = relaunch_as_administrator()
        if result.success:
            logger.info("Relaunched elevated; exiting non-elevated instance.")
            return True

        logger.warning("Elevated relaunch failed: %s", result.message)
        if callable(self._on_reacquire_mutex):
            self._on_reacquire_mutex()
        self._elevation_failure = result
        return False

    def _refresh_elevated_startup_task(self) -> None:
        """Ensure the no-UAC startup task exists when running elevated with startup enabled."""
        with self._state_lock:
            wanted = self._settings.always_run_as_admin and self._settings.run_on_startup
        if wanted and is_running_as_admin() and not is_startup_task_registered():
            set_startup_enabled(True, elevated=True)

    def _enable_admin_and_restart(self) -> None:
        """Persist 'always run as admin' and relaunch elevated (runs on the Qt GUI thread)."""
        with self._state_lock:
            self._settings.always_run_as_admin = True
            snapshot = list(self._shortcuts)
            settings_copy = self._settings
        self._persist_state(snapshot, settings_copy)

        if self._restart_as_admin():
            return

        # UAC denied/cancelled: do not keep prompting on every launch.
        with self._state_lock:
            self._settings.always_run_as_admin = False
            snapshot = list(self._shortcuts)
            settings_copy = self._settings
        self._persist_state(snapshot, settings_copy)
        self._push_ui_state()

    def _offer_admin_restart(self) -> bool:
        """Ask the user (once per session) to restart as Administrator. Worker-thread safe."""
        if self._admin_prompt_declined or is_running_as_admin():
            return False
        confirmed = self._request_confirmation_sync(
            title="Se requiere Administrador",
            action_label="Reiniciar como Administrador",
            detail_message=(
                "El explorador activo (por ejemplo Everything) se ejecuta como Administrador "
                "y Windows impide que QuickShortcut lea su selección.\n\n"
                "¿Reiniciar QuickShortcut como Administrador y recordar esta opción?"
            ),
        )
        if not confirmed:
            self._admin_prompt_declined = True
            return False
        self._bridge.restart_admin_requested.emit()
        return True

    def shutdown(self) -> None:
        """Stop global hotkeys, remove tray icon, and quit the Qt event loop cleanly."""
        if self._shutting_down:
            return
        self._shutting_down = True
        logger.info("Shutting down %s...", APP_NAME)

        try:
            self._hotkey_manager.stop()
        except Exception:  # noqa: BLE001
            logger.exception("Error stopping HotkeyManager.")

        try:
            self._tray.stop()
        except Exception:  # noqa: BLE001
            logger.exception("Error stopping TrayIconManager.")

        self._window.allow_close()
        self._window.close()
        self._qt_app.quit()

    def _notify_safe(self, title: str, message: str) -> None:
        if not self._shutting_down:
            self._bridge.notify_requested.emit(title, message)

    def _notify_on_ui_thread(self, title: str, message: str) -> None:
        self._tray.notify(title, message)

    def _push_ui_state(self) -> None:
        with self._state_lock:
            shortcuts = list(self._shortcuts)
            settings = self._settings
            conflicts = dict(self._conflicts)
            history = list(self._history)
            can_undo = bool(self._last_move_items)

        self._window.set_state(
            shortcuts=shortcuts,
            settings=settings,
            conflicts=conflicts,
            paused=self._hotkey_manager.is_paused,
            history=history,
            can_undo_move=can_undo,
        )
        self._tray.refresh_menu()

    def _record_activity(
        self,
        hotkey: str,
        action_label: str,
        summary: str,
        success: bool,
    ) -> None:
        entry = ActivityEntry.create(
            hotkey=hotkey,
            action_label=action_label,
            summary=summary,
            success=success,
        )
        with self._state_lock:
            self._history.appendleft(entry)
        self._bridge.ui_state_dirty.emit()

    def _save_shortcut(self, shortcut: Shortcut) -> None:
        with self._state_lock:
            updated = False
            for idx, existing in enumerate(self._shortcuts):
                if existing.id == shortcut.id:
                    self._shortcuts[idx] = shortcut
                    updated = True
                    break
            if not updated:
                self._shortcuts.append(shortcut)
            snapshot = list(self._shortcuts)
            settings_copy = self._settings

        if not self._persist_state(snapshot, settings_copy):
            return
        self._sync_hotkeys(notify_conflicts=True)

    def _delete_shortcut(self, shortcut_id: str) -> None:
        with self._state_lock:
            self._shortcuts = [s for s in self._shortcuts if s.id != shortcut_id]
            snapshot = list(self._shortcuts)
            settings_copy = self._settings

        if not self._persist_state(snapshot, settings_copy):
            return
        self._sync_hotkeys(notify_conflicts=False)

    def _toggle_shortcut_action(self, shortcut_id: str) -> None:
        with self._state_lock:
            for shortcut in self._shortcuts:
                if shortcut.id == shortcut_id and shortcut.action.is_file_action:
                    shortcut.action = shortcut.action.toggled()
                    break
            snapshot = list(self._shortcuts)
            settings_copy = self._settings

        if not self._persist_state(snapshot, settings_copy):
            return
        self._push_ui_state()

    def _toggle_shortcut_enabled(self, shortcut_id: str, enabled: bool) -> None:
        with self._state_lock:
            for shortcut in self._shortcuts:
                if shortcut.id == shortcut_id:
                    shortcut.enabled = enabled
                    break
            snapshot = list(self._shortcuts)
            settings_copy = self._settings

        if not self._persist_state(snapshot, settings_copy):
            return
        self._sync_hotkeys(notify_conflicts=enabled)

    def _toggle_shortcut_confirm(self, shortcut_id: str, enabled: bool) -> None:
        with self._state_lock:
            for shortcut in self._shortcuts:
                if shortcut.id == shortcut_id:
                    shortcut.require_confirmation = enabled
                    break
            snapshot = list(self._shortcuts)
            settings_copy = self._settings

        self._persist_state(snapshot, settings_copy)

    def _toggle_global_confirm(self, enabled: bool) -> None:
        with self._state_lock:
            self._settings.confirm_all_actions = enabled
            snapshot = list(self._shortcuts)
            settings_copy = self._settings

        if not self._persist_state(snapshot, settings_copy):
            return
        self._push_ui_state()

    def _is_always_admin_enabled(self) -> bool:
        with self._state_lock:
            return self._settings.always_run_as_admin

    def _toggle_always_admin(self, enabled: bool) -> None:
        """Toggle 'always run as administrator' directly from the sidebar or tray."""
        if enabled:
            if is_running_as_admin():
                with self._state_lock:
                    self._settings.always_run_as_admin = True
                    run_on_startup = self._settings.run_on_startup
                    snapshot = list(self._shortcuts)
                    settings_copy = self._settings
                if run_on_startup:
                    set_startup_enabled(True, elevated=True)
                if not self._persist_state(snapshot, settings_copy):
                    return
                self._push_ui_state()
                self._tray.notify(
                    APP_NAME,
                    "Opción 'Siempre como Administrador' activada.",
                )
            else:
                self._enable_admin_and_restart()
            return

        with self._state_lock:
            self._settings.always_run_as_admin = False
            run_on_startup = self._settings.run_on_startup
            snapshot = list(self._shortcuts)
            settings_copy = self._settings

        if run_on_startup:
            set_startup_enabled(True, elevated=False)
        if not self._persist_state(snapshot, settings_copy):
            return
        self._push_ui_state()
        if is_running_as_admin():
            self._tray.notify(
                APP_NAME,
                "Opción 'Siempre como Administrador' desactivada (aplicará en el próximo inicio).",
            )

    def _quick_theme_switch(self, mode: ThemeMode) -> None:
        with self._state_lock:
            self._settings.theme = mode
            snapshot = list(self._shortcuts)
            settings_copy = self._settings

        self._persist_state(snapshot, settings_copy)
        self._push_ui_state()

    def _accept_terms(self, timestamp_iso: str) -> None:
        with self._state_lock:
            self._settings.terms_accepted = True
            self._settings.terms_accepted_at = timestamp_iso
            snapshot = list(self._shortcuts)
            settings_copy = self._settings

        self._persist_state(snapshot, settings_copy)
        self._push_ui_state()

    def _apply_settings(self, updated: AppSettings) -> tuple[bool, str]:
        startup_ok, startup_msg = set_startup_enabled(
            updated.run_on_startup,
            elevated=updated.always_run_as_admin,
        )
        if not startup_ok:
            updated.run_on_startup = is_startup_enabled()

        with self._state_lock:
            self._settings = updated
            snapshot = list(self._shortcuts)

        saved = self._persist_state(snapshot, updated)
        self._push_ui_state()

        if updated.always_run_as_admin and not is_running_as_admin():
            self._bridge.restart_admin_requested.emit()

        if not startup_ok:
            return False, startup_msg
        if not saved:
            return False, "No se pudo guardar la configuración en disco."
        return True, "Configuración guardada correctamente."

    def _export_config(self, file_path: str) -> tuple[bool, str]:
        with self._state_lock:
            snapshot = list(self._shortcuts)
            settings_copy = self._settings
        try:
            self._storage.export_to(Path(file_path), snapshot, settings_copy)
            return True, f"Se exportaron {len(snapshot)} atajos a:\n{file_path}"
        except OSError as exc:
            logger.error("Failed exporting profile: %s", exc)
            return False, f"No se pudo exportar el archivo:\n{exc}"

    def _import_config(self, file_path: str) -> tuple[bool, str]:
        try:
            imported_shortcuts, imported_settings = self._storage.import_from(Path(file_path))
        except (OSError, ValueError) as exc:
            logger.error("Failed importing profile: %s", exc)
            return False, f"No se pudo importar el perfil:\n{exc}"

        imported_settings.run_on_startup = is_startup_enabled()
        with self._state_lock:
            self._shortcuts = imported_shortcuts
            self._settings = imported_settings
            snapshot = list(self._shortcuts)

        if not self._persist_state(snapshot, imported_settings):
            return False, "No se pudo guardar la configuración importada."

        self._sync_hotkeys(notify_conflicts=True)
        return True, f"Se importaron {len(imported_shortcuts)} atajos correctamente."

    def _open_folder(self, folder_path: str) -> None:
        result = open_path_in_explorer(folder_path)
        if not result.success:
            self._window.show_warning(result.title, result.message)

    def _open_logs_folder(self) -> None:
        logs_dir = get_log_file_path().parent
        result = open_path_in_explorer(logs_dir)
        if not result.success:
            self._window.show_warning(result.title, result.message)

    def _restart_as_admin(self) -> bool:
        if is_running_as_admin():
            return True
        # Release the single-instance mutex before spawning the elevated instance so it
        # does not detect a duplicate process; re-acquire if UAC is cancelled.
        if callable(self._on_release_mutex):
            self._on_release_mutex()
        result = relaunch_as_administrator()
        if result.success:
            self.shutdown()
            return True
        if callable(self._on_reacquire_mutex):
            self._on_reacquire_mutex()
        self._window.show_warning(result.title, result.message)
        return False

    def _test_program(self, shortcut: Shortcut) -> None:
        def _worker() -> None:
            result = launch_program(shortcut.destination, shortcut.arguments)
            self._notify_safe(result.title, result.message)
            self._record_activity(
                hotkey=shortcut.hotkey,
                action_label=shortcut.action.display_label,
                summary=result.message,
                success=result.success,
            )

        threading.Thread(target=_worker, name="TestProgramWorker", daemon=True).start()

    def _undo_last_move(self) -> None:
        with self._state_lock:
            items = list(self._last_move_items)
            self._last_move_items.clear()

        if not items:
            return
        self._push_ui_state()

        def _worker() -> None:
            report = undo_move_batch(items)
            title, message = report.format_notification()
            self._notify_safe(f"Deshacer — {title}", message)
            self._record_activity(
                hotkey="Undo",
                action_label="Deshacer movimiento",
                summary=message,
                success=not report.has_errors,
            )

        threading.Thread(target=_worker, name="UndoMoveWorker", daemon=True).start()

    def _clear_history(self) -> None:
        with self._state_lock:
            self._history.clear()
        self._push_ui_state()

    def _toggle_pause(self) -> None:
        next_paused = not self._hotkey_manager.is_paused
        conflicts = self._hotkey_manager.set_paused(next_paused)
        with self._state_lock:
            self._conflicts = conflicts

        self._push_ui_state()
        self._tray.refresh_menu()

        if next_paused:
            self._tray.notify(APP_NAME, "Atajos globales pausados.")
        elif conflicts:
            first_conflict = next(iter(conflicts.values()))
            self._tray.notify("Conflicto al reanudar atajos", first_conflict)
        else:
            self._tray.notify(APP_NAME, "Atajos globales reanudados.")

    def _minimize_to_tray(self) -> None:
        if not self._tray_hint_shown:
            self._tray_hint_shown = True
            self._tray.notify(
                APP_NAME,
                "La aplicación sigue activa en la bandeja del sistema.",
            )

    def _persist_state(self, snapshot: list[Shortcut], settings: AppSettings) -> bool:
        try:
            self._storage.save(snapshot, settings)
            return True
        except OSError as exc:
            logger.error("Failed to save configuration: %s", exc)
            self._window.show_warning(
                "Error al guardar configuración",
                f"No se pudo guardar shortcuts_config.json:\n{exc}",
            )
            return False

    def _sync_hotkeys(self, notify_conflicts: bool) -> None:
        with self._state_lock:
            snapshot = list(self._shortcuts)

        conflicts = self._hotkey_manager.sync_shortcuts(snapshot)
        with self._state_lock:
            self._conflicts = conflicts

        self._push_ui_state()

        if notify_conflicts and conflicts:
            messages = "\n".join(f"• {msg}" for msg in conflicts.values())
            self._window.show_warning(
                "Conflicto de atajos globales",
                (
                    "Uno o más atajos no pudieron registrarse porque están "
                    f"reservados por Windows u otra aplicación:\n\n{messages}"
                ),
            )

    def _prompt_confirmation_on_ui_thread(
        self,
        title: str,
        action_label: str,
        detail_message: str,
        payload: dict[str, object],
    ) -> None:
        event: threading.Event = payload["event"]  # type: ignore[assignment]
        try:
            payload["confirmed"] = self._window.ask_action_confirmation(
                title=title,
                action_label=action_label,
                detail_message=detail_message,
            )
        finally:
            event.set()

    def _request_confirmation_sync(
        self,
        title: str,
        action_label: str,
        detail_message: str,
    ) -> bool:
        if self._shutting_down:
            return False
        with self._confirm_lock:
            done_event = threading.Event()
            payload: dict[str, object] = {"event": done_event, "confirmed": False}
            self._bridge.confirm_requested.emit(title, action_label, detail_message, payload)
            done_event.wait()
            return bool(payload["confirmed"])

    def _pick_folder_on_ui_thread(
        self,
        title: str,
        initial_dir: str,
        payload: dict[str, object],
    ) -> None:
        event: threading.Event = payload["event"]  # type: ignore[assignment]
        try:
            payload["folder"] = self._window.pick_destination_folder(title, initial_dir)
        finally:
            event.set()

    def _request_destination_folder_sync(self, title: str, initial_dir: str = "") -> str | None:
        if self._shutting_down:
            return None
        with self._confirm_lock:
            done_event = threading.Event()
            payload: dict[str, object] = {"event": done_event, "folder": None}
            self._bridge.pick_folder_requested.emit(title, initial_dir, payload)
            done_event.wait()
            folder = payload.get("folder")
            return str(folder) if folder else None

    def _prompt_create_folder_on_ui_thread(
        self,
        parent_dir: str,
        payload: dict[str, object],
    ) -> None:
        event: threading.Event = payload["event"]  # type: ignore[assignment]
        try:
            payload["result"] = self._window.prompt_create_folder(parent_dir)
        finally:
            event.set()

    def _request_create_folder_name_sync(self, parent_dir: str) -> tuple[str, bool] | None:
        if self._shutting_down:
            return None
        with self._confirm_lock:
            done_event = threading.Event()
            payload: dict[str, object] = {"event": done_event, "result": None}
            self._bridge.create_folder_requested.emit(parent_dir, payload)
            done_event.wait()
            res = payload.get("result")
            if isinstance(res, tuple) and len(res) == 2:
                return str(res[0]), bool(res[1])
            return None

    def _open_progress_on_ui_thread(self, transfer_id: str, spec: dict[str, object]) -> None:
        dialog = self._window.create_transfer_progress_dialog(
            action=spec["action"],  # type: ignore[arg-type]
            source_summary=str(spec["source_summary"]),
            destination=str(spec["destination"]),
            item_count=int(spec["item_count"]),  # type: ignore[arg-type]
            cancel_event=spec["cancel_event"],  # type: ignore[arg-type]
        )
        dialog.finished.connect(
            lambda _code, tid=transfer_id: self._progress_dialogs.pop(tid, None)
        )
        self._progress_dialogs[transfer_id] = dialog

    def _update_progress_on_ui_thread(self, transfer_id: str, progress: TransferProgress) -> None:
        dialog = self._progress_dialogs.get(transfer_id)
        if dialog is not None:
            dialog.update_progress(progress)

    def _finish_progress_on_ui_thread(self, transfer_id: str, report: TransferReport) -> None:
        dialog = self._progress_dialogs.get(transfer_id)
        if dialog is not None:
            dialog.mark_finished(report)

    def _handle_hotkey_trigger(self, shortcut_id: str) -> None:
        with self._state_lock:
            target = next((s for s in self._shortcuts if s.id == shortcut_id), None)
            if target is None or not target.enabled:
                return
            shortcut_copy = Shortcut(
                id=target.id,
                hotkey=target.hotkey,
                action=target.action,
                destination=target.destination,
                arguments=target.arguments,
                require_confirmation=target.require_confirmation,
                enabled=target.enabled,
                ask_destination=target.ask_destination,
            )
            settings_copy = AppSettings(
                theme=self._settings.theme,
                run_on_startup=self._settings.run_on_startup,
                confirm_all_actions=self._settings.confirm_all_actions,
                confirm_power_actions=self._settings.confirm_power_actions,
                universal_explorer_support=self._settings.universal_explorer_support,
                always_run_as_admin=self._settings.always_run_as_admin,
                terms_accepted=self._settings.terms_accepted,
                terms_accepted_at=self._settings.terms_accepted_at,
            )

        fg_info = (
            get_foreground_window_info()
            if shortcut_copy.action is ActionType.CLOSE_WINDOW
            else None
        )

        worker = threading.Thread(
            target=self._run_action_worker,
            args=(shortcut_copy, settings_copy, fg_info),
            name=f"ShortcutWorker-{shortcut_copy.id[:6]}",
            daemon=True,
        )
        worker.start()

    def _run_action_worker(
        self,
        shortcut: Shortcut,
        settings: AppSettings,
        foreground_info: tuple[int, str, str] | None,
    ) -> None:
        if shortcut.action.is_file_action:
            self._run_file_transfer_worker(shortcut, settings)
            return
        if shortcut.action is ActionType.CREATE_FOLDER:
            self._run_create_folder_worker(shortcut, settings)
            return
        self._run_system_action_worker(shortcut, settings, foreground_info)

    def _run_create_folder_worker(self, shortcut: Shortcut, settings: AppSettings) -> None:
        default_dir = shortcut.destination.strip()

        if shortcut.ask_destination:
            picked = self._request_destination_folder_sync(
                title="Crear carpeta — Seleccionar ubicación",
                initial_dir=default_dir,
            )
            if not picked:
                logger.info("User cancelled folder location picker for %s.", shortcut.hotkey)
                return
            parent_dir = picked
        else:
            parent_dir = default_dir
            if not parent_dir or not Path(parent_dir).is_dir():
                msg = (
                    f"La carpeta base no existe o no está disponible: {parent_dir}"
                    if parent_dir
                    else "No hay ninguna carpeta base configurada para crear el directorio."
                )
                self._notify_safe("Error al crear carpeta", msg)
                self._record_activity(shortcut.hotkey, shortcut.action.display_label, msg, False)
                return

        prompt_result = self._request_create_folder_name_sync(parent_dir)
        if prompt_result is None:
            logger.info("User cancelled new folder name prompt for %s.", shortcut.hotkey)
            return

        folder_name, open_after = prompt_result
        if shortcut.should_confirm(settings):
            try:
                preview_target = Path(parent_dir).joinpath(*validate_folder_name(folder_name))
            except ValueError:
                preview_target = Path(parent_dir) / folder_name
            confirmed = self._request_confirmation_sync(
                title="Confirmar creación de carpeta",
                action_label=shortcut.action.display_label,
                detail_message=f"¿Deseas crear la carpeta:\n{preview_target}?",
            )
            if not confirmed:
                logger.info("User cancelled confirmed folder creation for %s.", shortcut.hotkey)
                return

        try:
            created = create_directory(parent_dir, folder_name)
        except (DestinationUnavailableError, FileExistsError, ValueError) as exc:
            msg = str(exc)
            self._notify_safe("No se pudo crear la carpeta", msg)
            self._record_activity(shortcut.hotkey, shortcut.action.display_label, msg, False)
            return
        except PermissionError as exc:
            logger.error("Permission denied creating folder in %s: %s", parent_dir, exc)
            msg = f"Sin permisos para crear carpetas en '{parent_dir}'."
            self._notify_safe("Permiso denegado", msg)
            self._record_activity(shortcut.hotkey, shortcut.action.display_label, msg, False)
            return
        except OSError as exc:
            logger.error("OS error creating folder in %s: %s", parent_dir, exc)
            msg = f"No se pudo crear la carpeta: {exc.strerror or exc}"
            self._notify_safe("Error al crear carpeta", msg)
            self._record_activity(shortcut.hotkey, shortcut.action.display_label, msg, False)
            return

        summary = f"Carpeta creada: {created}"
        self._notify_safe("Carpeta creada", summary)
        self._record_activity(shortcut.hotkey, shortcut.action.display_label, summary, True)
        if open_after:
            open_path_in_explorer(created)

    def _run_file_transfer_worker(self, shortcut: Shortcut, settings: AppSettings) -> None:
        try:
            selected_paths = self._explorer_bridge.get_active_selection(
                allow_universal_fallback=settings.universal_explorer_support,
            )
        except ExplorerBridgeError as exc:
            logger.error("ExplorerBridgeError on hotkey %s: %s", shortcut.hotkey, exc)
            if isinstance(exc, ElevationMismatchError) and self._offer_admin_restart():
                return
            self._notify_safe("Error del Explorador", str(exc))
            self._record_activity(shortcut.hotkey, shortcut.action.display_label, str(exc), False)
            return

        if selected_paths is None:
            logger.debug(
                "Ignored file hotkey %s because foreground window is not a file explorer.",
                shortcut.hotkey,
            )
            return

        if not selected_paths:
            self._notify_safe(
                APP_NAME,
                "No hay archivos o carpetas seleccionados en el explorador activo.",
            )
            return

        target_destination = shortcut.destination
        if shortcut.ask_destination:
            action_verb = "Mover" if shortcut.action is ActionType.MOVE else "Copiar"
            count = len(selected_paths)
            noun = "elemento" if count == 1 else "elementos"
            picked = self._request_destination_folder_sync(
                title=f"{action_verb} {count} {noun} — Seleccionar carpeta destino",
                initial_dir=shortcut.destination,
            )
            if not picked:
                logger.info("User cancelled dynamic destination picker for %s.", shortcut.hotkey)
                return
            target_destination = picked

        if shortcut.should_confirm(settings):
            count = len(selected_paths)
            noun = "elemento" if count == 1 else "elementos"
            verb = shortcut.action.display_label.lower()
            confirmed = self._request_confirmation_sync(
                title="Confirmar operación de archivos",
                action_label=shortcut.action.display_label,
                detail_message=(
                    f"¿Deseas {verb} {count} {noun} seleccionados hacia:\n"
                    f"{target_destination}?"
                ),
            )
            if not confirmed:
                logger.info("User cancelled confirmed file transfer for %s.", shortcut.hotkey)
                return

        transfer_id = uuid4().hex
        cancel_event = threading.Event()
        source_parent = str(Path(selected_paths[0]).parent)
        self._bridge.progress_open_requested.emit(
            transfer_id,
            {
                "action": shortcut.action,
                "source_summary": source_parent,
                "destination": target_destination,
                "item_count": len(selected_paths),
                "cancel_event": cancel_event,
            },
        )

        def _on_progress(progress: TransferProgress) -> None:
            if not self._shutting_down:
                self._bridge.progress_update_requested.emit(transfer_id, progress)

        try:
            report = execute_transfer(
                sources=selected_paths,
                destination=target_destination,
                action=shortcut.action,
                progress_callback=_on_progress,
                cancel_event=cancel_event,
            )
            self._bridge.progress_finish_requested.emit(transfer_id, report)

            if shortcut.action is ActionType.MOVE and report.succeeded:
                with self._state_lock:
                    self._last_move_items = list(report.succeeded)

            title, message = report.format_notification()
            self._notify_safe(title, message)
            self._record_activity(
                hotkey=shortcut.hotkey,
                action_label=shortcut.action.display_label,
                summary=message,
                success=not report.has_errors and not report.cancelled,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unexpected error during file transfer worker.")
            err_msg = f"No se pudo completar la operación: {exc}"
            self._notify_safe("Error inesperado", err_msg)
            self._record_activity(shortcut.hotkey, shortcut.action.display_label, err_msg, False)

    def _run_system_action_worker(
        self,
        shortcut: Shortcut,
        settings: AppSettings,
        foreground_info: tuple[int, str, str] | None,
    ) -> None:
        target_hwnd: int | None = None
        target_title = ""
        target_class = ""
        if foreground_info is not None:
            target_hwnd, target_title, target_class = foreground_info

        if shortcut.should_confirm(settings):
            detail = self._build_system_confirmation_detail(shortcut, target_title)
            confirmed = self._request_confirmation_sync(
                title=f"Confirmar: {shortcut.action.display_label}",
                action_label=shortcut.action.display_label,
                detail_message=detail,
            )
            if not confirmed:
                logger.info("User cancelled confirmed system shortcut %s.", shortcut.hotkey)
                return

        try:
            result = execute_system_shortcut(
                shortcut=shortcut,
                target_hwnd=target_hwnd,
                target_window_title=target_title,
                target_window_class=target_class,
            )
            self._notify_safe(result.title, result.message)
            self._record_activity(
                hotkey=shortcut.hotkey,
                action_label=shortcut.action.display_label,
                summary=result.message,
                success=result.success,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unexpected error executing system shortcut.")
            err_msg = f"No se pudo ejecutar '{shortcut.action.display_label}': {exc}"
            self._notify_safe("Error inesperado", err_msg)
            self._record_activity(shortcut.hotkey, shortcut.action.display_label, err_msg, False)

    @staticmethod
    def _build_system_confirmation_detail(shortcut: Shortcut, window_title: str) -> str:
        if shortcut.action is ActionType.RUN_PROGRAM:
            return f"¿Deseas ejecutar el siguiente programa?\n{shortcut.summary_target()}"
        if shortcut.action is ActionType.CLOSE_WINDOW:
            label = window_title or "la ventana activa actual"
            return (
                f"¿Deseas cerrar '{label}'?\n"
                "Asegúrate de haber guardado cualquier cambio pendiente."
            )
        if shortcut.action is ActionType.SYSTEM_SHUTDOWN:
            return "El equipo se apagará inmediatamente. ¿Deseas continuar?"
        if shortcut.action is ActionType.SYSTEM_RESTART:
            return "El equipo se reiniciará inmediatamente. ¿Deseas continuar?"
        if shortcut.action is ActionType.SYSTEM_SLEEP:
            return "El equipo entrará en modo suspensión ahora. ¿Deseas continuar?"
        if shortcut.action is ActionType.SYSTEM_LOCK:
            return "¿Deseas bloquear la sesión de Windows ahora?"
        return shortcut.action.description


def main() -> int:
    """Application entry point."""
    setup_logging()
    _configure_windows_shell()

    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName(APP_NAME)
    qt_app.setQuitOnLastWindowClosed(False)
    qt_app.setWindowIcon(load_tray_qicon())

    mutex_handle = _acquire_single_instance_mutex()
    if mutex_handle is None:
        QMessageBox.information(
            None,
            APP_NAME,
            (
                f"{APP_NAME} ya se está ejecutando.\n"
                "Busca su ícono en la bandeja del sistema (System Tray)."
            ),
        )
        return 0

    mutex_box: list[int | None] = [mutex_handle]

    def _release_active_mutex() -> None:
        if mutex_box[0] is not None:
            _release_mutex(mutex_box[0])
            mutex_box[0] = None

    def _reacquire_active_mutex() -> None:
        if mutex_box[0] is None:
            mutex_box[0] = _acquire_single_instance_mutex()

    try:
        app = QuickMoveApplication(
            qt_app,
            on_release_mutex=_release_active_mutex,
            on_reacquire_mutex=_reacquire_active_mutex,
        )
        return app.run()
    except Exception:  # noqa: BLE001
        logger.exception("Fatal unhandled exception in QuickMoveApplication.")
        return 1
    finally:
        _release_active_mutex()


if __name__ == "__main__":
    sys.exit(main())

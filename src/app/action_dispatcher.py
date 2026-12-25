"""Feature action worker dispatcher delegating hotkeys to Mover, Copiar, Carpetas, Programas, Sistema, and Syncer."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from src.config.models import ActionType, AppSettings, Shortcut
from src.features.carpetas import create_directory, validate_folder_name
from src.features.copiar import (
    ConflictDecision,
    ConflictInfo,
    DestinationUnavailableError,
    FileLockAction,
    FileLockInfo,
    TransferItemResult,
    TransferProgress,
    TransferReport,
    execute_transfer,
)
from src.features.sistema import execute_system_shortcut, open_path_in_explorer
from src.shared.win32_explorer import (
    ElevationMismatchError,
    ExplorerBridge,
    ExplorerBridgeError,
)
from src.ui.tray_icon import APP_NAME
from src.utils.logger import get_logger

logger = get_logger("app.action_dispatcher")


class ActionHostProtocol(Protocol):
    """Minimal host contract required by ``ActionDispatcher`` for UI prompts and activity logs."""

    @property
    def is_shutting_down(self) -> bool: ...
    def notify_safe(self, title: str, message: str) -> None: ...
    def record_activity(self, hotkey: str, action_label: str, summary: str, success: bool) -> None: ...
    def request_confirmation_sync(self, title: str, action_label: str, detail_message: str) -> bool: ...
    def request_conflict_decision_sync(self, conflict: ConflictInfo) -> ConflictDecision: ...
    def request_file_lock_decision_sync(self, lock_info: FileLockInfo) -> FileLockAction: ...
    def request_destination_folder_sync(self, title: str, initial_dir: str = "") -> str | None: ...
    def request_create_folder_name_sync(self, parent_dir: str) -> tuple[str, bool] | None: ...
    def offer_admin_restart(self) -> bool: ...
    def emit_syncer_request(self, hotkey: str) -> None: ...
    def open_transfer_progress(self, transfer_id: str, spec: dict[str, object]) -> None: ...
    def update_transfer_progress(self, transfer_id: str, progress: TransferProgress) -> None: ...
    def finish_transfer_progress(self, transfer_id: str, report: TransferReport) -> None: ...
    def record_last_move_items(self, items: list[TransferItemResult]) -> None: ...


def build_system_confirmation_detail(shortcut: Shortcut, window_title: str) -> str:
    """Build a clear Spanish confirmation prompt message for system/program shortcuts."""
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


class ActionDispatcher:
    """Executes triggered hotkey shortcuts on worker threads via dedicated feature services."""

    def __init__(self, host: ActionHostProtocol, explorer_bridge: ExplorerBridge) -> None:
        self._host = host
        self._explorer_bridge = explorer_bridge

    def dispatch(
        self,
        shortcut: Shortcut,
        settings: AppSettings,
        foreground_info: tuple[int, str, str] | None,
    ) -> None:
        """Route ``shortcut`` to its corresponding vertical-slice feature worker."""
        if shortcut.action.is_file_action:
            self.run_file_transfer(shortcut, settings)
            return
        if shortcut.action is ActionType.CREATE_FOLDER:
            self.run_create_folder(shortcut, settings)
            return
        if shortcut.action is ActionType.SYNC_FOLDERS:
            if not self._host.is_shutting_down:
                self._host.emit_syncer_request(shortcut.hotkey)
            return
        self.run_system_action(shortcut, settings, foreground_info)

    def run_create_folder(self, shortcut: Shortcut, settings: AppSettings) -> None:
        """Execute a ``CREATE_FOLDER`` shortcut via ``features.carpetas``."""
        default_dir = shortcut.destination.strip()

        if shortcut.ask_destination:
            picked = self._host.request_destination_folder_sync(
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
                self._host.notify_safe("Error al crear carpeta", msg)
                self._host.record_activity(shortcut.hotkey, shortcut.action.display_label, msg, False)
                return

        prompt_result = self._host.request_create_folder_name_sync(parent_dir)
        if prompt_result is None:
            logger.info("User cancelled new folder name prompt for %s.", shortcut.hotkey)
            return

        folder_name, open_after = prompt_result
        if shortcut.should_confirm(settings):
            try:
                preview_target = Path(parent_dir).joinpath(*validate_folder_name(folder_name))
            except ValueError:
                preview_target = Path(parent_dir) / folder_name
            confirmed = self._host.request_confirmation_sync(
                title="Confirmar creación de carpeta",
                action_label=shortcut.action.display_label,
                detail_message=f"¿Deseas crear la carpeta:\n{preview_target}?",
            )
            if not confirmed:
                return

        try:
            created = create_directory(parent_dir, folder_name)
        except (DestinationUnavailableError, FileExistsError, ValueError) as exc:
            msg = str(exc)
            self._host.notify_safe("No se pudo crear la carpeta", msg)
            self._host.record_activity(shortcut.hotkey, shortcut.action.display_label, msg, False)
            return
        except PermissionError as exc:
            logger.error("Permission denied creating folder in %s: %s", parent_dir, exc)
            msg = f"Sin permisos para crear carpetas en '{parent_dir}'."
            self._host.notify_safe("Permiso denegado", msg)
            self._host.record_activity(shortcut.hotkey, shortcut.action.display_label, msg, False)
            return
        except OSError as exc:
            logger.error("OS error creating folder in %s: %s", parent_dir, exc)
            msg = f"No se pudo crear la carpeta: {exc.strerror or exc}"
            self._host.notify_safe("Error al crear carpeta", msg)
            self._host.record_activity(shortcut.hotkey, shortcut.action.display_label, msg, False)
            return

        summary = f"Carpeta creada: {created}"
        self._host.notify_safe("Carpeta creada", summary)
        self._host.record_activity(shortcut.hotkey, shortcut.action.display_label, summary, True)
        if open_after:
            open_path_in_explorer(created)

    def run_file_transfer(self, shortcut: Shortcut, settings: AppSettings) -> None:
        """Execute a ``MOVE`` or ``COPY`` shortcut via ``features.mover`` / ``features.copiar``."""
        try:
            selected_paths = self._explorer_bridge.get_active_selection(
                allow_universal_fallback=settings.universal_explorer_support,
            )
        except ExplorerBridgeError as exc:
            logger.error("ExplorerBridgeError on hotkey %s: %s", shortcut.hotkey, exc)
            if isinstance(exc, ElevationMismatchError) and self._host.offer_admin_restart():
                return
            self._host.notify_safe("Error del Explorador", str(exc))
            self._host.record_activity(shortcut.hotkey, shortcut.action.display_label, str(exc), False)
            return

        if selected_paths is None:
            logger.info(
                "Ignored file hotkey %s: foreground window is not a recognized file explorer.",
                shortcut.hotkey,
            )
            return

        if not selected_paths:
            logger.info(
                "File hotkey %s triggered on active explorer, but no items were reported selected.",
                shortcut.hotkey,
            )
            self._host.notify_safe(
                APP_NAME,
                "No hay archivos o carpetas seleccionados en el explorador activo.",
            )
            return

        target_destination = shortcut.destination
        if shortcut.ask_destination:
            action_verb = "Mover" if shortcut.action is ActionType.MOVE else "Copiar"
            count = len(selected_paths)
            noun = "elemento" if count == 1 else "elementos"
            picked = self._host.request_destination_folder_sync(
                title=f"{action_verb} {count} {noun} — Seleccionar carpeta destino",
                initial_dir=shortcut.destination,
            )
            if not picked:
                return
            target_destination = picked

        if shortcut.should_confirm(settings):
            count = len(selected_paths)
            noun = "elemento" if count == 1 else "elementos"
            verb = shortcut.action.display_label.lower()
            confirmed = self._host.request_confirmation_sync(
                title="Confirmar operación de archivos",
                action_label=shortcut.action.display_label,
                detail_message=(
                    f"¿Deseas {verb} {count} {noun} seleccionados hacia:\n"
                    f"{target_destination}?"
                ),
            )
            if not confirmed:
                return

        transfer_id = uuid4().hex
        cancel_event = threading.Event()
        source_parent = str(Path(selected_paths[0]).parent)
        progress_opened = False
        progress_spec: dict[str, object] = {
            "action": shortcut.action,
            "source_summary": source_parent,
            "destination": target_destination,
            "item_count": len(selected_paths),
            "cancel_event": cancel_event,
        }

        def _ensure_progress_opened() -> None:
            nonlocal progress_opened
            if not progress_opened and not self._host.is_shutting_down:
                progress_opened = True
                self._host.open_transfer_progress(transfer_id, progress_spec)

        def _on_progress(progress: TransferProgress) -> None:
            if self._host.is_shutting_down:
                return
            # Defer opening progress window until actual transfer starts so conflict prompts stay uncluttered
            if progress.phase == "transferring" or progress_opened:
                _ensure_progress_opened()
                self._host.update_transfer_progress(transfer_id, progress)

        conflict_resolver = self._host.request_conflict_decision_sync
        lock_resolver = self._host.request_file_lock_decision_sync

        try:
            report = execute_transfer(
                sources=selected_paths,
                destination=target_destination,
                action=shortcut.action,
                progress_callback=_on_progress,
                cancel_event=cancel_event,
                conflict_resolver=conflict_resolver,
                lock_resolver=lock_resolver,
            )
            if progress_opened:
                self._host.finish_transfer_progress(transfer_id, report)

            if shortcut.action is ActionType.MOVE and report.succeeded:
                self._host.record_last_move_items(list(report.succeeded))

            title, message = report.format_notification()
            self._host.notify_safe(title, message)
            self._host.record_activity(
                hotkey=shortcut.hotkey,
                action_label=shortcut.action.display_label,
                summary=message,
                success=not report.has_errors and not report.cancelled,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unexpected error during file transfer worker.")
            err_msg = f"No se pudo completar la operación: {exc}"
            self._host.notify_safe("Error inesperado", err_msg)
            self._host.record_activity(shortcut.hotkey, shortcut.action.display_label, err_msg, False)

    def run_system_action(
        self,
        shortcut: Shortcut,
        settings: AppSettings,
        foreground_info: tuple[int, str, str] | None,
    ) -> None:
        """Execute a Programas or Sistema shortcut via ``features.sistema``."""
        target_hwnd: int | None = None
        target_title = ""
        target_class = ""
        if foreground_info is not None:
            target_hwnd, target_title, target_class = foreground_info

        if shortcut.should_confirm(settings):
            detail = build_system_confirmation_detail(shortcut, target_title)
            confirmed = self._host.request_confirmation_sync(
                title=f"Confirmar: {shortcut.action.display_label}",
                action_label=shortcut.action.display_label,
                detail_message=detail,
            )
            if not confirmed:
                return

        try:
            result = execute_system_shortcut(
                shortcut=shortcut,
                target_hwnd=target_hwnd,
                target_window_title=target_title,
                target_window_class=target_class,
            )
            self._host.notify_safe(result.title, result.message)
            self._host.record_activity(
                hotkey=shortcut.hotkey,
                action_label=shortcut.action.display_label,
                summary=result.message,
                success=result.success,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unexpected error executing system shortcut.")
            err_msg = f"No se pudo ejecutar '{shortcut.action.display_label}': {exc}"
            self._host.notify_safe("Error inesperado", err_msg)
            self._host.record_activity(shortcut.hotkey, shortcut.action.display_label, err_msg, False)

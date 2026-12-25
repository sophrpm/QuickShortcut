"""Domain data models for shortcuts, actions, activity entries, and app settings."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import os
from typing import Any
from uuid import uuid4

_DEFAULT_SYNC_PARALLEL_OPS = min(8, max(2, os.cpu_count() or 4))


class ThemeMode(str, Enum):
    """Supported visual themes for the desktop interface."""

    SYSTEM = "system"
    DARK = "dark"
    LIGHT = "light"

    @property
    def display_label(self) -> str:
        """Return the Spanish user-facing label for the theme."""
        labels = {
            ThemeMode.SYSTEM: "Sistema (Windows)",
            ThemeMode.DARK: "Oscuro",
            ThemeMode.LIGHT: "Claro",
        }
        return labels[self]


class ActionCategory(str, Enum):
    """Logical grouping used for sidebar navigation and filtering."""

    FILES = "files"
    PROGRAM = "program"
    SYSTEM = "system"

    @property
    def display_label(self) -> str:
        """Return the Spanish label for sidebar/filter categories."""
        labels = {
            ActionCategory.FILES: "Archivos",
            ActionCategory.PROGRAM: "Programas",
            ActionCategory.SYSTEM: "Sistema",
        }
        return labels[self]


class ActionType(str, Enum):
    """Supported operations triggered by a global keyboard shortcut."""

    MOVE = "move"
    COPY = "copy"
    CREATE_FOLDER = "create_folder"
    SYNC_FOLDERS = "sync_folders"
    RUN_PROGRAM = "run_program"
    CLOSE_WINDOW = "close_window"
    SYSTEM_RESTART = "system_restart"
    SYSTEM_SHUTDOWN = "system_shutdown"
    SYSTEM_SLEEP = "system_sleep"
    SYSTEM_LOCK = "system_lock"

    @property
    def category(self) -> ActionCategory:
        """Return the high-level category for this action."""
        if self in (
            ActionType.MOVE,
            ActionType.COPY,
            ActionType.CREATE_FOLDER,
            ActionType.SYNC_FOLDERS,
        ):
            return ActionCategory.FILES
        if self is ActionType.RUN_PROGRAM:
            return ActionCategory.PROGRAM
        return ActionCategory.SYSTEM

    @property
    def is_file_action(self) -> bool:
        """Return True if this action operates on active file explorer selections."""
        return self in (ActionType.MOVE, ActionType.COPY)

    @property
    def supports_folder_target(self) -> bool:
        """Return True if this action targets a directory (fixed or chosen via Explorer)."""
        return self in (ActionType.MOVE, ActionType.COPY, ActionType.CREATE_FOLDER)

    @property
    def is_power_action(self) -> bool:
        """Return True if this action changes Windows power state."""
        return self in (
            ActionType.SYSTEM_RESTART,
            ActionType.SYSTEM_SHUTDOWN,
            ActionType.SYSTEM_SLEEP,
        )

    @property
    def requires_target(self) -> bool:
        """Return True if the action needs a folder or executable path."""
        return self in (
            ActionType.MOVE,
            ActionType.COPY,
            ActionType.CREATE_FOLDER,
            ActionType.RUN_PROGRAM,
        )

    @property
    def default_require_confirmation(self) -> bool:
        """Return recommended confirmation default for newly created shortcuts."""
        return self in (
            ActionType.SYSTEM_RESTART,
            ActionType.SYSTEM_SHUTDOWN,
            ActionType.SYSTEM_SLEEP,
        )

    @property
    def display_label(self) -> str:
        """Return the concise Spanish label for the action."""
        labels = {
            ActionType.MOVE: "Mover",
            ActionType.COPY: "Copiar",
            ActionType.CREATE_FOLDER: "Crear carpeta",
            ActionType.SYNC_FOLDERS: "Syncer",
            ActionType.RUN_PROGRAM: "Ejecutar app",
            ActionType.CLOSE_WINDOW: "Cerrar ventana",
            ActionType.SYSTEM_RESTART: "Reiniciar PC",
            ActionType.SYSTEM_SHUTDOWN: "Apagar PC",
            ActionType.SYSTEM_SLEEP: "Suspender PC",
            ActionType.SYSTEM_LOCK: "Bloquear PC",
        }
        return labels[self]

    @property
    def combo_label(self) -> str:
        """Return a clean, emoji-free Spanish label for the action combo box."""
        labels = {
            ActionType.MOVE: "Mover archivos seleccionados",
            ActionType.COPY: "Copiar archivos seleccionados",
            ActionType.CREATE_FOLDER: "Crear carpeta nueva",
            ActionType.SYNC_FOLDERS: "Sincronizar carpetas (abrir Syncer)",
            ActionType.RUN_PROGRAM: "Ejecutar programa, script o acceso directo",
            ActionType.CLOSE_WINDOW: "Cerrar la ventana activa actual",
            ActionType.SYSTEM_RESTART: "Reiniciar equipo (Windows)",
            ActionType.SYSTEM_SHUTDOWN: "Apagar equipo (Windows)",
            ActionType.SYSTEM_SLEEP: "Suspender equipo (Windows)",
            ActionType.SYSTEM_LOCK: "Bloquear sesión de Windows",
        }
        return labels[self]

    @property
    def description(self) -> str:
        """Return a short Spanish description explaining the command behavior."""
        descriptions = {
            ActionType.MOVE: "Traslada los elementos seleccionados en el explorador activo (Windows Explorer, Everything, Files, etc.) a la carpeta destino.",
            ActionType.COPY: "Crea una copia de los elementos seleccionados en el explorador activo (Windows Explorer, Everything, Files, etc.) sin borrar los originales.",
            ActionType.CREATE_FOLDER: "Crea un directorio nuevo en la carpeta base configurada o abriendo el Explorador de Windows para elegir la ubicación.",
            ActionType.SYNC_FOLDERS: "Abre Syncer para comparar, filtrar y sincronizar (copiar, espejo, bidireccional, personalizado o mover) carpetas incluso entre discos.",
            ActionType.RUN_PROGRAM: "Abre un programa, ejecutable (.exe) o script desde cualquier ventana.",
            ActionType.CLOSE_WINDOW: "Envía una orden segura de cierre (WM_CLOSE) a la ventana activa actual.",
            ActionType.SYSTEM_RESTART: "Reinicia Windows inmediatamente. Guarda tu trabajo antes de ejecutar.",
            ActionType.SYSTEM_SHUTDOWN: "Apaga el equipo inmediatamente. Guarda tu trabajo antes de ejecutar.",
            ActionType.SYSTEM_SLEEP: "Coloca el equipo en modo suspensión de bajo consumo.",
            ActionType.SYSTEM_LOCK: "Bloquea la sesión actual de Windows al instante.",
        }
        return descriptions[self]

    @property
    def past_participle_plural(self) -> str:
        """Return Spanish plural past participle for file transfer notifications."""
        return "movidos" if self is ActionType.MOVE else "copiados"

    @property
    def past_participle_singular(self) -> str:
        """Return Spanish singular past participle for file transfer notifications."""
        return "movido" if self is ActionType.MOVE else "copiado"

    def toggled(self) -> ActionType:
        """Toggle between MOVE and COPY (returns self for non-file actions)."""
        if self is ActionType.MOVE:
            return ActionType.COPY
        if self is ActionType.COPY:
            return ActionType.MOVE
        return self


@dataclass(slots=True)
class AppSettings:
    """User-configurable application preferences persisted alongside shortcuts."""

    theme: ThemeMode = ThemeMode.SYSTEM
    run_on_startup: bool = False
    start_in_tray: bool = False
    confirm_all_actions: bool = False
    confirm_power_actions: bool = True
    universal_explorer_support: bool = True
    always_run_as_admin: bool = False
    sync_send_to_recycle_bin: bool = True
    sync_verify_checksum: bool = False
    sync_parallel_ops: int = _DEFAULT_SYNC_PARALLEL_OPS
    sync_default_exclusions: str = "*.tmp; *.bak; Thumbs.db; desktop.ini; .git; __pycache__"
    terms_accepted: bool = False
    terms_accepted_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize settings to a JSON-compatible dictionary."""
        return {
            "theme": self.theme.value,
            "run_on_startup": self.run_on_startup,
            "start_in_tray": self.start_in_tray,
            "confirm_all_actions": self.confirm_all_actions,
            "confirm_power_actions": self.confirm_power_actions,
            "universal_explorer_support": self.universal_explorer_support,
            "always_run_as_admin": self.always_run_as_admin,
            "sync_send_to_recycle_bin": self.sync_send_to_recycle_bin,
            "sync_verify_checksum": self.sync_verify_checksum,
            "sync_parallel_ops": self.sync_parallel_ops,
            "sync_default_exclusions": self.sync_default_exclusions,
            "terms_accepted": self.terms_accepted,
            "terms_accepted_at": self.terms_accepted_at,
        }

    @classmethod
    def from_dict(cls, data: Any) -> AppSettings:
        """Deserialize settings safely, applying defaults for missing keys."""
        if not isinstance(data, dict):
            return cls()

        raw_theme = str(data.get("theme", ThemeMode.SYSTEM.value)).strip().lower()
        try:
            theme = ThemeMode(raw_theme)
        except ValueError:
            theme = ThemeMode.SYSTEM

        default_excl = "*.tmp; *.bak; Thumbs.db; desktop.ini; .git; __pycache__"
        try:
            raw_parallel = int(data.get("sync_parallel_ops", _DEFAULT_SYNC_PARALLEL_OPS))
        except (TypeError, ValueError):
            raw_parallel = _DEFAULT_SYNC_PARALLEL_OPS
        parallel_ops = max(1, min(16, raw_parallel))
        return cls(
            theme=theme,
            run_on_startup=bool(data.get("run_on_startup", False)),
            start_in_tray=bool(data.get("start_in_tray", False)),
            confirm_all_actions=bool(data.get("confirm_all_actions", False)),
            confirm_power_actions=bool(data.get("confirm_power_actions", True)),
            universal_explorer_support=bool(data.get("universal_explorer_support", True)),
            always_run_as_admin=bool(data.get("always_run_as_admin", False)),
            sync_send_to_recycle_bin=bool(data.get("sync_send_to_recycle_bin", True)),
            sync_verify_checksum=bool(data.get("sync_verify_checksum", False)),
            sync_parallel_ops=parallel_ops,
            sync_default_exclusions=str(
                data.get("sync_default_exclusions", default_excl)
            ).strip(),
            terms_accepted=bool(data.get("terms_accepted", False)),
            terms_accepted_at=str(data.get("terms_accepted_at", "")).strip(),
        )


@dataclass(slots=True)
class Shortcut:
    """Represents a user-configured global keyboard shortcut.

    Attributes:
        hotkey: Normalized hotkey expression (e.g., ``"Ctrl+Alt+1"``).
        action: Action performed when triggered.
        destination: Target folder path (MOVE/COPY) or executable path (RUN_PROGRAM).
        arguments: Optional command-line arguments used by ``ActionType.RUN_PROGRAM``.
        require_confirmation: Whether to prompt with a confirmation dialog before running.
        enabled: Whether this shortcut is currently active and registered with Windows.
        id: Stable unique identifier for editing/deleting entries.
    """

    hotkey: str
    action: ActionType
    destination: str = ""
    arguments: str = ""
    require_confirmation: bool = False
    enabled: bool = True
    ask_destination: bool = False
    id: str = field(default_factory=lambda: uuid4().hex)

    def should_confirm(self, settings: AppSettings) -> bool:
        """Determine whether a confirmation prompt must be shown before running."""
        if settings.confirm_all_actions:
            return True
        if settings.confirm_power_actions and self.action.is_power_action:
            return True
        return self.require_confirmation

    def summary_target(self) -> str:
        """Return a readable target description for the main shortcut list."""
        if self.action is ActionType.SYNC_FOLDERS:
            return "Abrir Syncer (sincronización personalizada entre carpetas y discos)"
        if self.action is ActionType.CREATE_FOLDER:
            if self.ask_destination:
                if self.destination.strip():
                    return f"Elegir ubicación al crear (inicio: {self.destination})"
                return "Elegir ubicación al crear (Explorador de Windows)"
            return self.destination
        if self.action.is_file_action:
            if self.ask_destination:
                if self.destination.strip():
                    return f"Elegir destino al ejecutar (inicio: {self.destination})"
                return "Elegir carpeta destino al ejecutar (Explorador de Windows)"
            return self.destination
        if self.action is ActionType.RUN_PROGRAM:
            if self.arguments.strip():
                return f"{self.destination} {self.arguments.strip()}"
            return self.destination
        return self.action.description

    def to_dict(self) -> dict[str, Any]:
        """Serialize the shortcut into a JSON-compatible dictionary."""
        return {
            "id": self.id,
            "hotkey": self.hotkey,
            "action": self.action.value,
            "destination": self.destination,
            "arguments": self.arguments,
            "require_confirmation": self.require_confirmation,
            "enabled": self.enabled,
            "ask_destination": self.ask_destination,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Shortcut:
        """Deserialize and validate a shortcut from a raw JSON mapping.

        Backward-compatible with v1/v2 entries omitting newer optional fields.
        """
        if not isinstance(data, dict):
            raise ValueError("Shortcut entry must be a JSON object.")

        hotkey = data.get("hotkey")
        raw_action = data.get("action")
        raw_destination = data.get("destination", "")
        raw_arguments = data.get("arguments", "")
        shortcut_id = data.get("id") or uuid4().hex

        if not isinstance(hotkey, str) or not hotkey.strip():
            raise ValueError("Shortcut 'hotkey' must be a non-empty string.")
        if not isinstance(shortcut_id, str) or not shortcut_id.strip():
            raise ValueError("Shortcut 'id' must be a non-empty string.")
        if not isinstance(raw_destination, str):
            raise ValueError("Shortcut 'destination' must be a string.")
        if not isinstance(raw_arguments, str):
            raise ValueError("Shortcut 'arguments' must be a string.")

        try:
            action = ActionType(str(raw_action).strip().lower())
        except ValueError as exc:
            raise ValueError(f"Unsupported action type: {raw_action!r}") from exc

        destination = raw_destination.strip()
        ask_destination = bool(data.get("ask_destination", False)) and action.supports_folder_target
        if action.requires_target and not ask_destination and not destination:
            raise ValueError(
                f"Shortcut action '{action.value}' requires a non-empty destination/target."
            )

        require_confirmation = bool(
            data.get("require_confirmation", action.default_require_confirmation)
        )
        enabled = bool(data.get("enabled", True))

        return cls(
            id=shortcut_id.strip(),
            hotkey=hotkey.strip(),
            action=action,
            destination=destination,
            arguments=raw_arguments.strip(),
            require_confirmation=require_confirmation,
            enabled=enabled,
            ask_destination=ask_destination,
        )


@dataclass(slots=True)
class ActivityEntry:
    """In-memory record of an executed shortcut for the Activity History view."""

    timestamp: str
    hotkey: str
    action_label: str
    summary: str
    success: bool

    @classmethod
    def create(
        cls,
        hotkey: str,
        action_label: str,
        summary: str,
        success: bool,
    ) -> ActivityEntry:
        """Create an activity record stamped with the current local time."""
        return cls(
            timestamp=datetime.now().strftime("%H:%M:%S"),
            hotkey=hotkey,
            action_label=action_label,
            summary=summary,
            success=success,
        )

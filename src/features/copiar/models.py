"""Domain models and exceptions for file copy and move transfers."""

from __future__ import annotations

import errno
from dataclasses import dataclass, field
from pathlib import Path

from src.config.models import ActionType
from src.shared.io_engine import IOTransferCancelledError, TransferProgress, format_bytes


class InsufficientSpaceError(OSError):
    """Raised when the destination drive does not have enough free space."""

    def __init__(self, required_bytes: int, available_bytes: int, destination: Path) -> None:
        self.required_bytes = required_bytes
        self.available_bytes = available_bytes
        self.destination = destination
        message = (
            f"Espacio insuficiente en '{destination}'. "
            f"Requerido: {format_bytes(required_bytes)}, "
            f"disponible: {format_bytes(available_bytes)}."
        )
        super().__init__(errno.ENOSPC, message, str(destination))


class DestinationUnavailableError(FileNotFoundError):
    """Raised when the destination folder does not exist or its drive is offline."""

    def __init__(self, destination: Path, reason: str | None = None) -> None:
        self.destination = destination
        detail = reason or f"La ruta destino no existe o el disco no está disponible: {destination}"
        super().__init__(errno.ENOENT, detail, str(destination))


class SelfTransferError(ValueError):
    """Raised when attempting to move or copy a folder into itself or a child folder."""


class TransferCancelledError(IOTransferCancelledError):
    """Raised internally when the user cancels an active file transfer."""


@dataclass(slots=True)
class TransferItemResult:
    """Result record for a single top-level transferred file or directory."""

    source: Path
    destination: Path
    renamed: bool = False
    overwritten: bool = False
    target_renamed: bool = False


@dataclass(slots=True)
class PlannedTransferItem:
    """Validated top-level source scheduled for move or copy execution."""

    source: Path
    target: Path
    is_dir: bool
    renamed: bool
    same_device_move: bool
    file_tasks: list[tuple[Path, Path, int, bool]]
    dir_paths: list[Path]
    total_bytes: int
    overwritten: bool = False
    pre_renames: list[tuple[Path, Path]] = field(default_factory=list)
    target_renamed: bool = False
    replace_existing_dir: bool = False
    merge_existing_dir: bool = False
    has_skipped_children: bool = False


@dataclass(slots=True)
class TransferReport:
    """Aggregated outcome of a batch move or copy operation."""

    action: ActionType
    destination: Path
    succeeded: list[TransferItemResult] = field(default_factory=list)
    skipped: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False
    total_bytes_transferred: int = 0
    elapsed_seconds: float = 0.0

    @property
    def success_count(self) -> int:
        return len(self.succeeded)

    @property
    def renamed_count(self) -> int:
        return sum(1 for item in self.succeeded if item.renamed)

    @property
    def overwritten_count(self) -> int:
        return sum(1 for item in self.succeeded if item.overwritten)

    @property
    def target_renamed_count(self) -> int:
        return sum(1 for item in self.succeeded if item.target_renamed)

    @property
    def has_errors(self) -> bool:
        return bool(self.errors)

    def format_notification(self) -> tuple[str, str]:
        """Build a concise Spanish notification title and body for the tray icon."""
        dest_str = str(self.destination)

        if self.cancelled:
            if self.success_count > 0:
                return (
                    "Transferencia cancelada",
                    f"Operación detenida por el usuario ({self.success_count} completados antes de cancelar).",
                )
            return ("Transferencia cancelada", "La operación fue cancelada por el usuario.")

        if self.success_count > 0 and not self.errors:
            count = self.success_count
            noun = "elemento" if count == 1 else "elementos"
            verb = (
                self.action.past_participle_singular
                if count == 1
                else self.action.past_participle_plural
            )
            details: list[str] = []
            if self.renamed_count > 0:
                ren_word = "renombrado" if self.renamed_count == 1 else "renombrados"
                details.append(f"{self.renamed_count} {ren_word} por colisión")
            if self.target_renamed_count > 0:
                tr_word = (
                    "destino renombrado"
                    if self.target_renamed_count == 1
                    else "destinos renombrados"
                )
                details.append(f"{self.target_renamed_count} {tr_word}")
            if self.overwritten_count > 0:
                ov_word = "sobrescrito" if self.overwritten_count == 1 else "sobrescritos"
                details.append(f"{self.overwritten_count} {ov_word}")
            if self.skipped:
                sk_word = "omitido" if len(self.skipped) == 1 else "omitidos"
                details.append(f"{len(self.skipped)} {sk_word}")
            suffix = f" ({', '.join(details)})" if details else ""
            return (
                "QuickShortcut",
                f"{count} {noun} {verb} a {dest_str}{suffix}",
            )

        if self.success_count > 0 and self.errors:
            count = self.success_count
            noun = "elemento" if count == 1 else "elementos"
            verb = (
                self.action.past_participle_singular
                if count == 1
                else self.action.past_participle_plural
            )
            return (
                "QuickShortcut (con avisos)",
                f"{count} {noun} {verb}; {len(self.errors)} con error: {self.errors[0]}",
            )

        if self.errors:
            return ("Error en QuickShortcut", self.errors[0])

        if self.skipped:
            if self.action is ActionType.COPY:
                count = len(self.skipped)
                noun = "elemento omitido" if count == 1 else "elementos omitidos"
                return (
                    "QuickShortcut",
                    f"{count} {noun} (ya existen en la carpeta destino).",
                )
            return (
                "QuickShortcut",
                "Los elementos seleccionados ya se encuentran en la carpeta destino.",
            )

        return ("QuickShortcut", "No se procesó ningún elemento.")


__all__ = [
    "DestinationUnavailableError",
    "InsufficientSpaceError",
    "PlannedTransferItem",
    "SelfTransferError",
    "TransferCancelledError",
    "TransferItemResult",
    "TransferProgress",
    "TransferReport",
]

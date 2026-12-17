"""Domain data models, enums, options, filters, and reports for Syncer."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from src.features.syncer.filters import optional_nonneg_int, parse_time_shifts, split_patterns
from src.shared.io_engine import expand_syncer_macros

MTIME_TOLERANCE_SEC = 2.0
DEFAULT_PARALLEL_OPS = min(8, max(2, os.cpu_count() or 4))


class CompareMode(str, Enum):
    """How Syncer determines whether left and right files match (F6)."""

    TIME_AND_SIZE = "time_and_size"
    SIZE_ONLY = "size_only"
    CONTENT = "content"

    @property
    def display_label(self) -> str:
        return {
            CompareMode.TIME_AND_SIZE: "Fecha y tamaño",
            CompareMode.SIZE_ONLY: "Solo tamaño",
            CompareMode.CONTENT: "Contenido (SHA-256)",
        }[self]


class SymlinkMode(str, Enum):
    """How symbolic links / junctions are handled during scan."""

    EXCLUDE = "exclude"
    FOLLOW = "follow"
    AS_LINK = "as_link"

    @property
    def display_label(self) -> str:
        return {
            SymlinkMode.EXCLUDE: "Omitir enlaces simbólicos",
            SymlinkMode.FOLLOW: "Seguir destino del enlace",
            SymlinkMode.AS_LINK: "Copiar como enlace directo",
        }[self]


class SyncMode(str, Enum):
    """Synchronization variants (F8 + Move mode)."""

    MIRROR = "mirror"
    UPDATE = "update"
    TWO_WAY = "two_way"
    MOVE_LEFT_TO_RIGHT = "move_right"
    CUSTOM = "custom"

    @property
    def display_label(self) -> str:
        return {
            SyncMode.MIRROR: "Espejo  A → B  (copiar y limpiar Ruta B)",
            SyncMode.UPDATE: "Actualizar / Copiar  A → B  (sin borrar)",
            SyncMode.TWO_WAY: "Bidireccional  A ⇄ B  (ambas rutas)",
            SyncMode.MOVE_LEFT_TO_RIGHT: "Mover  A ⇰ B  (Ruta A a Ruta B)",
            SyncMode.CUSTOM: "Personalizado  A <> B  (reglas propias)",
        }[self]

    @property
    def short_label(self) -> str:
        return {
            SyncMode.MIRROR: "Espejo A → B",
            SyncMode.UPDATE: "Copiar A → B",
            SyncMode.TWO_WAY: "Bidireccional A ⇄ B",
            SyncMode.MOVE_LEFT_TO_RIGHT: "Mover A ⇰ B",
            SyncMode.CUSTOM: "Personalizado <>",
        }[self]


class DeletionMode(str, Enum):
    """How deleted or overwritten files are handled."""

    RECYCLE_BIN = "recycle_bin"
    PERMANENT = "permanent"
    VERSIONING = "versioning"

    @property
    def display_label(self) -> str:
        return {
            DeletionMode.RECYCLE_BIN: "Papelera de reciclaje",
            DeletionMode.PERMANENT: "Borrado permanente",
            DeletionMode.VERSIONING: "Versionado (carpeta de revisiones)",
        }[self]


class VersioningNaming(str, Enum):
    """Naming convention for File Versioning."""

    REPLACE = "replace"
    TIMESTAMP_FILE = "timestamp_file"
    TIMESTAMP_FOLDER = "timestamp_folder"

    @property
    def display_label(self) -> str:
        return {
            VersioningNaming.REPLACE: "Reemplazar (última versión)",
            VersioningNaming.TIMESTAMP_FILE: "Marca de tiempo [Archivo]",
            VersioningNaming.TIMESTAMP_FOLDER: "Marca de tiempo [Carpeta]",
        }[self]


class SyncAction(str, Enum):
    """Concrete per-item action planned or executed during synchronization."""

    COPY_RIGHT = "copy_right"
    UPDATE_RIGHT = "update_right"
    MOVE_RIGHT = "move_right"
    COPY_LEFT = "copy_left"
    UPDATE_LEFT = "update_left"
    DELETE_RIGHT = "delete_right"
    DELETE_LEFT = "delete_left"
    CONFLICT = "conflict"
    EQUAL = "equal"
    SKIP = "skip"

    @property
    def symbol(self) -> str:
        return {
            SyncAction.COPY_RIGHT: "A → B  Copiar",
            SyncAction.UPDATE_RIGHT: "A ⇒ B  Act.",
            SyncAction.MOVE_RIGHT: "A ⇰ B  Mover",
            SyncAction.COPY_LEFT: "B → A  Copiar",
            SyncAction.UPDATE_LEFT: "B ⇒ A  Act.",
            SyncAction.DELETE_RIGHT: "🗑  Borrar en B",
            SyncAction.DELETE_LEFT: "🗑  Borrar en A",
            SyncAction.CONFLICT: "⚠  Conflicto",
            SyncAction.EQUAL: "=  Igual",
            SyncAction.SKIP: "—  Omitir",
        }[self]

    @property
    def is_actionable(self) -> bool:
        return self not in (SyncAction.EQUAL, SyncAction.SKIP, SyncAction.CONFLICT)


@dataclass(slots=True)
class CustomSyncRules:
    """Custom per-category directions when ``SyncMode.CUSTOM`` is active."""

    left_only: SyncAction = SyncAction.COPY_RIGHT
    left_newer: SyncAction = SyncAction.UPDATE_RIGHT
    right_newer: SyncAction = SyncAction.SKIP
    right_only: SyncAction = SyncAction.DELETE_RIGHT

    def to_dict(self) -> dict[str, str]:
        return {
            "left_only": self.left_only.value,
            "left_newer": self.left_newer.value,
            "right_newer": self.right_newer.value,
            "right_only": self.right_only.value,
        }

    @classmethod
    def from_dict(cls, data: Any) -> CustomSyncRules:
        if not isinstance(data, dict):
            return cls()

        def _parse(key: str, default: SyncAction) -> SyncAction:
            try:
                return SyncAction(str(data.get(key, default.value)))
            except ValueError:
                return default

        return cls(
            left_only=_parse("left_only", SyncAction.COPY_RIGHT),
            left_newer=_parse("left_newer", SyncAction.UPDATE_RIGHT),
            right_newer=_parse("right_newer", SyncAction.SKIP),
            right_only=_parse("right_only", SyncAction.DELETE_RIGHT),
        )


@dataclass(slots=True)
class SyncOptions:
    """Comparison and synchronization advanced options (F6/F8)."""

    compare_mode: CompareMode = CompareMode.TIME_AND_SIZE
    sync_mode: SyncMode = SyncMode.MIRROR
    symlink_mode: SymlinkMode = SymlinkMode.EXCLUDE
    ignore_time_shifts: str = ""
    file_time_tolerance_sec: float = MTIME_TOLERANCE_SEC
    parallel_ops: int = DEFAULT_PARALLEL_OPS
    verify_copied_files: bool = False
    fail_safe_copy: bool = True
    use_sync_database: bool = True
    deletion_mode: DeletionMode = DeletionMode.RECYCLE_BIN
    versioning_folder: str = ""
    versioning_naming: VersioningNaming = VersioningNaming.TIMESTAMP_FILE
    custom_rules: CustomSyncRules = field(default_factory=CustomSyncRules)

    def parsed_time_shifts_sec(self) -> list[float]:
        return parse_time_shifts(self.ignore_time_shifts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "compare_mode": self.compare_mode.value,
            "sync_mode": self.sync_mode.value,
            "symlink_mode": self.symlink_mode.value,
            "ignore_time_shifts": self.ignore_time_shifts,
            "file_time_tolerance_sec": self.file_time_tolerance_sec,
            "parallel_ops": self.parallel_ops,
            "verify_copied_files": self.verify_copied_files,
            "fail_safe_copy": self.fail_safe_copy,
            "use_sync_database": self.use_sync_database,
            "deletion_mode": self.deletion_mode.value,
            "versioning_folder": self.versioning_folder,
            "versioning_naming": self.versioning_naming.value,
            "custom_rules": self.custom_rules.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: Any) -> SyncOptions:
        if not isinstance(data, dict):
            return cls()

        def _enum(enum_cls: type[Enum], key: str, default: Any) -> Any:
            try:
                return enum_cls(str(data.get(key, default.value)))
            except ValueError:
                return default

        raw_ops = data.get("parallel_ops", DEFAULT_PARALLEL_OPS)
        try:
            parallel_ops = max(1, min(16, int(raw_ops)))
        except (ValueError, TypeError):
            parallel_ops = DEFAULT_PARALLEL_OPS

        raw_tol = data.get("file_time_tolerance_sec", MTIME_TOLERANCE_SEC)
        try:
            tol_sec = max(0.0, min(10.0, float(raw_tol)))
        except (ValueError, TypeError):
            tol_sec = MTIME_TOLERANCE_SEC

        return cls(
            compare_mode=_enum(CompareMode, "compare_mode", CompareMode.TIME_AND_SIZE),
            sync_mode=_enum(SyncMode, "sync_mode", SyncMode.MIRROR),
            symlink_mode=_enum(SymlinkMode, "symlink_mode", SymlinkMode.EXCLUDE),
            ignore_time_shifts=str(data.get("ignore_time_shifts", "")).strip(),
            file_time_tolerance_sec=tol_sec,
            parallel_ops=parallel_ops,
            verify_copied_files=bool(data.get("verify_copied_files", False)),
            fail_safe_copy=bool(data.get("fail_safe_copy", True)),
            use_sync_database=bool(data.get("use_sync_database", True)),
            deletion_mode=_enum(DeletionMode, "deletion_mode", DeletionMode.RECYCLE_BIN),
            versioning_folder=str(data.get("versioning_folder", "")).strip(),
            versioning_naming=_enum(
                VersioningNaming, "versioning_naming", VersioningNaming.TIMESTAMP_FILE
            ),
            custom_rules=CustomSyncRules.from_dict(data.get("custom_rules")),
        )


@dataclass(slots=True)
class FolderPair:
    """A left (source) and right (destination) directory pair (supports macros & cross-drive)."""

    left: str
    right: str

    def resolved(self) -> tuple[str, str]:
        return expand_syncer_macros(self.left), expand_syncer_macros(self.right)

    def to_dict(self) -> dict[str, str]:
        return {"left": self.left, "right": self.right}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FolderPair:
        return cls(
            left=str(data.get("left", "")).strip(),
            right=str(data.get("right", "")).strip(),
        )


@dataclass(slots=True)
class SyncFilter:
    """FreeFileSync-compatible inclusion, exclusion, size, and time-span filters (F7)."""

    include_patterns: str = "*"
    exclude_patterns: str = ""
    min_size_kb: int | None = None
    max_size_kb: int | None = None
    modified_within_days: int | None = None

    def parsed_includes(self) -> list[str]:
        return split_patterns(self.include_patterns) or ["*"]

    def parsed_excludes(self) -> list[str]:
        return split_patterns(self.exclude_patterns)

    def to_dict(self) -> dict[str, Any]:
        return {
            "include_patterns": self.include_patterns,
            "exclude_patterns": self.exclude_patterns,
            "min_size_kb": self.min_size_kb,
            "max_size_kb": self.max_size_kb,
            "modified_within_days": self.modified_within_days,
        }

    @classmethod
    def from_dict(cls, data: Any) -> SyncFilter:
        if not isinstance(data, dict):
            return cls()
        return cls(
            include_patterns=str(data.get("include_patterns", "*")).strip() or "*",
            exclude_patterns=str(data.get("exclude_patterns", "")).strip(),
            min_size_kb=optional_nonneg_int(data.get("min_size_kb")),
            max_size_kb=optional_nonneg_int(data.get("max_size_kb")),
            modified_within_days=optional_nonneg_int(data.get("modified_within_days")),
        )


@dataclass(slots=True)
class SyncItem:
    """Lightweight slotted record for virtualized 100k+ row rendering and fast index filtering."""

    pair_index: int
    left_root: str
    right_root: str
    rel_path: str
    rel_lower: str
    top_folder: str
    ext_lower: str
    is_dir: bool
    is_symlink: bool
    left_exists: bool
    right_exists: bool
    left_size: int = 0
    right_size: int = 0
    left_mtime: float = 0.0
    right_mtime: float = 0.0
    action: SyncAction = SyncAction.EQUAL
    included: bool = False
    diff_reason: str = ""

    @property
    def left_path(self) -> Path:
        return Path(self.left_root) / Path(self.rel_path)

    @property
    def right_path(self) -> Path:
        return Path(self.right_root) / Path(self.rel_path)

    @property
    def transfer_bytes(self) -> int:
        if self.is_dir:
            return 0
        if self.action in (SyncAction.COPY_RIGHT, SyncAction.UPDATE_RIGHT, SyncAction.MOVE_RIGHT):
            return self.left_size
        if self.action in (SyncAction.COPY_LEFT, SyncAction.UPDATE_LEFT):
            return self.right_size
        return 0


@dataclass(slots=True)
class FolderOverviewEntry:
    """Aggregated folder statistics for the Overview sidebar panel."""

    folder_name: str
    item_count: int
    total_bytes: int
    percent: float


@dataclass(slots=True)
class SyncComparisonResult:
    """Full comparison output ready for the virtualized Syncer table model."""

    items: list[SyncItem] = field(default_factory=list)
    overview: list[FolderOverviewEntry] = field(default_factory=list)
    left_dir_count: int = 0
    left_file_count: int = 0
    left_total_bytes: int = 0
    right_dir_count: int = 0
    right_file_count: int = 0
    right_total_bytes: int = 0
    elapsed_seconds: float = 0.0
    cancelled: bool = False
    errors: list[str] = field(default_factory=list)


@dataclass(slots=True)
class SyncProgress:
    """Live progress snapshot emitted during compare or sync."""

    phase: str  # "comparing" | "syncing" | "done" | "cancelled"
    items_done: int
    total_items: int
    bytes_done: int
    total_bytes: int
    current_path: str
    speed_bps: float = 0.0

    @property
    def percent(self) -> float:
        if self.total_bytes > 0:
            return min(100.0, max(0.0, (self.bytes_done / self.total_bytes) * 100.0))
        if self.total_items > 0:
            return min(100.0, max(0.0, (self.items_done / self.total_items) * 100.0))
        return 100.0 if self.phase == "done" else 0.0


@dataclass(slots=True)
class SyncExecutionReport:
    """Summary returned after running ``execute_sync``."""

    copied: int = 0
    updated: int = 0
    moved: int = 0
    deleted: int = 0
    versioned: int = 0
    bytes_transferred: int = 0
    elapsed_seconds: float = 0.0
    cancelled: bool = False
    errors: list[str] = field(default_factory=list)

    @property
    def total_processed(self) -> int:
        return self.copied + self.updated + self.moved + self.deleted

    def format_summary(self) -> str:
        parts: list[str] = []
        if self.copied:
            parts.append(f"{self.copied} copiados")
        if self.updated:
            parts.append(f"{self.updated} actualizados")
        if self.moved:
            parts.append(f"{self.moved} movidos")
        if self.deleted:
            parts.append(f"{self.deleted} eliminados")
        if self.versioned:
            parts.append(f"{self.versioned} versionados")
        body = ", ".join(parts) if parts else "Sin cambios aplicados"
        if self.cancelled:
            body += " (cancelado)"
        if self.errors:
            body += f" · {len(self.errors)} error(es)"
        return body


@dataclass(slots=True)
class SyncProfile:
    """User-saved Syncer session configuration (no built-in defaults)."""

    name: str
    pairs: list[FolderPair] = field(default_factory=list)
    options: SyncOptions = field(default_factory=SyncOptions)
    sync_filter: SyncFilter = field(default_factory=SyncFilter)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "pairs": [p.to_dict() for p in self.pairs],
            "options": self.options.to_dict(),
            "sync_filter": self.sync_filter.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SyncProfile:
        name = str(data.get("name", "")).strip()
        if not name:
            raise ValueError("La configuración de Syncer debe tener nombre.")
        raw_pairs = data.get("pairs", [])
        pairs = [FolderPair.from_dict(p) for p in raw_pairs if isinstance(p, dict)]
        if isinstance(data.get("options"), dict):
            options = SyncOptions.from_dict(data["options"])
        else:
            options = SyncOptions.from_dict(data)
        return cls(
            name=name,
            pairs=pairs,
            options=options,
            sync_filter=SyncFilter.from_dict(data.get("sync_filter")),
        )

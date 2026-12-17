"""Backward-compatible facade delegating to ``features.copiar``, ``features.mover``, and ``features.carpetas``."""

from __future__ import annotations

from src.features.carpetas import create_directory, validate_folder_name
from src.features.copiar import (
    MAX_PARALLEL_WORKERS,
    ConflictAction,
    ConflictDecision,
    ConflictInfo,
    ConflictResolver,
    DestinationUnavailableError,
    InsufficientSpaceError,
    SelfTransferError,
    TransferCancelledError,
    TransferItemResult,
    TransferProgress,
    TransferReport,
    compute_path_size,
    execute_copy,
    execute_transfer,
    fast_scan_tree,
    is_same_device,
    resolve_collision,
    validate_destination,
)
from src.features.mover import execute_move, undo_move_batch
from src.shared.io_engine import (
    FALLBACK_STREAM_BUFFER_BYTES as COPY_BUFFER_BYTES,
    PROGRESS_EMIT_INTERVAL_SEC,
    format_bytes,
    format_duration,
    format_speed,
)

__all__ = [
    "COPY_BUFFER_BYTES",
    "MAX_PARALLEL_WORKERS",
    "PROGRESS_EMIT_INTERVAL_SEC",
    "ConflictAction",
    "ConflictDecision",
    "ConflictInfo",
    "ConflictResolver",
    "DestinationUnavailableError",
    "InsufficientSpaceError",
    "SelfTransferError",
    "TransferCancelledError",
    "TransferItemResult",
    "TransferProgress",
    "TransferReport",
    "compute_path_size",
    "create_directory",
    "execute_copy",
    "execute_move",
    "execute_transfer",
    "fast_scan_tree",
    "format_bytes",
    "format_duration",
    "format_speed",
    "is_same_device",
    "resolve_collision",
    "undo_move_batch",
    "validate_destination",
    "validate_folder_name",
]

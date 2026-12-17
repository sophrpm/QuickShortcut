"""Public API for the Copiar feature package."""

from src.features.copiar.conflicts import (
    MTIME_TOLERANCE_SECONDS,
    ConflictAction,
    ConflictDecision,
    ConflictInfo,
    ConflictResolver,
    ResolvedConflictEffect,
    build_conflict_info,
    evaluate_conflict_policy,
)
from src.features.copiar.models import (
    DestinationUnavailableError,
    InsufficientSpaceError,
    PlannedTransferItem,
    SelfTransferError,
    TransferCancelledError,
    TransferItemResult,
    TransferProgress,
    TransferReport,
)
from src.features.copiar.planner import (
    TransferPlan,
    compute_path_size,
    fast_scan_tree,
    is_same_device,
    plan_transfer_batch,
    reserve_unique_target,
    resolve_collision,
    validate_destination,
)
from src.features.copiar.service import (
    MAX_PARALLEL_WORKERS,
    CopyService,
    execute_copy,
    execute_transfer,
)

__all__ = [
    "MAX_PARALLEL_WORKERS",
    "MTIME_TOLERANCE_SECONDS",
    "ConflictAction",
    "ConflictDecision",
    "ConflictInfo",
    "ConflictResolver",
    "CopyService",
    "DestinationUnavailableError",
    "InsufficientSpaceError",
    "PlannedTransferItem",
    "ResolvedConflictEffect",
    "SelfTransferError",
    "TransferCancelledError",
    "TransferItemResult",
    "TransferPlan",
    "TransferProgress",
    "TransferReport",
    "build_conflict_info",
    "compute_path_size",
    "evaluate_conflict_policy",
    "execute_copy",
    "execute_transfer",
    "fast_scan_tree",
    "is_same_device",
    "plan_transfer_batch",
    "reserve_unique_target",
    "resolve_collision",
    "validate_destination",
]

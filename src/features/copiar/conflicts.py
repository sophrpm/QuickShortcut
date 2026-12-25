"""Pure domain models, policy evaluator, and contracts for copy and move conflict resolution."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable

from src.config.models import ActionType
from src.shared.io_engine.file_locks import (
    FileLockAction,
    FileLockInfo,
    FileLockResolver,
)

MTIME_TOLERANCE_SECONDS = 1.0


class ConflictAction(str, Enum):
    """User-selected action or batch rule when a destination item already exists."""

    OVERWRITE = "overwrite"
    RENAME = "rename"
    RENAME_TARGET = "rename_target"
    SKIP = "skip"
    CANCEL = "cancel"
    OVERWRITE_OLDER = "overwrite_older"
    REPLACE_SMALLER = "replace_smaller"
    REPLACE_SIZE_DIFF = "replace_size_diff"
    RENAME_OLDER_TARGET = "rename_older_target"


class ResolvedConflictEffect(str, Enum):
    """Concrete per-item execution effect after evaluating a ``ConflictAction``."""

    OVERWRITE = "overwrite"
    MERGE = "merge"
    RENAME_SOURCE = "rename_source"
    RENAME_TARGET = "rename_target"
    SKIP = "skip"
    CANCEL = "cancel"


@dataclass(slots=True)
class ConflictInfo:
    """Metadata describing a collision between a source item and an existing destination item."""

    source: Path
    destination: Path
    is_dir: bool
    source_size: int = 0
    destination_size: int = 0
    source_mtime: float = 0.0
    destination_mtime: float = 0.0
    remaining_conflicts: int = 0
    is_same_file: bool = False
    action: ActionType = ActionType.COPY

    @property
    def is_source_newer(self) -> bool:
        """Return True when source mtime is strictly newer than destination mtime."""
        return (
            self.source_mtime > 0.0
            and self.destination_mtime > 0.0
            and self.source_mtime > self.destination_mtime + MTIME_TOLERANCE_SECONDS
        )

    @property
    def is_destination_newer(self) -> bool:
        """Return True when destination mtime is strictly newer than source mtime."""
        return (
            self.source_mtime > 0.0
            and self.destination_mtime > 0.0
            and self.destination_mtime > self.source_mtime + MTIME_TOLERANCE_SECONDS
        )

    @property
    def is_destination_smaller(self) -> bool:
        """Return True when existing destination file is strictly smaller than source."""
        return not self.is_dir and self.source_size > self.destination_size

    @property
    def is_same_size(self) -> bool:
        """Return True when both files have the exact same byte size."""
        return not self.is_dir and self.source_size == self.destination_size


@dataclass(slots=True)
class ConflictDecision:
    """Resolution returned by a ``ConflictResolver`` for a single collision."""

    action: ConflictAction
    apply_to_all: bool = False


ConflictResolver = Callable[[ConflictInfo], ConflictDecision]


def evaluate_conflict_policy(
    action: ConflictAction,
    info: ConflictInfo,
) -> ResolvedConflictEffect:
    """Resolve a user ``ConflictAction`` against ``ConflictInfo`` into a concrete effect.

    - ``ConflictAction.OVERWRITE`` returns ``ResolvedConflictEffect.OVERWRITE`` for both
      files and directories (a colliding directory is replaced cleanly without leaving
      stale destination contents behind).
    - Conditional file rules (older, smaller, size different, rename older target) on a
      colliding directory return ``ResolvedConflictEffect.MERGE`` so the directory is
      traversed and each colliding child file is evaluated individually against the rule.
    """
    if action is ConflictAction.CANCEL:
        return ResolvedConflictEffect.CANCEL
    if action is ConflictAction.SKIP:
        return ResolvedConflictEffect.SKIP
    if action is ConflictAction.RENAME:
        return ResolvedConflictEffect.RENAME_SOURCE
    if action is ConflictAction.OVERWRITE:
        return ResolvedConflictEffect.SKIP if info.is_same_file else ResolvedConflictEffect.OVERWRITE
    if action is ConflictAction.RENAME_TARGET:
        return (
            ResolvedConflictEffect.SKIP
            if info.is_same_file
            else ResolvedConflictEffect.RENAME_TARGET
        )

    # Conditional file-level rules
    if info.is_same_file:
        return ResolvedConflictEffect.SKIP
    if info.is_dir:
        # Traverse into the directory so every colliding child file is judged by the rule.
        return ResolvedConflictEffect.MERGE

    if action is ConflictAction.OVERWRITE_OLDER:
        return (
            ResolvedConflictEffect.OVERWRITE
            if info.is_source_newer
            else ResolvedConflictEffect.SKIP
        )
    if action is ConflictAction.REPLACE_SMALLER:
        return (
            ResolvedConflictEffect.OVERWRITE
            if info.is_destination_smaller
            else ResolvedConflictEffect.SKIP
        )
    if action is ConflictAction.REPLACE_SIZE_DIFF:
        return (
            ResolvedConflictEffect.OVERWRITE
            if not info.is_same_size
            else ResolvedConflictEffect.SKIP
        )
    if action is ConflictAction.RENAME_OLDER_TARGET:
        return (
            ResolvedConflictEffect.RENAME_TARGET
            if info.is_source_newer
            else ResolvedConflictEffect.SKIP
        )
    return ResolvedConflictEffect.SKIP


def _safe_stat(path: Path) -> tuple[int, float]:
    try:
        st = path.stat()
        return (0 if path.is_dir() else int(st.st_size)), float(st.st_mtime)
    except OSError:
        return 0, 0.0


def build_conflict_info(
    source: Path,
    destination: Path,
    *,
    is_dir: bool | None = None,
    remaining_conflicts: int = 0,
    action: ActionType = ActionType.COPY,
) -> ConflictInfo:
    """Build a ``ConflictInfo`` snapshot comparing source and existing destination."""
    resolved_is_dir = source.is_dir() if is_dir is None else is_dir
    src_size, src_mtime = _safe_stat(source)
    dst_size, dst_mtime = _safe_stat(destination)

    same_file = False
    try:
        same_file = source.resolve() == destination.resolve()
    except OSError:
        same_file = False

    return ConflictInfo(
        source=source,
        destination=destination,
        is_dir=resolved_is_dir,
        source_size=src_size,
        destination_size=dst_size,
        source_mtime=src_mtime,
        destination_mtime=dst_mtime,
        remaining_conflicts=max(0, remaining_conflicts),
        is_same_file=same_file,
        action=action,
    )


__all__ = [
    "MTIME_TOLERANCE_SECONDS",
    "ConflictAction",
    "ConflictDecision",
    "ConflictInfo",
    "ConflictResolver",
    "FileLockAction",
    "FileLockInfo",
    "FileLockResolver",
    "ResolvedConflictEffect",
    "build_conflict_info",
    "evaluate_conflict_policy",
]

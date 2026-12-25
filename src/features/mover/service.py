"""Mover feature service: move batch execution and safe move undo restoration."""

from __future__ import annotations

import shutil
import threading
from pathlib import Path
from typing import Callable, Sequence

from src.config.models import ActionType
from src.features.copiar.conflicts import ConflictAction, ConflictResolver, FileLockResolver
from src.features.copiar.models import (
    TransferItemResult,
    TransferProgress,
    TransferReport,
)
from src.features.copiar.planner import resolve_collision
from src.shared.io_engine import IOTransferCancelledError, run_with_lock_retry
from src.utils.logger import get_logger

logger = get_logger("features.mover.service")


def undo_move_batch(
    items: Sequence[TransferItemResult],
    *,
    lock_resolver: FileLockResolver | None = None,
    cancel_event: threading.Event | None = None,
) -> TransferReport:
    """Safely restore items moved during a previous ``ActionType.MOVE`` batch."""
    first_parent = items[0].source.parent if items else Path(".")
    report = TransferReport(action=ActionType.MOVE, destination=first_parent)

    for item in items:
        if cancel_event is not None and cancel_event.is_set():
            report.cancelled = True
            break
        moved_path = item.destination
        original_dir = item.source.parent
        try:
            if not moved_path.exists():
                report.errors.append(
                    f"No se puede deshacer: '{moved_path.name}' ya no está en '{moved_path.parent}'."
                )
                continue
            original_dir.mkdir(parents=True, exist_ok=True)
            restore_target = resolve_collision(
                original_dir,
                item.source.name,
                is_dir=moved_path.is_dir(),
            )
            run_with_lock_retry(
                lambda src_p=moved_path, dst_p=restore_target: shutil.move(str(src_p), str(dst_p)),
                target_path=moved_path,
                operation_label="Deshacer movimiento",
                lock_resolver=lock_resolver,
                cancel_event=cancel_event,
            )
            was_renamed = restore_target.name != item.source.name
            report.succeeded.append(
                TransferItemResult(
                    source=moved_path,
                    destination=restore_target,
                    renamed=was_renamed,
                )
            )
            logger.info("UNDO MOVE '%s' -> '%s'", moved_path, restore_target)
        except IOTransferCancelledError:
            report.cancelled = True
            break
        except PermissionError as exc:
            logger.error("Permission error undoing move for %s: %s", moved_path, exc)
            report.errors.append(
                f"'{moved_path.name}' está bloqueado y no se pudo restaurar."
            )
        except OSError as exc:
            logger.error("OS error undoing move for %s: %s", moved_path, exc)
            report.errors.append(
                f"No se pudo restaurar '{moved_path.name}': {exc.strerror or exc}"
            )

    return report


def execute_move(
    sources: Sequence[str | Path],
    destination: str | Path,
    *,
    progress_callback: Callable[[TransferProgress], None] | None = None,
    cancel_event: threading.Event | None = None,
    max_workers: int | None = None,
    conflict_resolver: ConflictResolver | None = None,
    default_conflict_action: ConflictAction = ConflictAction.RENAME,
    lock_resolver: FileLockResolver | None = None,
) -> TransferReport:
    """Move selected files and folders to ``destination`` with O(1) same-drive rename."""
    from src.features.copiar.service import execute_transfer

    return execute_transfer(
        sources=sources,
        destination=destination,
        action=ActionType.MOVE,
        progress_callback=progress_callback,
        cancel_event=cancel_event,
        max_workers=max_workers,
        conflict_resolver=conflict_resolver,
        default_conflict_action=default_conflict_action,
        lock_resolver=lock_resolver,
    )


class MoveService:
    """Service class for executing and undoing file move batches."""

    def move(
        self,
        sources: Sequence[str | Path],
        destination: str | Path,
        *,
        progress_callback: Callable[[TransferProgress], None] | None = None,
        cancel_event: threading.Event | None = None,
        max_workers: int | None = None,
        conflict_resolver: ConflictResolver | None = None,
        default_conflict_action: ConflictAction = ConflictAction.RENAME,
        lock_resolver: FileLockResolver | None = None,
    ) -> TransferReport:
        return execute_move(
            sources=sources,
            destination=destination,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
            max_workers=max_workers,
            conflict_resolver=conflict_resolver,
            default_conflict_action=default_conflict_action,
            lock_resolver=lock_resolver,
        )

    def undo(
        self,
        items: Sequence[TransferItemResult],
        *,
        lock_resolver: FileLockResolver | None = None,
        cancel_event: threading.Event | None = None,
    ) -> TransferReport:
        return undo_move_batch(items, lock_resolver=lock_resolver, cancel_event=cancel_event)

"""Copiar feature service and unified high-speed transfer orchestrator."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable, Sequence

from src.config.models import ActionType
from src.features.copiar.conflicts import ConflictAction, ConflictResolver, FileLockResolver
from src.features.copiar.models import (
    DestinationUnavailableError,
    TransferProgress,
    TransferReport,
)
from src.features.copiar.planner import plan_transfer_batch, validate_destination
from src.features.copiar.worker import execute_copy_item
from src.features.mover.worker import execute_cross_device_move, execute_same_device_move
from src.shared.io_engine import DEFAULT_MAX_WORKERS, ProgressTracker
from src.utils.logger import get_logger

logger = get_logger("features.copiar.service")

MAX_PARALLEL_WORKERS = DEFAULT_MAX_WORKERS


def execute_transfer(
    sources: Sequence[str | Path],
    destination: str | Path,
    action: ActionType,
    progress_callback: Callable[[TransferProgress], None] | None = None,
    cancel_event: threading.Event | None = None,
    max_workers: int | None = None,
    conflict_resolver: ConflictResolver | None = None,
    default_conflict_action: ConflictAction = ConflictAction.RENAME,
    lock_resolver: FileLockResolver | None = None,
) -> TransferReport:
    """Move or copy selected files and folders with Win32 FastScan + 200-300+ MB/s I/O."""
    start_ts = time.perf_counter()
    dest_path = Path(destination)
    report = TransferReport(action=action, destination=dest_path)

    try:
        dest_path = validate_destination(dest_path)
        report.destination = dest_path
    except DestinationUnavailableError as exc:
        logger.error("Destination unavailable: %s", exc)
        report.errors.append(exc.strerror or str(exc))
        return report

    source_paths = [Path(item) for item in sources if str(item).strip()]
    if not source_paths:
        report.errors.append("No hay archivos o carpetas válidos para transferir.")
        return report

    scan_tracker = ProgressTracker(
        total_bytes=0,
        total_files=len(source_paths),
        callback=progress_callback,
    )
    scan_tracker.emit_phase("scanning", "Analizando archivos...")

    plan = plan_transfer_batch(
        source_paths=source_paths,
        dest_path=dest_path,
        action=action,
        report=report,
        cancel_event=cancel_event,
        conflict_resolver=conflict_resolver,
        default_conflict_action=default_conflict_action,
    )
    if not plan.items:
        report.elapsed_seconds = time.perf_counter() - start_ts
        return report

    tracker = ProgressTracker(
        total_bytes=plan.total_work_bytes,
        total_files=plan.total_work_files,
        callback=progress_callback,
    )
    tracker.emit_phase("transferring", plan.items[0].source.name)
    worker_count = max_workers or MAX_PARALLEL_WORKERS

    for item in plan.items:
        if cancel_event is not None and cancel_event.is_set():
            report.cancelled = True
            break

        if item.same_device_move:
            execute_same_device_move(
                item,
                tracker,
                report,
                cancel_event=cancel_event,
                lock_resolver=lock_resolver,
            )
        elif action is ActionType.MOVE:
            execute_cross_device_move(
                item=item,
                tracker=tracker,
                cancel_event=cancel_event,
                worker_count=worker_count,
                report=report,
                lock_resolver=lock_resolver,
            )
        else:
            execute_copy_item(
                item=item,
                action=action,
                tracker=tracker,
                cancel_event=cancel_event,
                worker_count=worker_count,
                report=report,
                lock_resolver=lock_resolver,
            )

    report.total_bytes_transferred = tracker.bytes_done
    report.elapsed_seconds = time.perf_counter() - start_ts

    final_phase = "cancelled" if report.cancelled else "done"
    tracker.emit_phase(final_phase)
    return report


def execute_copy(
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
    """Copy selected files and folders to ``destination`` at maximum throughput."""
    return execute_transfer(
        sources=sources,
        destination=destination,
        action=ActionType.COPY,
        progress_callback=progress_callback,
        cancel_event=cancel_event,
        max_workers=max_workers,
        conflict_resolver=conflict_resolver,
        default_conflict_action=default_conflict_action,
        lock_resolver=lock_resolver,
    )


class CopyService:
    """Service class for executing high-speed file copy batches."""

    def copy(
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
        return execute_copy(
            sources=sources,
            destination=destination,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
            max_workers=max_workers,
            conflict_resolver=conflict_resolver,
            default_conflict_action=default_conflict_action,
            lock_resolver=lock_resolver,
        )

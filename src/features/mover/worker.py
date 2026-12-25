"""Mover feature worker: O(1) same-volume rename and cross-volume high-speed move."""

from __future__ import annotations

import os
import shutil
import threading
from pathlib import Path

from src.config.models import ActionType
from src.features.copiar.models import (
    PlannedTransferItem,
    TransferItemResult,
    TransferReport,
)
from src.features.copiar.planner import is_same_device
from src.features.copiar.worker import (
    apply_pre_renames,
    execute_copy_item,
    format_file_error,
    remove_tree_robust,
    restore_staged_dir,
    rollback_pre_renames,
    stage_existing_dir_for_replace,
)
from src.shared.io_engine import (
    FileLockResolver,
    IOTransferCancelledError,
    ProgressTracker,
    fast_delete_file,
    fast_move_file,
    run_with_lock_retry,
)
from src.utils.logger import get_logger

logger = get_logger("features.mover.worker")


def _prune_empty_dirs(root_dir: Path) -> None:
    """Remove empty directories inside ``root_dir`` bottom-up, preserving any remaining files."""
    if not root_dir.exists() or not root_dir.is_dir():
        return
    for current, _dirs, _files in os.walk(str(root_dir), topdown=False):
        try:
            os.rmdir(current)
        except OSError:
            pass


def execute_same_device_move(
    item: PlannedTransferItem,
    tracker: ProgressTracker,
    report: TransferReport,
    *,
    cancel_event: threading.Event | None = None,
    lock_resolver: FileLockResolver | None = None,
) -> None:
    """Perform an O(1) instant same-volume rename/replace via Win32 ``MoveFileExW`` / ``shutil.move``."""
    applied_renames = apply_pre_renames(
        item.pre_renames,
        report,
        cancel_event=cancel_event,
        lock_resolver=lock_resolver,
        operation_label="Mover",
    )
    if applied_renames is None:
        return

    staged_old: Path | None = None
    if item.replace_existing_dir and item.target.exists():
        try:
            staged_old = run_with_lock_retry(
                lambda: stage_existing_dir_for_replace(item.target),
                target_path=item.target,
                operation_label="Mover",
                lock_resolver=lock_resolver,
                cancel_event=cancel_event,
            )
        except IOTransferCancelledError:
            rollback_pre_renames(applied_renames)
            report.cancelled = True
            return
        except OSError as exc:
            rollback_pre_renames(applied_renames)
            report.errors.append(format_file_error(item.target, exc))
            return

    def _do_move() -> None:
        if item.overwritten and not item.is_dir:
            fast_move_file(
                str(item.source),
                str(item.target),
                same_drive=True,
                replace_existing=True,
                size_hint=item.total_bytes,
                cancel_event=cancel_event,
            )
        else:
            shutil.move(str(item.source), str(item.target))

    try:
        run_with_lock_retry(
            _do_move,
            target_path=item.source,
            secondary_path=item.target,
            operation_label="Mover",
            lock_resolver=lock_resolver,
            cancel_event=cancel_event,
        )
    except IOTransferCancelledError:
        restore_staged_dir(staged_old, item.target)
        rollback_pre_renames(applied_renames)
        report.cancelled = True
        return
    except PermissionError as exc:
        restore_staged_dir(staged_old, item.target)
        rollback_pre_renames(applied_renames)
        logger.error("Permission/lock error on %s: %s", item.source, exc)
        report.errors.append(
            f"'{item.source.name}' está bloqueado por otro proceso o sin permisos suficientes."
        )
        return
    except FileNotFoundError as exc:
        restore_staged_dir(staged_old, item.target)
        rollback_pre_renames(applied_renames)
        logger.error("Missing path during move of %s: %s", item.source, exc)
        report.errors.append(
            f"No se encontró '{item.source.name}' o la unidad dejó de estar disponible."
        )
        return
    except OSError as exc:
        restore_staged_dir(staged_old, item.target)
        rollback_pre_renames(applied_renames)
        logger.error("OS error moving %s -> %s: %s", item.source, item.target, exc)
        report.errors.append(
            f"Error del sistema con '{item.source.name}': {exc.strerror or exc}"
        )
        return
    except shutil.Error as exc:
        restore_staged_dir(staged_old, item.target)
        rollback_pre_renames(applied_renames)
        logger.error("shutil error moving %s -> %s: %s", item.source, item.target, exc)
        report.errors.append(f"No se pudo transferir '{item.source.name}': {exc}")
        return

    if staged_old is not None:
        try:
            run_with_lock_retry(
                lambda: remove_tree_robust(staged_old),
                target_path=staged_old,
                operation_label="Mover",
                lock_resolver=lock_resolver,
                cancel_event=cancel_event,
            )
        except IOTransferCancelledError:
            report.cancelled = True
            return
        except OSError as exc:
            logger.error("Failed removing staged replaced dir %s: %s", staged_old, exc)
            report.errors.append(format_file_error(item.target, exc))
            return

    tracker.complete_file(item.source.name, bytes_delta=item.total_bytes)
    logger.info(
        "MOVE (instant) '%s' -> '%s' (renamed=%s, overwritten=%s)",
        item.source,
        item.target,
        item.renamed,
        item.overwritten,
    )
    report.succeeded.append(
        TransferItemResult(
            source=item.source,
            destination=item.target,
            renamed=item.renamed,
            overwritten=item.overwritten,
            target_renamed=item.target_renamed,
        )
    )


def _execute_same_device_merge_move(
    item: PlannedTransferItem,
    tracker: ProgressTracker,
    cancel_event: threading.Event | None,
    report: TransferReport,
    lock_resolver: FileLockResolver | None = None,
) -> None:
    """Move planned files inside a conditionally merged folder on the same volume in O(1) per file."""
    applied_renames = apply_pre_renames(
        item.pre_renames,
        report,
        cancel_event=cancel_event,
        lock_resolver=lock_resolver,
        operation_label="Mover",
    )
    if applied_renames is None:
        return

    created_any_dir = False
    try:
        for dir_path in item.dir_paths:
            if not dir_path.exists():
                created_any_dir = True
            dir_path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        rollback_pre_renames(applied_renames)
        report.errors.append(format_file_error(item.target, exc))
        return

    if not item.file_tasks:
        tracker.complete_file(item.source.name)
        if item.has_skipped_children and not created_any_dir:
            report.skipped.append(item.source)
            return
    else:
        for src_f, dst_f, f_size, allow_overwrite in item.file_tasks:
            if cancel_event is not None and cancel_event.is_set():
                report.cancelled = True
                return
            try:
                run_with_lock_retry(
                    lambda sf=src_f, df=dst_f, sz=f_size, ov=allow_overwrite: fast_move_file(
                        str(sf),
                        str(df),
                        same_drive=True,
                        replace_existing=ov,
                        size_hint=sz,
                        cancel_event=cancel_event,
                    ),
                    target_path=src_f,
                    secondary_path=dst_f,
                    operation_label="Mover",
                    lock_resolver=lock_resolver,
                    cancel_event=cancel_event,
                )
                tracker.complete_file(src_f.name, bytes_delta=f_size)
            except IOTransferCancelledError:
                report.cancelled = True
                return
            except OSError as exc:
                report.errors.append(format_file_error(src_f, exc))
                return

    if item.has_skipped_children:
        _prune_empty_dirs(item.source)
    else:
        try:
            run_with_lock_retry(
                lambda: remove_tree_robust(item.source),
                target_path=item.source,
                operation_label="Mover",
                lock_resolver=lock_resolver,
                cancel_event=cancel_event,
            )
        except IOTransferCancelledError:
            report.cancelled = True
            return
        except OSError as exc:
            report.errors.append(
                f"'{item.source.name}' se movió pero no se pudo eliminar el origen: {exc.strerror or exc}"
            )
            return

    logger.info(
        "MOVE (same-volume merge) '%s' -> '%s' (files=%d, skipped_children=%s)",
        item.source,
        item.target,
        len(item.file_tasks),
        item.has_skipped_children,
    )
    report.succeeded.append(
        TransferItemResult(
            source=item.source,
            destination=item.target,
            renamed=item.renamed,
            overwritten=item.overwritten,
            target_renamed=item.target_renamed,
        )
    )


def execute_cross_device_move(
    item: PlannedTransferItem,
    tracker: ProgressTracker,
    cancel_event: threading.Event | None,
    worker_count: int,
    report: TransferReport,
    lock_resolver: FileLockResolver | None = None,
) -> None:
    """Copy a tree across drives at 200-300+ MB/s and remove moved source items after full success."""
    if item.is_dir and item.merge_existing_dir and is_same_device(item.source, item.target.parent):
        _execute_same_device_merge_move(
            item,
            tracker,
            cancel_event,
            report,
            lock_resolver=lock_resolver,
        )
        return

    copied_ok = execute_copy_item(
        item=item,
        action=ActionType.MOVE,
        tracker=tracker,
        cancel_event=cancel_event,
        worker_count=worker_count,
        report=report,
        lock_resolver=lock_resolver,
    )
    if not copied_ok:
        return

    if item.is_dir and item.merge_existing_dir and item.has_skipped_children and not item.file_tasks:
        report.skipped.append(item.source)
        return

    try:
        if item.is_dir:
            if item.has_skipped_children:
                # Preserve skipped source files (matching Windows Explorer Move semantics).
                for src_f, _dst_f, _f_size, _allow_ov in item.file_tasks:
                    run_with_lock_retry(
                        lambda sf=src_f: fast_delete_file(str(sf)),
                        target_path=src_f,
                        operation_label="Mover",
                        lock_resolver=lock_resolver,
                        cancel_event=cancel_event,
                    )
                _prune_empty_dirs(item.source)
            else:
                run_with_lock_retry(
                    lambda: remove_tree_robust(item.source),
                    target_path=item.source,
                    operation_label="Mover",
                    lock_resolver=lock_resolver,
                    cancel_event=cancel_event,
                )
        else:
            run_with_lock_retry(
                lambda: fast_delete_file(str(item.source)),
                target_path=item.source,
                operation_label="Mover",
                lock_resolver=lock_resolver,
                cancel_event=cancel_event,
            )
    except IOTransferCancelledError:
        report.cancelled = True
        return
    except PermissionError as exc:
        logger.error("Cross-device move copied but source locked %s: %s", item.source, exc)
        report.errors.append(
            f"'{item.source.name}' se copió pero el origen está bloqueado y no se pudo borrar."
        )
        return
    except OSError as exc:
        logger.error("Cross-device move cleanup failed for %s: %s", item.source, exc)
        report.errors.append(
            f"'{item.source.name}' se copió pero no se pudo eliminar el origen: {exc.strerror or exc}"
        )
        return

    logger.info(
        "MOVE (cross-volume) '%s' -> '%s' (files=%d, bytes=%d, renamed=%s, overwritten=%s)",
        item.source,
        item.target,
        len(item.file_tasks),
        item.total_bytes,
        item.renamed,
        item.overwritten,
    )
    report.succeeded.append(
        TransferItemResult(
            source=item.source,
            destination=item.target,
            renamed=item.renamed,
            overwritten=item.overwritten,
            target_renamed=item.target_renamed,
        )
    )

"""High-speed tiered copy worker powered by ``shared.io_engine`` (200-300+ MB/s)."""

from __future__ import annotations

import errno
import os
import shutil
import stat
import sys
import threading
from pathlib import Path
from typing import Callable
from uuid import uuid4

from src.config.models import ActionType
from src.features.copiar.models import (
    PlannedTransferItem,
    TransferItemResult,
    TransferReport,
)
from src.features.copiar.planner import resolve_collision
from src.shared.io_engine import (
    LARGE_FILE_THRESHOLD_BYTES,
    FileLockResolver,
    IOTransferCancelledError,
    ProgressTracker,
    clear_readonly_attribute,
    fast_copy_file,
    run_tiered_batch,
    run_with_lock_retry,
    to_long_path,
)
from src.utils.logger import get_logger

logger = get_logger("features.copiar.worker")


def format_file_error(src: Path, exc: Exception) -> str:
    """Format an OS/permission error into a clear Spanish message."""
    if isinstance(exc, PermissionError):
        logger.error("Permission/lock error on %s: %s", src, exc)
        return f"'{src.name}' está bloqueado por otro proceso o sin permisos suficientes."
    if isinstance(exc, FileNotFoundError):
        logger.error("Missing path during transfer of %s: %s", src, exc)
        return f"No se encontró '{src.name}' o la unidad dejó de estar disponible."
    if isinstance(exc, OSError):
        if exc.errno == errno.ENOSPC:
            logger.error("Disk ran out of space transferring %s: %s", src, exc)
            return f"Espacio insuficiente en disco al transferir '{src.name}'."
        logger.error("OS error transferring %s: %s", src, exc)
        return f"Error del sistema con '{src.name}': {exc.strerror or exc}"
    logger.error("Unexpected error transferring %s: %s", src, exc)
    return f"No se pudo transferir '{src.name}': {exc}"


def remove_tree_robust(path: Path) -> None:
    """Delete a directory tree even when it contains read-only, hidden, or system files."""
    if not path.exists():
        return

    def _clear_and_retry(func: Callable[[str], object], path_str: str, _exc: object) -> None:
        clear_readonly_attribute(to_long_path(path_str))
        try:
            os.chmod(path_str, stat.S_IWRITE)
        except OSError:
            pass
        func(path_str)

    if sys.version_info >= (3, 12):
        shutil.rmtree(str(path), onexc=_clear_and_retry)
    else:
        shutil.rmtree(str(path), onerror=_clear_and_retry)


def stage_existing_dir_for_replace(target: Path) -> Path | None:
    """Atomically move an existing destination directory aside before replacing it.

    Renaming before writing checks for open file locks inside ``target`` up front
    and allows clean transactional rollback if the transfer fails or is cancelled.
    """
    if not target.exists():
        return None
    if not target.is_dir():
        raise FileExistsError(
            errno.EEXIST, f"El destino no es una carpeta: {target}", str(target)
        )
    staged = target.parent / f".__qs_replace_{uuid4().hex[:10]}_{target.name}"
    target.rename(staged)
    return staged


def restore_staged_dir(staged: Path | None, target: Path) -> None:
    """Roll back a staged destination directory after a failed or cancelled transfer."""
    if staged is None or not staged.exists():
        return
    try:
        if target.exists():
            if target.is_dir():
                remove_tree_robust(target)
            else:
                target.unlink()
        staged.rename(target)
        logger.info("Rolled back staged directory '%s' -> '%s'", staged, target)
    except OSError as exc:
        logger.error("Failed rolling back staged directory '%s' -> '%s': %s", staged, target, exc)


def rollback_pre_renames(applied: list[tuple[Path, Path]]) -> None:
    """Restore any destination items renamed by ``apply_pre_renames`` in reverse order."""
    for original_dst, backup_dst in reversed(applied):
        try:
            if backup_dst.exists() and not original_dst.exists():
                backup_dst.rename(original_dst)
        except OSError as exc:
            logger.error("Failed rolling back rename '%s' -> '%s': %s", backup_dst, original_dst, exc)


def apply_pre_renames(
    pre_renames: list[tuple[Path, Path]],
    report: TransferReport,
    *,
    cancel_event: threading.Event | None = None,
    lock_resolver: FileLockResolver | None = None,
    operation_label: str = "Renombrar destino",
) -> list[tuple[Path, Path]] | None:
    """Apply deferred destination target renames; returns applied pairs or None on error."""
    applied: list[tuple[Path, Path]] = []
    for existing_dst, backup_dst in pre_renames:
        if not existing_dst.exists():
            continue
        final_backup = (
            resolve_collision(
                backup_dst.parent, existing_dst.name, is_dir=existing_dst.is_dir()
            )
            if backup_dst.exists()
            else backup_dst
        )
        try:
            run_with_lock_retry(
                lambda src_p=existing_dst, dst_p=final_backup: src_p.rename(dst_p),
                target_path=existing_dst,
                operation_label=operation_label,
                lock_resolver=lock_resolver,
                cancel_event=cancel_event,
            )
            applied.append((existing_dst, final_backup))
            logger.info("Renamed existing target '%s' -> '%s'", existing_dst, final_backup)
        except IOTransferCancelledError:
            rollback_pre_renames(applied)
            report.cancelled = True
            return None
        except OSError as exc:
            rollback_pre_renames(applied)
            report.errors.append(format_file_error(existing_dst, exc))
            return None
    return applied


def execute_copy_item(
    item: PlannedTransferItem,
    action: ActionType,
    tracker: ProgressTracker,
    cancel_event: threading.Event | None,
    worker_count: int,
    report: TransferReport,
    lock_resolver: FileLockResolver | None = None,
) -> bool:
    """Copy a file or folder tree using tiered parallel small-file + unbuffered large-file I/O.

    Returns True if the copy phase completed with zero errors and was not cancelled.
    """
    op_label = action.display_label

    # Apply deferred destination target renames (RENAME_TARGET / RENAME_OLDER_TARGET)
    # before writing new files so planning never mutates disk on cancel or ENOSPC.
    applied_renames = apply_pre_renames(
        item.pre_renames,
        report,
        cancel_event=cancel_event,
        lock_resolver=lock_resolver,
        operation_label=op_label,
    )
    if applied_renames is None:
        return False

    staged_old: Path | None = None
    if item.replace_existing_dir and item.target.exists():
        try:
            staged_old = run_with_lock_retry(
                lambda: stage_existing_dir_for_replace(item.target),
                target_path=item.target,
                operation_label=op_label,
                lock_resolver=lock_resolver,
                cancel_event=cancel_event,
            )
        except IOTransferCancelledError:
            rollback_pre_renames(applied_renames)
            report.cancelled = True
            return False
        except OSError as exc:
            rollback_pre_renames(applied_renames)
            report.errors.append(format_file_error(item.target, exc))
            return False

    created_any_dir = False
    try:
        for dir_path in item.dir_paths:
            if not dir_path.exists():
                created_any_dir = True
            dir_path.mkdir(parents=True, exist_ok=True)
    except PermissionError as exc:
        logger.error("Permission error creating destination dir %s: %s", item.target, exc)
        restore_staged_dir(staged_old, item.target)
        rollback_pre_renames(applied_renames)
        report.errors.append(
            f"Sin permisos para crear la carpeta '{item.target.name}' en el destino."
        )
        return False
    except OSError as exc:
        logger.error("OS error creating destination dir %s: %s", item.target, exc)
        restore_staged_dir(staged_old, item.target)
        rollback_pre_renames(applied_renames)
        report.errors.append(
            f"No se pudo crear la carpeta '{item.target.name}': {exc.strerror or exc}"
        )
        return False

    tasks = item.file_tasks
    if not tasks:
        tracker.complete_file(item.source.name)
        if item.merge_existing_dir and item.has_skipped_children and not created_any_dir:
            if action is ActionType.COPY:
                report.skipped.append(item.source)
            return True
    else:
        item_errors: list[str] = []
        err_lock = threading.Lock()
        was_cancelled = threading.Event()

        def _copy_one(task: tuple[Path, Path, int, bool]) -> None:
            src_f, dst_f, f_size, allow_overwrite = task
            name = src_f.name
            is_large = f_size >= LARGE_FILE_THRESHOLD_BYTES
            try:
                run_with_lock_retry(
                    lambda: fast_copy_file(
                        str(src_f),
                        str(dst_f),
                        size_hint=f_size,
                        fail_if_exists=not allow_overwrite,
                        cancel_event=cancel_event,
                        on_bytes=(lambda delta, n=name: tracker.add_bytes(delta, n))
                        if is_large
                        else None,
                    ),
                    target_path=dst_f if dst_f.exists() else src_f,
                    secondary_path=src_f if dst_f.exists() else dst_f,
                    operation_label=op_label,
                    lock_resolver=lock_resolver,
                    cancel_event=cancel_event,
                )
                tracker.complete_file(name, bytes_delta=0 if is_large else f_size)
            except IOTransferCancelledError:
                was_cancelled.set()
                raise

        def _handle_err(task: tuple[Path, Path, int, bool], exc: Exception) -> None:
            if isinstance(exc, IOTransferCancelledError):
                was_cancelled.set()
                return
            with err_lock:
                item_errors.append(format_file_error(task[0], exc))

        batch_res = run_tiered_batch(
            tasks,
            size_getter=lambda t: t[2],
            worker_fn=_copy_one,
            on_error=_handle_err,
            cancel_event=cancel_event,
            max_workers=worker_count,
        )

        if (
            batch_res.cancelled
            or was_cancelled.is_set()
            or (cancel_event is not None and cancel_event.is_set())
        ):
            restore_staged_dir(staged_old, item.target)
            report.cancelled = True
            return False

        if item_errors:
            restore_staged_dir(staged_old, item.target)
            report.errors.extend(item_errors)
            return False

    if item.is_dir:
        try:
            shutil.copystat(str(item.source), str(item.target), follow_symlinks=False)
        except OSError:
            pass

    if staged_old is not None:
        try:
            run_with_lock_retry(
                lambda: remove_tree_robust(staged_old),
                target_path=staged_old,
                operation_label=op_label,
                lock_resolver=lock_resolver,
                cancel_event=cancel_event,
            )
        except IOTransferCancelledError:
            report.cancelled = True
            return False
        except OSError as exc:
            logger.error("Failed removing staged replaced dir %s: %s", staged_old, exc)
            report.errors.append(format_file_error(item.target, exc))
            return False

    if action is ActionType.COPY:
        logger.info(
            "COPY '%s' -> '%s' (files=%d, bytes=%d, renamed=%s, overwritten=%s)",
            item.source,
            item.target,
            len(tasks),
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
    return True

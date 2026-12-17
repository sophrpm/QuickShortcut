"""High-speed tiered copy worker powered by ``shared.io_engine`` (200-300+ MB/s)."""

from __future__ import annotations

import errno
import shutil
import threading
from pathlib import Path

from src.config.models import ActionType
from src.features.copiar.models import (
    PlannedTransferItem,
    TransferItemResult,
    TransferReport,
)
from src.features.copiar.planner import resolve_collision
from src.shared.io_engine import (
    LARGE_FILE_THRESHOLD_BYTES,
    IOTransferCancelledError,
    ProgressTracker,
    fast_copy_file,
    run_tiered_batch,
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


def execute_copy_item(
    item: PlannedTransferItem,
    action: ActionType,
    tracker: ProgressTracker,
    cancel_event: threading.Event | None,
    worker_count: int,
    report: TransferReport,
) -> bool:
    """Copy a file or folder tree using tiered parallel small-file + unbuffered large-file I/O.

    Returns True if the copy phase completed with zero errors and was not cancelled.
    """
    # Apply deferred destination target renames (RENAME_TARGET / RENAME_OLDER_TARGET)
    # before writing new files so planning never mutates disk on cancel or ENOSPC.
    for existing_dst, backup_dst in item.pre_renames:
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
            existing_dst.rename(final_backup)
            logger.info("Renamed existing target '%s' -> '%s'", existing_dst, final_backup)
        except OSError as exc:
            report.errors.append(format_file_error(existing_dst, exc))
            return False

    try:
        for dir_path in item.dir_paths:
            dir_path.mkdir(parents=True, exist_ok=True)
    except PermissionError as exc:
        logger.error("Permission error creating destination dir %s: %s", item.target, exc)
        report.errors.append(
            f"Sin permisos para crear la carpeta '{item.target.name}' en el destino."
        )
        return False
    except OSError as exc:
        logger.error("OS error creating destination dir %s: %s", item.target, exc)
        report.errors.append(
            f"No se pudo crear la carpeta '{item.target.name}': {exc.strerror or exc}"
        )
        return False

    tasks = item.file_tasks
    if not tasks:
        tracker.complete_file(item.source.name)
        return True

    item_errors: list[str] = []
    err_lock = threading.Lock()
    was_cancelled = threading.Event()

    def _copy_one(task: tuple[Path, Path, int, bool]) -> None:
        src_f, dst_f, f_size, allow_overwrite = task
        name = src_f.name
        is_large = f_size >= LARGE_FILE_THRESHOLD_BYTES
        try:
            fast_copy_file(
                str(src_f),
                str(dst_f),
                size_hint=f_size,
                fail_if_exists=not allow_overwrite,
                cancel_event=cancel_event,
                on_bytes=(lambda delta, n=name: tracker.add_bytes(delta, n)) if is_large else None,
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
        report.cancelled = True
        return False

    if item_errors:
        report.errors.extend(item_errors)
        return False

    if item.is_dir:
        try:
            shutil.copystat(str(item.source), str(item.target), follow_symlinks=False)
        except OSError:
            pass

    if action is ActionType.COPY:
        logger.info(
            "COPY '%s' -> '%s' (files=%d, bytes=%d, renamed=%s)",
            item.source,
            item.target,
            len(tasks),
            item.total_bytes,
            item.renamed,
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

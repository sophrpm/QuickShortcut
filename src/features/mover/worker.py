"""Mover feature worker: O(1) same-volume rename and cross-volume high-speed move."""

from __future__ import annotations

import shutil
import threading

from src.config.models import ActionType
from src.features.copiar.models import (
    PlannedTransferItem,
    TransferItemResult,
    TransferReport,
)
from src.features.copiar.worker import execute_copy_item
from src.shared.io_engine import ProgressTracker
from src.utils.logger import get_logger

logger = get_logger("features.mover.worker")


def execute_same_device_move(
    item: PlannedTransferItem,
    tracker: ProgressTracker,
    report: TransferReport,
) -> None:
    """Perform an O(1) instant same-volume rename via ``shutil.move``."""
    try:
        shutil.move(str(item.source), str(item.target))
        tracker.complete_file(item.source.name, bytes_delta=item.total_bytes)
        logger.info(
            "MOVE (instant) '%s' -> '%s' (renamed=%s)",
            item.source,
            item.target,
            item.renamed,
        )
        report.succeeded.append(
            TransferItemResult(
                source=item.source,
                destination=item.target,
                renamed=item.renamed,
            )
        )
    except PermissionError as exc:
        logger.error("Permission/lock error on %s: %s", item.source, exc)
        report.errors.append(
            f"'{item.source.name}' está bloqueado por otro proceso o sin permisos suficientes."
        )
    except FileNotFoundError as exc:
        logger.error("Missing path during move of %s: %s", item.source, exc)
        report.errors.append(
            f"No se encontró '{item.source.name}' o la unidad dejó de estar disponible."
        )
    except OSError as exc:
        logger.error("OS error moving %s -> %s: %s", item.source, item.target, exc)
        report.errors.append(
            f"Error del sistema con '{item.source.name}': {exc.strerror or exc}"
        )
    except shutil.Error as exc:
        logger.error("shutil error moving %s -> %s: %s", item.source, item.target, exc)
        report.errors.append(f"No se pudo transferir '{item.source.name}': {exc}")


def execute_cross_device_move(
    item: PlannedTransferItem,
    tracker: ProgressTracker,
    cancel_event: threading.Event | None,
    worker_count: int,
    report: TransferReport,
) -> None:
    """Copy a tree across drives at 200-300+ MB/s and remove the source only after full success."""
    copied_ok = execute_copy_item(
        item=item,
        action=ActionType.MOVE,
        tracker=tracker,
        cancel_event=cancel_event,
        worker_count=worker_count,
        report=report,
    )
    if not copied_ok:
        return

    try:
        if item.is_dir:
            shutil.rmtree(str(item.source))
        else:
            item.source.unlink()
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
        "MOVE (cross-volume) '%s' -> '%s' (files=%d, bytes=%d, renamed=%s)",
        item.source,
        item.target,
        len(item.file_tasks),
        item.total_bytes,
        item.renamed,
    )
    report.succeeded.append(
        TransferItemResult(source=item.source, destination=item.target, renamed=item.renamed)
    )

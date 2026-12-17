"""Transfer validation, collision resolution, Win32 fast tree scanning, and planning."""

from __future__ import annotations

import os
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from src.config.models import ActionType
from src.features.copiar.models import (
    DestinationUnavailableError,
    InsufficientSpaceError,
    PlannedTransferItem,
    TransferReport,
)
from src.shared.io_engine import iter_dir_fast
from src.utils.logger import get_logger

logger = get_logger("features.copiar.planner")


@dataclass(slots=True)
class TransferPlan:
    """Validated transfer plan ready for execution."""

    items: list[PlannedTransferItem]
    required_disk_bytes: int
    total_work_bytes: int
    total_work_files: int


def resolve_collision(destination_dir: Path, name: str, is_dir: bool = False) -> Path:
    """Return a non-colliding destination path without ever overwriting files."""
    candidate = destination_dir / name
    if not candidate.exists():
        return candidate

    if is_dir:
        stem = name
        suffix = ""
    else:
        parsed = Path(name)
        stem = parsed.stem
        suffix = parsed.suffix

    counter = 1
    while True:
        renamed = destination_dir / f"{stem} ({counter}){suffix}"
        if not renamed.exists():
            return renamed
        counter += 1


def reserve_unique_target(
    dest_dir: Path,
    name: str,
    is_dir: bool,
    reserved_lower: set[str],
) -> Path:
    """Reserve a unique collision-free target path within a single transfer batch."""
    candidate = resolve_collision(dest_dir, name, is_dir=is_dir)
    if candidate.name.lower() not in reserved_lower:
        reserved_lower.add(candidate.name.lower())
        return candidate

    stem = name if is_dir else Path(name).stem
    suffix = "" if is_dir else Path(name).suffix
    counter = 1
    while True:
        alt_name = f"{stem} ({counter}){suffix}"
        alt_path = dest_dir / alt_name
        if not alt_path.exists() and alt_name.lower() not in reserved_lower:
            reserved_lower.add(alt_name.lower())
            return alt_path
        counter += 1


def fast_scan_tree(root_path: Path) -> tuple[list[tuple[Path, int]], list[Path], int]:
    """Scan a file or directory tree rapidly using Win32 ``FindFirstFileExW`` (LargeFetch).

    Returns ``(file_entries, subdirs, total_bytes)`` without extra per-file ``stat()`` calls.
    """
    files: list[tuple[Path, int]] = []
    subdirs: list[Path] = []
    total_bytes = 0

    try:
        if root_path.is_symlink() or root_path.is_file():
            size = root_path.stat().st_size if not root_path.is_symlink() else 0
            return [(root_path, size)], [], size
    except OSError:
        return [], [], 0

    stack: list[str] = [str(root_path)]
    while stack:
        current = stack.pop()
        try:
            for entry in iter_dir_fast(current):
                if entry.is_symlink:
                    continue
                if entry.is_dir:
                    subdirs.append(Path(entry.full_path))
                    stack.append(entry.full_path)
                else:
                    files.append((Path(entry.full_path), entry.size))
                    total_bytes += entry.size
        except OSError:
            continue

    return files, subdirs, total_bytes


def compute_path_size(path: Path) -> int:
    """Compute the total size in bytes of a file or directory tree."""
    _files, _dirs, total_bytes = fast_scan_tree(path)
    return total_bytes


def is_same_device(source: Path, destination_dir: Path) -> bool:
    """Determine whether ``source`` and ``destination_dir`` reside on the same volume."""
    try:
        return os.stat(source).st_dev == os.stat(destination_dir).st_dev
    except OSError:
        src_drive = os.path.splitdrive(str(source.resolve()))[0].lower()
        dst_drive = os.path.splitdrive(str(destination_dir.resolve()))[0].lower()
        return bool(src_drive) and src_drive == dst_drive


def validate_destination(destination: str | Path) -> Path:
    """Verify that the destination directory exists and is accessible."""
    dest_path = Path(destination)
    try:
        if not dest_path.exists():
            raise DestinationUnavailableError(dest_path)
        if not dest_path.is_dir():
            raise DestinationUnavailableError(
                dest_path,
                f"La ruta destino no es una carpeta válida: {dest_path}",
            )
    except DestinationUnavailableError:
        raise
    except OSError as exc:
        raise DestinationUnavailableError(
            dest_path,
            f"No se puede acceder a la ruta destino '{dest_path}': {exc.strerror or exc}",
        ) from exc

    return dest_path


def is_self_or_descendant(source_dir: Path, destination_dir: Path) -> bool:
    """Return True if ``destination_dir`` is equal to or inside ``source_dir``."""
    try:
        src_resolved = source_dir.resolve()
        dst_resolved = destination_dir.resolve()
        return dst_resolved == src_resolved or dst_resolved.is_relative_to(src_resolved)
    except OSError:
        return False


def _safe_file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def plan_transfer_batch(
    source_paths: Sequence[Path],
    dest_path: Path,
    action: ActionType,
    report: TransferReport,
    cancel_event: threading.Event | None = None,
) -> TransferPlan:
    """Validate sources, scan trees with Win32 FindFirstFileExW, and check free disk space."""
    planned: list[PlannedTransferItem] = []
    required_disk_bytes = 0
    total_work_bytes = 0
    total_work_files = 0
    reserved_names: set[str] = set()

    for src in source_paths:
        if cancel_event is not None and cancel_event.is_set():
            report.cancelled = True
            return TransferPlan([], 0, 0, 0)

        if not src.exists():
            report.errors.append(
                f"No se encontró '{src.name}' o la unidad dejó de estar disponible."
            )
            continue

        is_dir = src.is_dir()
        if is_dir and is_self_or_descendant(src, dest_path):
            msg = f"No se puede {action.display_label.lower()} '{src.name}' dentro de sí misma."
            logger.warning("Self-transfer rejected for %s -> %s: %s", src, dest_path, msg)
            report.errors.append(msg)
            continue

        if action is ActionType.MOVE:
            try:
                if src.parent.resolve() == dest_path.resolve():
                    logger.info("Skipping move for %s: already inside %s", src, dest_path)
                    report.skipped.append(src)
                    continue
            except OSError:
                pass

        target = reserve_unique_target(dest_path, src.name, is_dir, reserved_names)
        was_renamed = target.name != src.name
        same_dev_move = action is ActionType.MOVE and is_same_device(src, dest_path)

        if same_dev_move:
            size_est = 0 if is_dir else _safe_file_size(src)
            planned.append(
                PlannedTransferItem(
                    source=src,
                    target=target,
                    is_dir=is_dir,
                    renamed=was_renamed,
                    same_device_move=True,
                    file_tasks=[],
                    dir_paths=[],
                    total_bytes=size_est,
                )
            )
            total_work_bytes += size_est
            total_work_files += 1
        else:
            scanned_files, scanned_dirs, item_bytes = fast_scan_tree(src)
            dir_paths: list[Path] = []
            file_tasks: list[tuple[Path, Path, int]] = []
            if is_dir:
                dir_paths.append(target)
                for sub_dir in scanned_dirs:
                    rel = sub_dir.relative_to(src)
                    dir_paths.append(target / rel)
                for file_path, f_size in scanned_files:
                    rel = file_path.relative_to(src)
                    file_tasks.append((file_path, target / rel, f_size))
            else:
                file_tasks.append((src, target, item_bytes))

            planned.append(
                PlannedTransferItem(
                    source=src,
                    target=target,
                    is_dir=is_dir,
                    renamed=was_renamed,
                    same_device_move=False,
                    file_tasks=file_tasks,
                    dir_paths=dir_paths,
                    total_bytes=item_bytes,
                )
            )
            required_disk_bytes += item_bytes
            total_work_bytes += item_bytes
            total_work_files += max(1, len(file_tasks))

    if planned and required_disk_bytes > 0:
        try:
            free_bytes = shutil.disk_usage(dest_path).free
            if required_disk_bytes > free_bytes:
                exc = InsufficientSpaceError(required_disk_bytes, free_bytes, dest_path)
                logger.error("Insufficient disk space: %s", exc)
                report.errors.append(exc.strerror or str(exc))
                return TransferPlan([], required_disk_bytes, 0, 0)
        except OSError as exc:
            logger.warning("Could not inspect disk usage for %s: %s", dest_path, exc)

    return TransferPlan(
        items=planned,
        required_disk_bytes=required_disk_bytes,
        total_work_bytes=total_work_bytes,
        total_work_files=total_work_files,
    )

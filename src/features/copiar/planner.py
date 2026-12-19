"""Transfer validation, collision resolution, Win32 fast tree scanning, and planning."""

from __future__ import annotations

import os
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from src.config.models import ActionType
from src.features.copiar.conflicts import (
    ConflictAction,
    ConflictDecision,
    ConflictResolver,
    ResolvedConflictEffect,
    build_conflict_info,
    evaluate_conflict_policy,
)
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


def _is_same_resolved_path(src: Path, dst: Path) -> bool:
    try:
        return src.resolve() == dst.resolve()
    except OSError:
        return False


class _ConflictSession:
    """Tracks interactive or default conflict decisions across a transfer batch."""

    def __init__(
        self,
        resolver: ConflictResolver | None,
        default_action: ConflictAction,
        action: ActionType = ActionType.COPY,
    ) -> None:
        self._resolver = resolver
        self._default_action = default_action
        self._action = action
        self._remembered: ConflictAction | None = None

    def decide(
        self,
        source: Path,
        destination: Path,
        *,
        is_dir: bool,
        remaining_conflicts: int = 0,
    ) -> ResolvedConflictEffect:
        info = build_conflict_info(
            source,
            destination,
            is_dir=is_dir,
            remaining_conflicts=remaining_conflicts,
            action=self._action,
        )
        if self._remembered is not None:
            return evaluate_conflict_policy(self._remembered, info)
        if self._resolver is None:
            return evaluate_conflict_policy(self._default_action, info)

        decision: ConflictDecision = self._resolver(info)
        if decision.apply_to_all and decision.action is not ConflictAction.CANCEL:
            self._remembered = decision.action
        return evaluate_conflict_policy(decision.action, info)


def _count_remaining_top_conflicts(
    source_paths: Sequence[Path],
    start_idx: int,
    dest_path: Path,
    reserved_lower: set[str],
) -> int:
    """Estimate how many later items in this batch will also collide with existing names."""
    count = 0
    seen_names = set(reserved_lower)
    for later in source_paths[start_idx + 1 :]:
        cand = dest_path / later.name
        key = later.name.lower()
        if cand.exists() or key in seen_names:
            count += 1
        seen_names.add(key)
    return count


def _plan_directory_tree(
    *,
    src: Path,
    target: Path,
    scanned_files: list[tuple[Path, int]],
    scanned_dirs: list[Path],
    replace_existing_dir: bool,
    merge_existing_dir: bool,
    conflicts: _ConflictSession,
    pre_renames: list[tuple[Path, Path]],
    report: TransferReport,
    cancel_event: threading.Event | None,
) -> tuple[list[Path], list[tuple[Path, Path, int, bool]], int, bool, bool, bool, bool]:
    """Build directory creation list and file task list for a directory source.

    Returns ``(dir_paths, file_tasks, item_bytes, any_overwritten, any_target_renamed,
    has_skipped_children, cancelled)``.
    """
    dir_paths: list[Path] = [target]
    file_tasks: list[tuple[Path, Path, int, bool]] = []
    item_bytes = 0
    any_overwritten = replace_existing_dir
    any_target_renamed = False
    has_skipped_children = False
    nested_reserved: dict[Path, set[str]] = {}
    blocked_dir_rel_prefixes: list[Path] = []

    for sub_dir in scanned_dirs:
        rel = sub_dir.relative_to(src)
        dst_sub = target / rel
        if merge_existing_dir and dst_sub.exists() and not dst_sub.is_dir():
            report.errors.append(
                f"No se puede crear la carpeta '{rel}' porque en el destino existe un archivo con ese nombre."
            )
            blocked_dir_rel_prefixes.append(rel)
            has_skipped_children = True
            continue
        dir_paths.append(dst_sub)

    if not merge_existing_dir:
        for file_path, f_size in scanned_files:
            if cancel_event is not None and cancel_event.is_set():
                return [], [], 0, False, False, False, True
            rel = file_path.relative_to(src)
            dst_file = target / rel
            file_tasks.append((file_path, dst_file, f_size, replace_existing_dir))
            item_bytes += f_size
        return (
            dir_paths,
            file_tasks,
            item_bytes,
            any_overwritten,
            any_target_renamed,
            has_skipped_children,
            False,
        )

    nested_collisions = sum(
        1 for fp, _sz in scanned_files if (target / fp.relative_to(src)).exists()
    )
    seen_nested = 0
    for file_path, f_size in scanned_files:
        if cancel_event is not None and cancel_event.is_set():
            return [], [], 0, False, False, False, True
        rel = file_path.relative_to(src)
        if any(rel.is_relative_to(prefix) for prefix in blocked_dir_rel_prefixes):
            has_skipped_children = True
            continue
        dst_file = target / rel
        if dst_file.exists():
            if dst_file.is_dir():
                report.errors.append(
                    f"No se puede sobrescribir '{file_path.name}' porque en el destino existe una carpeta con ese nombre."
                )
                has_skipped_children = True
                continue
            seen_nested += 1
            nested_rem = max(0, nested_collisions - seen_nested)
            sub_effect = conflicts.decide(
                file_path,
                dst_file,
                is_dir=False,
                remaining_conflicts=nested_rem,
            )
            if sub_effect is ResolvedConflictEffect.CANCEL:
                return [], [], 0, False, False, False, True
            if sub_effect is ResolvedConflictEffect.SKIP:
                has_skipped_children = True
                continue
            if sub_effect is ResolvedConflictEffect.OVERWRITE:
                if _is_same_resolved_path(file_path, dst_file):
                    has_skipped_children = True
                    continue
                file_tasks.append((file_path, dst_file, f_size, True))
                item_bytes += f_size
                any_overwritten = True
            elif sub_effect is ResolvedConflictEffect.RENAME_TARGET:
                if _is_same_resolved_path(file_path, dst_file):
                    has_skipped_children = True
                    continue
                parent_res = nested_reserved.setdefault(dst_file.parent, set())
                backup_child = reserve_unique_target(
                    dst_file.parent, dst_file.name, False, parent_res
                )
                pre_renames.append((dst_file, backup_child))
                file_tasks.append((file_path, dst_file, f_size, False))
                item_bytes += f_size
                any_target_renamed = True
            else:
                parent_res = nested_reserved.setdefault(dst_file.parent, set())
                renamed_child = reserve_unique_target(
                    dst_file.parent, dst_file.name, False, parent_res
                )
                file_tasks.append((file_path, renamed_child, f_size, False))
                item_bytes += f_size
        else:
            file_tasks.append((file_path, dst_file, f_size, False))
            item_bytes += f_size

    return (
        dir_paths,
        file_tasks,
        item_bytes,
        any_overwritten,
        any_target_renamed,
        has_skipped_children,
        False,
    )


def plan_transfer_batch(
    source_paths: Sequence[Path],
    dest_path: Path,
    action: ActionType,
    report: TransferReport,
    cancel_event: threading.Event | None = None,
    conflict_resolver: ConflictResolver | None = None,
    default_conflict_action: ConflictAction = ConflictAction.RENAME,
) -> TransferPlan:
    """Validate sources, resolve collisions interactively or via policy, and check disk space."""
    planned: list[PlannedTransferItem] = []
    required_disk_bytes = 0
    total_work_bytes = 0
    total_work_files = 0
    reserved_names: set[str] = set()
    conflicts = _ConflictSession(conflict_resolver, default_conflict_action, action=action)

    for idx, src in enumerate(source_paths):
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

        direct_candidate = dest_path / src.name
        key_lower = src.name.lower()
        has_collision = direct_candidate.exists() or (key_lower in reserved_names)
        allow_overwrite_top = False
        replace_existing_dir = False
        merge_existing_dir = False
        was_renamed = False
        top_target_renamed = False
        pre_renames: list[tuple[Path, Path]] = []

        if not has_collision:
            target = direct_candidate
            reserved_names.add(target.name.lower())
        else:
            remaining = _count_remaining_top_conflicts(
                source_paths, idx, dest_path, reserved_names
            )
            effect = conflicts.decide(
                src,
                direct_candidate,
                is_dir=is_dir,
                remaining_conflicts=remaining,
            )
            if effect is ResolvedConflictEffect.CANCEL:
                report.cancelled = True
                return TransferPlan([], 0, 0, 0)
            if effect is ResolvedConflictEffect.SKIP:
                logger.info("User/policy skipped conflicting item '%s'.", src.name)
                report.skipped.append(src)
                continue
            if effect in (ResolvedConflictEffect.OVERWRITE, ResolvedConflictEffect.MERGE):
                if _is_same_resolved_path(src, direct_candidate):
                    logger.info("Skipped overwriting identical path '%s' onto itself.", src)
                    report.skipped.append(src)
                    continue
                if direct_candidate.exists() and (direct_candidate.is_dir() != is_dir):
                    report.errors.append(
                        f"No se puede sobrescribir '{src.name}' porque en el destino existe "
                        f"{'una carpeta' if direct_candidate.is_dir() else 'un archivo'} con ese nombre."
                    )
                    continue
                if (
                    effect is ResolvedConflictEffect.OVERWRITE
                    and is_dir
                    and direct_candidate.exists()
                    and is_self_or_descendant(direct_candidate, src)
                ):
                    report.errors.append(
                        f"No se puede sobrescribir '{src.name}' porque la carpeta de origen está dentro del destino."
                    )
                    continue
                target = direct_candidate
                reserved_names.add(target.name.lower())
                allow_overwrite_top = effect is ResolvedConflictEffect.OVERWRITE
                replace_existing_dir = effect is ResolvedConflictEffect.OVERWRITE and is_dir
                merge_existing_dir = (
                    effect is ResolvedConflictEffect.MERGE
                    and is_dir
                    and direct_candidate.exists()
                )
            elif effect is ResolvedConflictEffect.RENAME_TARGET:
                if _is_same_resolved_path(src, direct_candidate):
                    report.skipped.append(src)
                    continue
                if direct_candidate.exists():
                    backup_target = reserve_unique_target(
                        dest_path,
                        direct_candidate.name,
                        direct_candidate.is_dir(),
                        reserved_names,
                    )
                    pre_renames.append((direct_candidate, backup_target))
                    target = direct_candidate
                    reserved_names.add(target.name.lower())
                    top_target_renamed = True
                else:
                    target = reserve_unique_target(dest_path, src.name, is_dir, reserved_names)
                    was_renamed = target.name != src.name
            else:
                target = reserve_unique_target(dest_path, src.name, is_dir, reserved_names)
                was_renamed = target.name != src.name

        same_volume = is_same_device(src, dest_path)
        same_dev_move = action is ActionType.MOVE and same_volume and not merge_existing_dir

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
                    overwritten=allow_overwrite_top,
                    pre_renames=pre_renames,
                    target_renamed=top_target_renamed,
                    replace_existing_dir=replace_existing_dir,
                )
            )
            total_work_bytes += size_est
            total_work_files += 1
        else:
            scanned_files, scanned_dirs, _raw_bytes = fast_scan_tree(src)
            if is_dir:
                (
                    dir_paths,
                    file_tasks,
                    item_bytes,
                    any_child_overwritten,
                    nested_target_renamed,
                    has_skipped_children,
                    was_cancelled,
                ) = _plan_directory_tree(
                    src=src,
                    target=target,
                    scanned_files=scanned_files,
                    scanned_dirs=scanned_dirs,
                    replace_existing_dir=replace_existing_dir,
                    merge_existing_dir=merge_existing_dir,
                    conflicts=conflicts,
                    pre_renames=pre_renames,
                    report=report,
                    cancel_event=cancel_event,
                )
                if was_cancelled:
                    report.cancelled = True
                    return TransferPlan([], 0, 0, 0)
                any_target_renamed = top_target_renamed or nested_target_renamed
            else:
                dir_paths = []
                file_tasks = [(src, target, _raw_bytes, allow_overwrite_top)]
                item_bytes = _raw_bytes
                any_child_overwritten = allow_overwrite_top
                any_target_renamed = top_target_renamed
                has_skipped_children = False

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
                    overwritten=any_child_overwritten,
                    pre_renames=pre_renames,
                    target_renamed=any_target_renamed,
                    replace_existing_dir=replace_existing_dir,
                    merge_existing_dir=merge_existing_dir,
                    has_skipped_children=has_skipped_children,
                )
            )
            if not (action is ActionType.MOVE and same_volume):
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

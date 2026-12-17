"""Concurrent Win32 folder comparison, diff planning, and in-memory replanning for Syncer."""

from __future__ import annotations

import hashlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from src.features.syncer.filters import CompiledPatternSet
from src.features.syncer.models import (
    MTIME_TOLERANCE_SEC,
    CompareMode,
    FolderOverviewEntry,
    FolderPair,
    SymlinkMode,
    SyncAction,
    SyncComparisonResult,
    SyncFilter,
    SyncItem,
    SyncMode,
    SyncOptions,
    SyncProgress,
)
from src.features.syncer.state_db import SyncStateDatabase
from src.shared.io_engine import iter_dir_fast

HASH_CHUNK_BYTES = 2 * 1024 * 1024  # 2 MB streaming chunks for SHA-256 comparison
BATCH_EMIT_COUNT = 2000
BATCH_EMIT_INTERVAL_SEC = 0.15
SYNCER_TMP_PREFIX = "~syncer_"


@dataclass(slots=True)
class _FileEntry:
    rel_path: str
    full_path: str
    is_dir: bool
    is_symlink: bool
    size: int
    mtime: float


def sha256_file(path: str | Path, cancel_event: threading.Event | None = None) -> str:
    """Compute SHA-256 hex digest using 2 MB chunks with cancellation support."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                return ""
            chunk = fh.read(HASH_CHUNK_BYTES)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _scan_directory_fast(
    root: str,
    sync_filter: SyncFilter,
    symlink_mode: SymlinkMode,
    cutoff_timestamp: float | None,
    cancel_event: threading.Event | None,
    errors: list[str],
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, _FileEntry]:
    """Recursively scan ``root`` with Win32 ``FindFirstFileExW`` (Basic + LargeFetch)."""
    entries: dict[str, _FileEntry] = {}
    root_path = Path(root)
    if not root_path.exists():
        return entries

    raw_includes = sync_filter.parsed_includes()
    raw_excludes = sync_filter.parsed_excludes()
    inc_matcher = CompiledPatternSet(raw_includes)
    exc_matcher = CompiledPatternSet(raw_excludes) if raw_excludes else None
    has_inc_filter = not inc_matcher.match_all

    min_bytes = sync_filter.min_size_kb * 1024 if sync_filter.min_size_kb is not None else None
    max_bytes = sync_filter.max_size_kb * 1024 if sync_filter.max_size_kb is not None else None
    files_only_include = all(pat.strip().endswith(":") for pat in raw_includes)

    stack: list[tuple[str, str]] = [(str(root_path), "")]
    scanned = 0

    while stack:
        if cancel_event is not None and cancel_event.is_set():
            break
        current_dir, rel_prefix = stack.pop()
        try:
            for fe in iter_dir_fast(current_dir):
                if cancel_event is not None and cancel_event.is_set():
                    break
                name = fe.name
                if name.startswith(SYNCER_TMP_PREFIX) and name.endswith(".tmp"):
                    continue
                if fe.is_symlink and symlink_mode is SymlinkMode.EXCLUDE:
                    continue

                rel = f"{rel_prefix}/{name}" if rel_prefix else name
                name_low = name.lower()
                rel_low = rel.lower()
                is_dir = fe.is_dir
                if is_dir:
                    ext_low = ""
                else:
                    dot_idx = name_low.rfind(".")
                    ext_low = name_low[dot_idx:] if dot_idx > 0 else ""

                if exc_matcher is not None and exc_matcher.matches(
                    rel_low, name_low, ext_low, is_dir
                ):
                    continue

                if is_dir:
                    if not files_only_include:
                        entries[rel_low] = _FileEntry(
                            rel_path=rel,
                            full_path=fe.full_path,
                            is_dir=True,
                            is_symlink=fe.is_symlink,
                            size=0,
                            mtime=fe.mtime,
                        )
                    if not fe.is_symlink or symlink_mode is SymlinkMode.FOLLOW:
                        stack.append((fe.full_path, rel))
                else:
                    if has_inc_filter and not inc_matcher.matches(
                        rel_low, name_low, ext_low, False
                    ):
                        continue
                    if min_bytes is not None and fe.size < min_bytes:
                        continue
                    if max_bytes is not None and fe.size > max_bytes:
                        continue
                    if cutoff_timestamp is not None and fe.mtime < cutoff_timestamp:
                        continue

                    entries[rel_low] = _FileEntry(
                        rel_path=rel,
                        full_path=fe.full_path,
                        is_dir=False,
                        is_symlink=fe.is_symlink,
                        size=fe.size,
                        mtime=fe.mtime,
                    )

                scanned += 1
                if progress_cb is not None and scanned % 1000 == 0:
                    progress_cb(rel)
        except OSError as exc:
            errors.append(f"No se pudo abrir '{current_dir}': {exc.strerror or exc}")

    return entries


def _times_match(
    mtime_a: float,
    mtime_b: float,
    shifts_sec: Sequence[float],
    tolerance_sec: float = MTIME_TOLERANCE_SEC,
) -> bool:
    tol = max(0.0, tolerance_sec)
    diff = abs(mtime_a - mtime_b)
    if diff <= tol:
        return True
    shift_tol = max(tol, 2.0)
    for shift in shifts_sec:
        if abs(diff - shift) <= shift_tol:
            return True
    return False


def _files_match(
    left: _FileEntry,
    right: _FileEntry,
    compare_mode: CompareMode,
    time_shifts_sec: Sequence[float],
    cancel_event: threading.Event | None,
    tolerance_sec: float = MTIME_TOLERANCE_SEC,
) -> bool:
    if left.size != right.size:
        return False
    if compare_mode is CompareMode.SIZE_ONLY:
        return True
    if compare_mode is CompareMode.TIME_AND_SIZE:
        return _times_match(left.mtime, right.mtime, time_shifts_sec, tolerance_sec)
    left_hash = sha256_file(left.full_path, cancel_event)
    right_hash = sha256_file(right.full_path, cancel_event)
    return bool(left_hash) and left_hash == right_hash


def _entry_changed_since_db(
    size: int,
    mtime: float,
    db_rec: tuple[bool, int, float],
    time_shifts_sec: Sequence[float],
    tolerance_sec: float,
) -> bool:
    _was_dir, db_size, db_mtime = db_rec
    if size != db_size:
        return True
    return not _times_match(mtime, db_mtime, time_shifts_sec, tolerance_sec)


def _plan_item_action(
    left: _FileEntry | None,
    right: _FileEntry | None,
    options: SyncOptions,
    time_shifts_sec: Sequence[float],
    cancel_event: threading.Event | None,
    db_rec: tuple[bool, int, float] | None = None,
) -> tuple[SyncAction, str]:
    sync_mode = options.sync_mode
    tol = max(0.0, options.file_time_tolerance_sec)

    if left is None and right is None:
        return SyncAction.SKIP, "Eliminado"

    if left is not None and right is None:
        if sync_mode is SyncMode.MOVE_LEFT_TO_RIGHT:
            return SyncAction.MOVE_RIGHT, "Solo en Ruta A (mover a Ruta B)"
        if sync_mode is SyncMode.CUSTOM:
            return options.custom_rules.left_only, "Solo en Ruta A"
        if sync_mode is SyncMode.TWO_WAY and options.use_sync_database and db_rec is not None:
            if left.is_dir or not _entry_changed_since_db(
                left.size, left.mtime, db_rec, time_shifts_sec, tol
            ):
                return SyncAction.DELETE_LEFT, "Eliminado en Ruta B"
            return SyncAction.CONFLICT, "Editado en Ruta A / eliminado en Ruta B"
        return SyncAction.COPY_RIGHT, "Solo en Ruta A"

    if left is None and right is not None:
        if sync_mode is SyncMode.MIRROR:
            return SyncAction.DELETE_RIGHT, "Solo en Ruta B (Espejo)"
        if sync_mode is SyncMode.TWO_WAY:
            if options.use_sync_database and db_rec is not None:
                if right.is_dir or not _entry_changed_since_db(
                    right.size, right.mtime, db_rec, time_shifts_sec, tol
                ):
                    return SyncAction.DELETE_RIGHT, "Eliminado en Ruta A"
                return SyncAction.CONFLICT, "Editado en Ruta B / eliminado en Ruta A"
            return SyncAction.COPY_LEFT, "Solo en Ruta B"
        if sync_mode is SyncMode.CUSTOM:
            return options.custom_rules.right_only, "Solo en Ruta B"
        return SyncAction.SKIP, "Solo en Ruta B"

    assert left is not None and right is not None
    if left.is_dir and right.is_dir:
        return SyncAction.EQUAL, "Igual"
    if left.is_dir != right.is_dir:
        return SyncAction.CONFLICT, "Conflicto: archivo vs carpeta"

    if _files_match(left, right, options.compare_mode, time_shifts_sec, cancel_event, tol):
        if sync_mode is SyncMode.MOVE_LEFT_TO_RIGHT:
            return SyncAction.MOVE_RIGHT, "Igual (mover y limpiar Ruta A)"
        return SyncAction.EQUAL, "Igual"

    same_size = left.size == right.size
    times_equal = _times_match(left.mtime, right.mtime, time_shifts_sec, tol)
    left_is_newer = (not times_equal) and (left.mtime > right.mtime)
    right_is_newer = (not times_equal) and (right.mtime > left.mtime)

    if options.compare_mode is CompareMode.CONTENT and same_size and times_equal:
        reason = "Contenido distinto (SHA-256)"
    elif same_size and left_is_newer:
        reason = "Mismo tamaño · Ruta A más reciente"
    elif same_size and right_is_newer:
        reason = "Mismo tamaño · Ruta B más reciente"
    elif times_equal and not same_size:
        reason = "Misma fecha · Distinto tamaño"
    elif left_is_newer:
        reason = "Ruta A más reciente"
    elif right_is_newer:
        reason = "Ruta B más reciente"
    else:
        reason = "Diferente"

    if sync_mode is SyncMode.MOVE_LEFT_TO_RIGHT:
        return SyncAction.MOVE_RIGHT, reason
    if sync_mode is SyncMode.MIRROR:
        return SyncAction.UPDATE_RIGHT, reason

    if sync_mode is SyncMode.UPDATE:
        if right_is_newer:
            return SyncAction.SKIP, reason
        return SyncAction.UPDATE_RIGHT, reason

    if sync_mode is SyncMode.CUSTOM:
        if left_is_newer:
            return options.custom_rules.left_newer, reason
        if right_is_newer:
            return options.custom_rules.right_newer, reason
        return SyncAction.CONFLICT, reason

    if options.use_sync_database and db_rec is not None:
        l_changed = _entry_changed_since_db(left.size, left.mtime, db_rec, time_shifts_sec, tol)
        r_changed = _entry_changed_since_db(right.size, right.mtime, db_rec, time_shifts_sec, tol)
        if l_changed and r_changed:
            return SyncAction.CONFLICT, "Modificado en ambas rutas (A y B)"
        if l_changed and not r_changed:
            return SyncAction.UPDATE_RIGHT, reason
        if r_changed and not l_changed:
            return SyncAction.UPDATE_LEFT, reason

    if left_is_newer:
        return SyncAction.UPDATE_RIGHT, reason
    if right_is_newer:
        return SyncAction.UPDATE_LEFT, reason
    return SyncAction.CONFLICT, reason


def replan_comparison_items(
    items: Sequence[SyncItem],
    options: SyncOptions,
    *,
    db_dir: Path | None = None,
) -> None:
    """Re-plan ``SyncItem.action`` in memory (<30 ms for 70k items) when SyncMode/rules change."""
    time_shifts_sec = options.parsed_time_shifts_sec()
    db_cache: dict[tuple[str, str], dict[str, tuple[bool, int, float]]] = {}

    for it in items:
        db_rec: tuple[bool, int, float] | None = None
        if options.sync_mode is SyncMode.TWO_WAY and options.use_sync_database:
            pair_key = (it.left_root, it.right_root)
            if pair_key not in db_cache:
                db_cache[pair_key] = SyncStateDatabase(
                    it.left_root, it.right_root, db_dir=db_dir
                ).load()
            db_rec = db_cache[pair_key].get(it.rel_lower)

        if (
            options.compare_mode is CompareMode.CONTENT
            and it.left_exists
            and it.right_exists
            and not it.is_dir
            and it.diff_reason == "Contenido distinto (SHA-256)"
        ):
            if options.sync_mode is SyncMode.MIRROR:
                it.action = SyncAction.UPDATE_RIGHT
            elif options.sync_mode is SyncMode.MOVE_LEFT_TO_RIGHT:
                it.action = SyncAction.MOVE_RIGHT
            elif options.sync_mode is SyncMode.UPDATE:
                it.action = SyncAction.UPDATE_RIGHT
            else:
                it.action = SyncAction.CONFLICT
            if not it.action.is_actionable:
                it.included = False
            continue

        l_ent = (
            _FileEntry(
                rel_path=it.rel_path,
                full_path=str(it.left_path),
                is_dir=it.is_dir,
                is_symlink=it.is_symlink,
                size=it.left_size,
                mtime=it.left_mtime,
            )
            if it.left_exists
            else None
        )
        r_ent = (
            _FileEntry(
                rel_path=it.rel_path,
                full_path=str(it.right_path),
                is_dir=it.is_dir,
                is_symlink=it.is_symlink,
                size=it.right_size,
                mtime=it.right_mtime,
            )
            if it.right_exists
            else None
        )
        fast_opts = (
            options
            if options.compare_mode is not CompareMode.CONTENT
            else SyncOptions(
                compare_mode=CompareMode.TIME_AND_SIZE,
                sync_mode=options.sync_mode,
                symlink_mode=options.symlink_mode,
                ignore_time_shifts=options.ignore_time_shifts,
                file_time_tolerance_sec=options.file_time_tolerance_sec,
                parallel_ops=options.parallel_ops,
                verify_copied_files=options.verify_copied_files,
                fail_safe_copy=options.fail_safe_copy,
                use_sync_database=options.use_sync_database,
                deletion_mode=options.deletion_mode,
                versioning_folder=options.versioning_folder,
                versioning_naming=options.versioning_naming,
                custom_rules=options.custom_rules,
            )
        )
        action, reason = _plan_item_action(
            l_ent, r_ent, fast_opts, time_shifts_sec, None, db_rec=db_rec
        )
        it.action = action
        it.diff_reason = reason
        if not action.is_actionable:
            it.included = False


def _build_overview(items: Sequence[SyncItem]) -> list[FolderOverviewEntry]:
    buckets: dict[str, list[int]] = {}
    grand_bytes = 0
    for item in items:
        if item.is_dir:
            continue
        folder = item.top_folder
        size = max(item.left_size, item.right_size)
        entry = buckets.get(folder)
        if entry is None:
            buckets[folder] = [1, size]
        else:
            entry[0] += 1
            entry[1] += size
        grand_bytes += size

    result: list[FolderOverviewEntry] = []
    for folder, (count, total_b) in sorted(
        buckets.items(), key=lambda kv: (-kv[1][1], kv[0].lower())
    ):
        pct = (total_b / grand_bytes * 100.0) if grand_bytes > 0 else 0.0
        result.append(
            FolderOverviewEntry(
                folder_name=folder,
                item_count=count,
                total_bytes=total_b,
                percent=pct,
            )
        )
    return result


def compare_folder_pairs(
    pairs: Sequence[FolderPair],
    compare_mode: CompareMode | None = None,
    sync_mode: SyncMode | None = None,
    sync_filter: SyncFilter | None = None,
    *,
    options: SyncOptions | None = None,
    progress_callback: Callable[[SyncProgress], None] | None = None,
    batch_callback: Callable[[list[SyncItem]], None] | None = None,
    cancel_event: threading.Event | None = None,
    db_dir: Path | None = None,
    default_included: bool = False,
) -> SyncComparisonResult:
    """Compare folder pairs concurrently using Win32 fast scan and batched UI streaming."""
    start = time.monotonic()
    opts = options or SyncOptions()
    if compare_mode is not None:
        opts.compare_mode = compare_mode
    if sync_mode is not None:
        opts.sync_mode = sync_mode

    flt = sync_filter or SyncFilter()
    time_shifts_sec = opts.parsed_time_shifts_sec()
    result = SyncComparisonResult()

    cutoff_ts: float | None = None
    if flt.modified_within_days is not None and flt.modified_within_days > 0:
        cutoff_ts = time.time() - (flt.modified_within_days * 86400.0)

    def _emit_scan(rel: str) -> None:
        if progress_callback is not None:
            progress_callback(
                SyncProgress(
                    phase="comparing",
                    items_done=len(result.items),
                    total_items=0,
                    bytes_done=0,
                    total_bytes=0,
                    current_path=rel,
                )
            )

    batch_buf: list[SyncItem] = []
    last_batch_ts = time.monotonic()

    def _flush_batch(force: bool = False) -> None:
        nonlocal last_batch_ts
        if batch_callback is None or not batch_buf:
            return
        now = time.monotonic()
        if (
            force
            or len(batch_buf) >= BATCH_EMIT_COUNT
            or (now - last_batch_ts) >= BATCH_EMIT_INTERVAL_SEC
        ):
            batch_callback(list(batch_buf))
            batch_buf.clear()
            last_batch_ts = now

    for pair_idx, pair in enumerate(pairs):
        if cancel_event is not None and cancel_event.is_set():
            result.cancelled = True
            break

        left_str, right_str = pair.resolved()
        if not left_str or not right_str:
            result.errors.append(
                f"Par #{pair_idx + 1}: debes seleccionar tanto la Ruta A como la Ruta B."
            )
            continue

        left_root = Path(left_str)
        right_root = Path(right_str)
        if not left_root.exists() or not left_root.is_dir():
            result.errors.append(f"La Ruta A no existe o no es accesible: {left_root}")
            continue
        try:
            same_dir = right_root.exists() and left_root.resolve() == right_root.resolve()
        except OSError:
            same_dir = False
        if same_dir:
            result.errors.append(f"Ruta A y Ruta B apuntan a la misma carpeta: {left_root}")
            continue

        left_errs: list[str] = []
        right_errs: list[str] = []
        with ThreadPoolExecutor(max_workers=2) as scan_pool:
            fut_l = scan_pool.submit(
                _scan_directory_fast,
                str(left_root),
                flt,
                opts.symlink_mode,
                cutoff_ts,
                cancel_event,
                left_errs,
                _emit_scan,
            )
            fut_r = scan_pool.submit(
                _scan_directory_fast,
                str(right_root),
                flt,
                opts.symlink_mode,
                cutoff_ts,
                cancel_event,
                right_errs,
                None,
            )
            left_entries = fut_l.result()
            right_entries = fut_r.result()
        result.errors.extend(left_errs)
        result.errors.extend(right_errs)

        if cancel_event is not None and cancel_event.is_set():
            result.cancelled = True
            break

        all_keys = sorted(set(left_entries) | set(right_entries))
        total_keys = len(all_keys)
        left_root_s = str(left_root)
        right_root_s = str(right_root)
        db_entries: dict[str, tuple[bool, int, float]] = (
            SyncStateDatabase(left_root_s, right_root_s, db_dir=db_dir).load()
            if (opts.sync_mode is SyncMode.TWO_WAY and opts.use_sync_database)
            else {}
        )

        for idx, key in enumerate(all_keys):
            if cancel_event is not None and cancel_event.is_set():
                result.cancelled = True
                break
            l_ent = left_entries.get(key)
            r_ent = right_entries.get(key)
            rel_path = l_ent.rel_path if l_ent is not None else r_ent.rel_path  # type: ignore[union-attr]
            is_dir = l_ent.is_dir if l_ent is not None else r_ent.is_dir  # type: ignore[union-attr]
            is_link = l_ent.is_symlink if l_ent is not None else r_ent.is_symlink  # type: ignore[union-attr]

            if l_ent is not None:
                if l_ent.is_dir:
                    result.left_dir_count += 1
                else:
                    result.left_file_count += 1
                    result.left_total_bytes += l_ent.size
            if r_ent is not None:
                if r_ent.is_dir:
                    result.right_dir_count += 1
                else:
                    result.right_file_count += 1
                    result.right_total_bytes += r_ent.size

            action, diff_reason = _plan_item_action(
                l_ent, r_ent, opts, time_shifts_sec, cancel_event, db_rec=db_entries.get(key)
            )
            slash_pos = rel_path.find("/")
            top_folder = rel_path[:slash_pos] if slash_pos != -1 else "(Raíz)"
            if is_dir:
                ext_low = "__dir__"
            else:
                dot_pos = rel_path.rfind(".")
                ext_low = rel_path[dot_pos:].lower() if dot_pos > slash_pos else ""

            sync_item = SyncItem(
                pair_index=pair_idx,
                left_root=left_root_s,
                right_root=right_root_s,
                rel_path=rel_path,
                rel_lower=key,
                top_folder=top_folder,
                ext_lower=ext_low,
                is_dir=is_dir,
                is_symlink=is_link,
                left_exists=l_ent is not None,
                right_exists=r_ent is not None,
                left_size=l_ent.size if l_ent is not None else 0,
                right_size=r_ent.size if r_ent is not None else 0,
                left_mtime=l_ent.mtime if l_ent is not None else 0.0,
                right_mtime=r_ent.mtime if r_ent is not None else 0.0,
                action=action,
                included=(action.is_actionable if default_included else False),
                diff_reason=diff_reason,
            )
            result.items.append(sync_item)
            if batch_callback is not None:
                batch_buf.append(sync_item)
                _flush_batch(force=False)

            if progress_callback is not None and (idx % 2000 == 0 or idx + 1 == total_keys):
                progress_callback(
                    SyncProgress(
                        phase="comparing",
                        items_done=idx + 1,
                        total_items=total_keys,
                        bytes_done=0,
                        total_bytes=0,
                        current_path=rel_path,
                    )
                )

    _flush_batch(force=True)
    result.overview = _build_overview(result.items)
    result.elapsed_seconds = time.monotonic() - start
    return result

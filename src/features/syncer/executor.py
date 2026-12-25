"""High-speed Syncer execution engine powered by ``shared.io_engine`` (200-300+ MB/s)."""

from __future__ import annotations

import ctypes
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Sequence
from uuid import uuid4

from src.features.syncer.comparator import SYNCER_TMP_PREFIX, sha256_file
from src.features.syncer.deletion import (
    archive_to_versioning,
    clear_readonly_if_needed,
    delete_path,
)
from src.features.syncer.models import (
    DeletionMode,
    SymlinkMode,
    SyncAction,
    SyncExecutionReport,
    SyncItem,
    SyncMode,
    SyncOptions,
    SyncProgress,
)
from src.features.syncer.state_db import SyncStateDatabase
from src.shared.io_engine import (
    KERNEL32,
    LARGE_FILE_THRESHOLD_BYTES,
    FileLockResolver,
    IOTransferCancelledError,
    clear_readonly_attribute,
    expand_syncer_macros,
    fast_copy_file,
    fast_delete_file,
    fast_move_file,
    map_win32_error,
    run_tiered_batch,
    run_with_lock_retry,
    to_long_path,
)
from src.shared.io_engine.win32_api import ERROR_ACCESS_DENIED, MOVEFILE_REPLACE_EXISTING
from src.utils.logger import get_logger

logger = get_logger("features.syncer.executor")


def _atomic_replace_win32(tmp_str: str, dst_str: str) -> None:
    if KERNEL32 is None:
        os.replace(tmp_str, dst_str)
        return
    tmp_lp = to_long_path(tmp_str)
    dst_lp = to_long_path(dst_str)
    ctypes.set_last_error(0)
    if KERNEL32.MoveFileExW(tmp_lp, dst_lp, MOVEFILE_REPLACE_EXISTING):
        return
    win_err = ctypes.get_last_error()
    if win_err == ERROR_ACCESS_DENIED:
        clear_readonly_attribute(dst_lp)
        ctypes.set_last_error(0)
        if KERNEL32.MoveFileExW(tmp_lp, dst_lp, MOVEFILE_REPLACE_EXISTING):
            return
        win_err = ctypes.get_last_error()
    raise map_win32_error(win_err, dst_str)


def copy_file_fast(
    src_str: str,
    dst_str: str,
    *,
    overwrite_existing: bool = True,
    size_hint: int = 0,
    symlink_as_link: bool = False,
    is_symlink: bool = False,
    verify: bool = False,
    fail_safe: bool = True,
    cancel_event: threading.Event | None = None,
    on_bytes: Callable[[int], None] | None = None,
    ensure_parent: bool = False,
) -> None:
    """Copy a file at 200-300+ MB/s via ``shared.io_engine`` with atomic fail-safe overwrites."""
    if ensure_parent:
        parent = os.path.dirname(dst_str)
        if parent:
            os.makedirs(parent, exist_ok=True)

    if symlink_as_link and is_symlink:
        dst_p = Path(dst_str)
        if dst_p.exists() or dst_p.is_symlink():
            clear_readonly_if_needed(dst_p)
            dst_p.unlink()
        os.symlink(os.readlink(src_str), dst_str)
        return

    # New file or fail_safe disabled: single direct transfer (zero temp file / zero double AV scan)
    if not overwrite_existing or not fail_safe:
        try:
            fast_copy_file(
                src_str,
                dst_str,
                size_hint=size_hint,
                fail_if_exists=False,
                cancel_event=cancel_event,
                on_bytes=on_bytes,
            )
            if verify and sha256_file(src_str, cancel_event) != sha256_file(dst_str, cancel_event):
                raise OSError(
                    f"Error de verificación SHA-256 tras copiar '{os.path.basename(dst_str)}'."
                )
        except Exception:
            if not overwrite_existing:
                try:
                    fast_delete_file(dst_str)
                except OSError:
                    pass
            raise
        return

    # Overwriting existing file with fail_safe=True: transfer to sibling temp + atomic replace
    dst_dir = os.path.dirname(dst_str)
    tmp_str = os.path.join(dst_dir, f"{SYNCER_TMP_PREFIX}{uuid4().hex[:12]}.tmp")
    try:
        fast_copy_file(
            src_str,
            tmp_str,
            size_hint=size_hint,
            fail_if_exists=False,
            cancel_event=cancel_event,
            on_bytes=on_bytes,
        )
        if verify and sha256_file(src_str, cancel_event) != sha256_file(tmp_str, cancel_event):
            raise OSError(
                f"Error de verificación SHA-256 tras copiar '{os.path.basename(dst_str)}'."
            )
        _atomic_replace_win32(tmp_str, dst_str)
    except Exception:
        try:
            fast_delete_file(tmp_str)
        except OSError:
            pass
        raise


def move_file_fast(
    src_str: str,
    dst_str: str,
    *,
    same_drive: bool,
    overwrite_existing: bool,
    size_hint: int,
    verify: bool = False,
    fail_safe: bool = True,
    cancel_event: threading.Event | None = None,
    on_bytes: Callable[[int], None] | None = None,
) -> None:
    """Move file at maximum speed: O(1) MFT rename on same drive, unbuffered copy+delete cross-drive."""
    if same_drive and not verify:
        fast_move_file(
            src_str,
            dst_str,
            same_drive=True,
            replace_existing=True,
            size_hint=size_hint,
            cancel_event=cancel_event,
            on_bytes=on_bytes,
        )
        return

    copy_file_fast(
        src_str,
        dst_str,
        overwrite_existing=overwrite_existing,
        size_hint=size_hint,
        verify=verify,
        fail_safe=fail_safe,
        cancel_event=cancel_event,
        on_bytes=on_bytes,
    )
    fast_delete_file(src_str)


def execute_sync(
    items: Sequence[SyncItem],
    *,
    use_recycle_bin: bool = True,
    options: SyncOptions | None = None,
    progress_callback: Callable[[SyncProgress], None] | None = None,
    cancel_event: threading.Event | None = None,
    db_dir: Path | None = None,
    lock_resolver: FileLockResolver | None = None,
) -> SyncExecutionReport:
    """Execute all checked actionable ``SyncItem`` entries using tiered 200-300+ MB/s Win32 I/O."""
    start = time.monotonic()
    opts = options or SyncOptions(
        deletion_mode=DeletionMode.RECYCLE_BIN if use_recycle_bin else DeletionMode.PERMANENT
    )
    report = SyncExecutionReport()
    stamp = datetime.now().strftime("%Y-%m-%d %H%M%S")

    versioning_root: Path | None = None
    if opts.deletion_mode is DeletionMode.VERSIONING and opts.versioning_folder.strip():
        versioning_root = Path(expand_syncer_macros(opts.versioning_folder))

    active = [item for item in items if item.included and item.action.is_actionable]

    dir_creates = sorted(
        [
            it
            for it in active
            if it.is_dir
            and it.action in (SyncAction.COPY_RIGHT, SyncAction.MOVE_RIGHT, SyncAction.COPY_LEFT)
        ],
        key=lambda it: len(Path(it.rel_path).parts),
    )
    file_transfers = [
        it
        for it in active
        if not it.is_dir
        and it.action
        in (
            SyncAction.COPY_RIGHT,
            SyncAction.UPDATE_RIGHT,
            SyncAction.MOVE_RIGHT,
            SyncAction.COPY_LEFT,
            SyncAction.UPDATE_LEFT,
        )
    ]
    file_deletes = [
        it
        for it in active
        if not it.is_dir and it.action in (SyncAction.DELETE_RIGHT, SyncAction.DELETE_LEFT)
    ]
    dir_deletes = sorted(
        [
            it
            for it in active
            if it.is_dir and it.action in (SyncAction.DELETE_RIGHT, SyncAction.DELETE_LEFT)
        ],
        key=lambda it: -len(Path(it.rel_path).parts),
    )
    moved_source_dirs = sorted(
        [it for it in active if it.is_dir and it.action is SyncAction.MOVE_RIGHT],
        key=lambda it: -len(Path(it.rel_path).parts),
    )

    total_items = len(dir_creates) + len(file_transfers) + len(file_deletes) + len(dir_deletes)
    total_bytes = sum(it.transfer_bytes for it in file_transfers)
    counter_lock = threading.Lock()
    items_done = 0
    bytes_done = 0
    last_emit = 0.0
    failed_items: set[int] = set()

    def _emit_progress(current_path: str, force: bool = False) -> None:
        nonlocal last_emit
        if progress_callback is None:
            return
        now = time.monotonic()
        if force or (now - last_emit) >= 0.08:
            last_emit = now
            elapsed = max(0.001, now - start)
            progress_callback(
                SyncProgress(
                    phase="syncing",
                    items_done=items_done,
                    total_items=total_items,
                    bytes_done=bytes_done,
                    total_bytes=total_bytes,
                    current_path=current_path,
                    speed_bps=bytes_done / elapsed if bytes_done > 0 else 0.0,
                )
            )

    ensured_dirs: set[str] = set()
    sep = os.sep

    def _join_win(root_s: str, rel_s: str) -> str:
        rel_native = rel_s.replace("/", sep) if "/" in rel_s else rel_s
        if root_s.endswith(sep):
            return root_s + rel_native
        return root_s + sep + rel_native

    # Phase 1: Pre-create ALL needed directories ONCE
    for item in dir_creates:
        if cancel_event is not None and cancel_event.is_set():
            report.cancelled = True
            break
        try:
            target_str = (
                _join_win(item.left_root, item.rel_path)
                if item.action is SyncAction.COPY_LEFT
                else _join_win(item.right_root, item.rel_path)
            )
            os.makedirs(target_str, exist_ok=True)
            ensured_dirs.add(target_str.lower())
            if item.action is SyncAction.MOVE_RIGHT:
                report.moved += 1
            else:
                report.copied += 1
        except OSError as exc:
            failed_items.add(id(item))
            report.errors.append(f"{item.rel_path}: {exc.strerror or exc}")
        items_done += 1
        _emit_progress(item.rel_path)

    if not report.cancelled and file_transfers:
        extra_parents: set[str] = set()
        for it in file_transfers:
            dst_root = (
                it.left_root
                if it.action in (SyncAction.COPY_LEFT, SyncAction.UPDATE_LEFT)
                else it.right_root
            )
            slash = it.rel_path.rfind("/")
            parent_str = _join_win(dst_root, it.rel_path[:slash]) if slash != -1 else dst_root
            p_key = parent_str.lower()
            if p_key not in ensured_dirs:
                extra_parents.add(parent_str)
                ensured_dirs.add(p_key)
        for p_str in sorted(extra_parents, key=len):
            try:
                os.makedirs(p_str, exist_ok=True)
            except OSError:
                pass

    # Phase 2: Adaptive tiered Win32 transfers (parallel small files + low-concurrency unbuffered large files)
    symlink_as_link = opts.symlink_mode is SymlinkMode.AS_LINK
    fail_safe = opts.fail_safe_copy
    verify_copies = opts.verify_copied_files
    use_versioning = opts.deletion_mode is DeletionMode.VERSIONING and versioning_root is not None
    same_drive_cache: dict[tuple[str, str], bool] = {}

    def _is_same_drive_pair(l_root: str, r_root: str) -> bool:
        key = (l_root, r_root)
        cached = same_drive_cache.get(key)
        if cached is not None:
            return cached
        d_l = os.path.splitdrive(l_root)[0].lower()
        d_r = os.path.splitdrive(r_root)[0].lower()
        res = bool(d_l) and d_l == d_r
        same_drive_cache[key] = res
        return res

    def _add_live_bytes(delta: int, rel_path: str) -> None:
        nonlocal bytes_done
        with counter_lock:
            bytes_done += delta
            _emit_progress(rel_path)

    def _transfer_item(item: SyncItem) -> None:
        nonlocal items_done, bytes_done
        act = item.action
        l_str = _join_win(item.left_root, item.rel_path)
        r_str = _join_win(item.right_root, item.rel_path)
        is_large = item.transfer_bytes >= LARGE_FILE_THRESHOLD_BYTES
        live_cb = (
            (lambda d, rp=item.rel_path: _add_live_bytes(d, rp))
            if is_large
            else None
        )
        ver_added = 0

        if act is SyncAction.COPY_RIGHT:
            run_with_lock_retry(
                lambda: copy_file_fast(
                    l_str,
                    r_str,
                    overwrite_existing=False,
                    size_hint=item.left_size,
                    symlink_as_link=symlink_as_link,
                    is_symlink=item.is_symlink,
                    verify=verify_copies,
                    fail_safe=fail_safe,
                    cancel_event=cancel_event,
                    on_bytes=live_cb,
                ),
                target_path=l_str,
                secondary_path=r_str,
                operation_label="Sincronizar (Copiar)",
                lock_resolver=lock_resolver,
                cancel_event=cancel_event,
            )
            delta_b = 0 if is_large else item.left_size
            with counter_lock:
                report.copied += 1
                bytes_done += delta_b
                items_done += 1
                _emit_progress(item.rel_path)
        elif act is SyncAction.UPDATE_RIGHT:
            if use_versioning and versioning_root is not None:
                if archive_to_versioning(
                    Path(r_str), item.rel_path, versioning_root, opts.versioning_naming, stamp
                ):
                    ver_added = 1
            run_with_lock_retry(
                lambda: copy_file_fast(
                    l_str,
                    r_str,
                    overwrite_existing=True,
                    size_hint=item.left_size,
                    symlink_as_link=symlink_as_link,
                    is_symlink=item.is_symlink,
                    verify=verify_copies,
                    fail_safe=fail_safe,
                    cancel_event=cancel_event,
                    on_bytes=live_cb,
                ),
                target_path=r_str,
                secondary_path=l_str,
                operation_label="Sincronizar (Actualizar)",
                lock_resolver=lock_resolver,
                cancel_event=cancel_event,
            )
            delta_b = 0 if is_large else item.left_size
            with counter_lock:
                report.updated += 1
                report.versioned += ver_added
                bytes_done += delta_b
                items_done += 1
                _emit_progress(item.rel_path)
        elif act is SyncAction.MOVE_RIGHT:
            if item.right_exists and use_versioning and versioning_root is not None:
                if archive_to_versioning(
                    Path(r_str), item.rel_path, versioning_root, opts.versioning_naming, stamp
                ):
                    ver_added = 1
            run_with_lock_retry(
                lambda: move_file_fast(
                    l_str,
                    r_str,
                    same_drive=_is_same_drive_pair(item.left_root, item.right_root),
                    overwrite_existing=item.right_exists,
                    size_hint=item.left_size,
                    verify=verify_copies,
                    fail_safe=fail_safe,
                    cancel_event=cancel_event,
                    on_bytes=live_cb,
                ),
                target_path=l_str,
                secondary_path=r_str,
                operation_label="Sincronizar (Mover)",
                lock_resolver=lock_resolver,
                cancel_event=cancel_event,
            )
            delta_b = 0 if is_large else item.left_size
            with counter_lock:
                report.moved += 1
                report.versioned += ver_added
                bytes_done += delta_b
                items_done += 1
                _emit_progress(item.rel_path)
        elif act is SyncAction.COPY_LEFT:
            run_with_lock_retry(
                lambda: copy_file_fast(
                    r_str,
                    l_str,
                    overwrite_existing=False,
                    size_hint=item.right_size,
                    symlink_as_link=symlink_as_link,
                    is_symlink=item.is_symlink,
                    verify=verify_copies,
                    fail_safe=fail_safe,
                    cancel_event=cancel_event,
                    on_bytes=live_cb,
                ),
                target_path=r_str,
                secondary_path=l_str,
                operation_label="Sincronizar (Copiar)",
                lock_resolver=lock_resolver,
                cancel_event=cancel_event,
            )
            delta_b = 0 if is_large else item.right_size
            with counter_lock:
                report.copied += 1
                bytes_done += delta_b
                items_done += 1
                _emit_progress(item.rel_path)
        elif act is SyncAction.UPDATE_LEFT:
            if use_versioning and versioning_root is not None:
                if archive_to_versioning(
                    Path(l_str), item.rel_path, versioning_root, opts.versioning_naming, stamp
                ):
                    ver_added = 1
            run_with_lock_retry(
                lambda: copy_file_fast(
                    r_str,
                    l_str,
                    overwrite_existing=True,
                    size_hint=item.right_size,
                    symlink_as_link=symlink_as_link,
                    is_symlink=item.is_symlink,
                    verify=verify_copies,
                    fail_safe=fail_safe,
                    cancel_event=cancel_event,
                    on_bytes=live_cb,
                ),
                target_path=l_str,
                secondary_path=r_str,
                operation_label="Sincronizar (Actualizar)",
                lock_resolver=lock_resolver,
                cancel_event=cancel_event,
            )
            delta_b = 0 if is_large else item.right_size
            with counter_lock:
                report.updated += 1
                report.versioned += ver_added
                bytes_done += delta_b
                items_done += 1
                _emit_progress(item.rel_path)

    def _on_transfer_error(item: SyncItem, exc: Exception) -> None:
        nonlocal items_done
        if isinstance(exc, IOTransferCancelledError):
            with counter_lock:
                report.cancelled = True
            return
        logger.error("Sync error on %s: %s", item.rel_path, exc)
        with counter_lock:
            failed_items.add(id(item))
            detail = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
            report.errors.append(f"{item.rel_path}: {detail}")
            items_done += 1
            _emit_progress(item.rel_path)

    if not report.cancelled and file_transfers:
        workers = max(1, min(16, opts.parallel_ops, len(file_transfers)))
        batch_res = run_tiered_batch(
            file_transfers,
            size_getter=lambda it: it.transfer_bytes,
            worker_fn=_transfer_item,
            on_error=_on_transfer_error,
            cancel_event=cancel_event,
            max_workers=workers,
        )
        if batch_res.cancelled:
            report.cancelled = True

    # Phase 3: Deletions (files first, then directories deep -> shallow)
    if not report.cancelled:
        for item in [*file_deletes, *dir_deletes]:
            if cancel_event is not None and cancel_event.is_set():
                report.cancelled = True
                break
            try:
                target_str = (
                    _join_win(item.left_root, item.rel_path)
                    if item.action is SyncAction.DELETE_LEFT
                    else _join_win(item.right_root, item.rel_path)
                )
                if not item.is_dir and opts.deletion_mode is DeletionMode.PERMANENT:
                    run_with_lock_retry(
                        lambda ts=target_str: fast_delete_file(ts),
                        target_path=target_str,
                        operation_label="Sincronizar (Eliminar)",
                        lock_resolver=lock_resolver,
                        cancel_event=cancel_event,
                    )
                    versioned = False
                else:
                    versioned = run_with_lock_retry(
                        lambda ts=target_str, rp=item.rel_path: delete_path(
                            Path(ts),
                            rp,
                            opts.deletion_mode,
                            versioning_root,
                            opts.versioning_naming,
                            stamp,
                        ),
                        target_path=target_str,
                        operation_label="Sincronizar (Eliminar)",
                        lock_resolver=lock_resolver,
                        cancel_event=cancel_event,
                    )
                report.deleted += 1
                if versioned:
                    report.versioned += 1
            except IOTransferCancelledError:
                report.cancelled = True
                break
            except OSError as exc:
                failed_items.add(id(item))
                report.errors.append(f"{item.rel_path}: {exc.strerror or exc}")
            items_done += 1
            _emit_progress(item.rel_path)

    # Phase 4: Clean up now-empty source directories in MOVE mode
    if not report.cancelled:
        for dir_item in moved_source_dirs:
            try:
                if dir_item.left_path.exists() and not any(dir_item.left_path.iterdir()):
                    dir_item.left_path.rmdir()
            except OSError:
                pass

    # Phase 5: Update Two-Way state database in memory
    if (
        not report.cancelled
        and opts.sync_mode is SyncMode.TWO_WAY
        and opts.use_sync_database
        and items
    ):
        by_pair: dict[tuple[str, str], dict[str, tuple[bool, int, float]]] = {}
        for it in items:
            if id(it) in failed_items:
                continue
            pair_key = (it.left_root, it.right_root)
            if pair_key not in by_pair:
                by_pair[pair_key] = SyncStateDatabase(
                    it.left_root, it.right_root, db_dir=db_dir
                ).load()
            snap = by_pair[pair_key]
            act = it.action
            if act is SyncAction.EQUAL:
                snap[it.rel_lower] = (
                    (True, 0, 0.0) if it.is_dir else (False, it.left_size, it.left_mtime)
                )
            elif it.included and act in (SyncAction.COPY_RIGHT, SyncAction.UPDATE_RIGHT):
                snap[it.rel_lower] = (
                    (True, 0, 0.0) if it.is_dir else (False, it.left_size, it.left_mtime)
                )
            elif it.included and act in (SyncAction.COPY_LEFT, SyncAction.UPDATE_LEFT):
                snap[it.rel_lower] = (
                    (True, 0, 0.0) if it.is_dir else (False, it.right_size, it.right_mtime)
                )
            elif it.included and act in (SyncAction.DELETE_RIGHT, SyncAction.DELETE_LEFT):
                snap.pop(it.rel_lower, None)

        for (l_root, r_root), snap in by_pair.items():
            SyncStateDatabase(l_root, r_root, db_dir=db_dir).save(snap)

    report.bytes_transferred = bytes_done
    report.elapsed_seconds = time.monotonic() - start
    if progress_callback is not None:
        progress_callback(
            SyncProgress(
                phase="cancelled" if report.cancelled else "done",
                items_done=items_done,
                total_items=total_items,
                bytes_done=bytes_done,
                total_bytes=total_bytes,
                current_path="",
                speed_bps=(bytes_done / report.elapsed_seconds)
                if report.elapsed_seconds > 0
                else 0.0,
            )
        )
    logger.info("Syncer finished: %s", report.format_summary())
    return report

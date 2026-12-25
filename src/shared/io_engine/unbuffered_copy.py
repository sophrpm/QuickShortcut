"""High-speed 200-300+ MB/s Win32 file copy, move, and delete primitives.

Architecture inspired by FastCopy and Microsoft Win32 File Buffering guidelines:
- **Small files (< 4 MB)**: single kernel-level ``CopyFileW`` C call with zero
  Python progress callbacks and zero GIL contention (ideal for parallel threads).
- **Large files (>= 4 MB)**: **Double-buffered unbuffered I/O pipeline** using
  ``CreateFileW(FILE_FLAG_NO_BUFFERING | FILE_FLAG_SEQUENTIAL_SCAN)``, two 8 MB
  OS page-aligned ``VirtualAlloc`` buffers (concurrent reader + writer threads),
  contiguous NTFS cluster pre-allocation via ``SetFileInformationByHandle(FileAllocationInfo)``,
  exact EOF truncation via ``FileEndOfFileInfo``, and exact ``SetFileTime`` preservation.
  - Bypasses the Windows System Cache (prevents RAM eviction & cache write-back stalls).
  - Emits progress once per 8 MB block (~38 Python calls/sec at 300 MB/s vs ~5,000/sec
    with ``CopyFileExW`` 64 KB callbacks).
  - Transparently falls back to ``CopyFileExW(..., COPY_FILE_NO_BUFFERING)`` or
    8 MB buffered Python streaming on virtual/cloud/compressed filesystems.
"""

from __future__ import annotations

import atexit
import ctypes
import os
import queue
import shutil
import threading
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable

from src.shared.io_engine.formatting import to_long_path
from src.shared.io_engine.win32_api import (
    COPY_FILE_ALLOW_DECRYPTED_DESTINATION,
    COPY_FILE_ENABLE_SPARSE_COPY,
    COPY_FILE_FAIL_IF_EXISTS,
    COPY_FILE_NO_BUFFERING,
    COPYFILE2_EXTENDED_PARAMETERS,
    CREATE_ALWAYS,
    CREATE_NEW,
    ERROR_ACCESS_DENIED,
    ERROR_FILE_NOT_FOUND,
    ERROR_LOCK_VIOLATION,
    ERROR_REQUEST_ABORTED,
    ERROR_SHARING_VIOLATION,
    FILE_ALLOCATION_INFO,
    FILE_ALLOCATION_INFO_CLASS,
    FILE_ATTRIBUTE_HIDDEN,
    FILE_ATTRIBUTE_NORMAL,
    FILE_ATTRIBUTE_READONLY,
    FILE_ATTRIBUTE_SYSTEM,
    FILE_END_OF_FILE_INFO,
    FILE_END_OF_FILE_INFO_CLASS,
    FILE_FLAG_NO_BUFFERING,
    FILE_FLAG_SEQUENTIAL_SCAN,
    FILE_SHARE_DELETE,
    FILE_SHARE_READ,
    FILE_SHARE_WRITE,
    FILETIME,
    GENERIC_READ,
    GENERIC_WRITE,
    INVALID_FILE_ATTRIBUTES,
    INVALID_HANDLE_VALUE,
    KERNEL32,
    LPPROGRESS_ROUTINE,
    MEM_COMMIT,
    MEM_RELEASE,
    MEM_RESERVE,
    MOVEFILE_REPLACE_EXISTING,
    OPEN_EXISTING,
    PAGE_READWRITE,
    PROGRESS_CANCEL,
    PROGRESS_CONTINUE,
    IOTransferCancelledError,
    clear_readonly_attribute,
    get_sector_alignment,
    map_win32_error,
)
from src.utils.logger import get_logger

logger = get_logger("shared.io_engine.unbuffered_copy")

# Thresholds tuned for 200-300+ MB/s on SSD/NVMe and fast USB 3.x drives.
LARGE_FILE_THRESHOLD_BYTES = 4 * 1024 * 1024  # >= 4 MB -> unbuffered double-buffered pipeline
UNBUFFERED_BUFFER_BYTES = 8 * 1024 * 1024  # 8 MB per page-aligned ring slot (16 MB double buffer)
FALLBACK_STREAM_BUFFER_BYTES = 8 * 1024 * 1024  # 8 MB buffered Python fallback


@dataclass(frozen=True, slots=True)
class FastIOConfig:
    """Tunable parameters for the high-throughput file copy/move engine."""

    large_file_threshold: int = LARGE_FILE_THRESHOLD_BYTES
    unbuffered_chunk_size: int = UNBUFFERED_BUFFER_BYTES
    use_unbuffered_pipeline: bool = True
    preallocate_destination: bool = True


DEFAULT_IO_CONFIG = FastIOConfig()


class _AlignedBufferPool:
    """Thread-safe pool of page-aligned ``VirtualAlloc`` buffers eliminating per-file page faults.

    Allocating and freeing 16 MB via ``VirtualAlloc``/``VirtualFree`` on every large file
    triggers ~4,096 kernel zero-page faults per file. Pooling up to 4 reusable buffers per
    chunk size keeps memory warm across consecutive large-file copies while bounding RAM usage.
    """

    def __init__(self, max_per_size: int = 4) -> None:
        self._max_per_size = max_per_size
        self._lock = threading.Lock()
        self._buckets: dict[int, list[int]] = {}

    def acquire(self, size: int) -> int:
        if KERNEL32 is None:
            return 0
        with self._lock:
            bucket = self._buckets.get(size)
            if bucket:
                return bucket.pop()
        ptr = KERNEL32.VirtualAlloc(None, size, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE)
        return int(ptr) if ptr else 0

    def release(self, size: int, ptr: int) -> None:
        if not ptr or KERNEL32 is None:
            return
        with self._lock:
            bucket = self._buckets.setdefault(size, [])
            if len(bucket) < self._max_per_size:
                bucket.append(ptr)
                return
        KERNEL32.VirtualFree(ptr, 0, MEM_RELEASE)

    def clear(self) -> None:
        if KERNEL32 is None:
            return
        with self._lock:
            all_ptrs = [ptr for bucket in self._buckets.values() for ptr in bucket]
            self._buckets.clear()
        for ptr in all_ptrs:
            try:
                KERNEL32.VirtualFree(ptr, 0, MEM_RELEASE)
            except OSError:
                pass


_BUFFER_POOL = _AlignedBufferPool(max_per_size=4)
atexit.register(_BUFFER_POOL.clear)


def _align_up(value: int, alignment: int) -> int:
    """Round ``value`` up to the nearest multiple of power-of-two ``alignment``."""
    return (value + alignment - 1) & ~(alignment - 1)


def _open_unbuffered_pair(
    src_lp: str,
    dst_lp: str,
    *,
    fail_if_exists: bool,
) -> tuple[int, int]:
    """Open source and destination Win32 handles with ``FILE_FLAG_NO_BUFFERING``."""
    assert KERNEL32 is not None

    src_flags = FILE_FLAG_NO_BUFFERING | FILE_FLAG_SEQUENTIAL_SCAN
    ctypes.set_last_error(0)
    h_src = KERNEL32.CreateFileW(
        src_lp,
        GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        None,
        OPEN_EXISTING,
        src_flags,
        None,
    )
    if not h_src or h_src == INVALID_HANDLE_VALUE:
        raise map_win32_error(ctypes.get_last_error(), src_lp)

    disposition = CREATE_NEW if fail_if_exists else CREATE_ALWAYS
    dst_flags = FILE_FLAG_NO_BUFFERING | FILE_FLAG_SEQUENTIAL_SCAN | FILE_ATTRIBUTE_NORMAL
    ctypes.set_last_error(0)
    h_dst = KERNEL32.CreateFileW(
        dst_lp,
        GENERIC_WRITE,
        0,
        None,
        disposition,
        dst_flags,
        None,
    )
    if (not h_dst or h_dst == INVALID_HANDLE_VALUE) and not fail_if_exists:
        win_err = ctypes.get_last_error()
        if win_err == ERROR_ACCESS_DENIED:
            clear_readonly_attribute(dst_lp)
            ctypes.set_last_error(0)
            h_dst = KERNEL32.CreateFileW(
                dst_lp,
                GENERIC_WRITE,
                0,
                None,
                disposition,
                dst_flags,
                None,
            )

    if not h_dst or h_dst == INVALID_HANDLE_VALUE:
        err = ctypes.get_last_error()
        KERNEL32.CloseHandle(h_src)
        raise map_win32_error(err, dst_lp)

    return int(h_src), int(h_dst)


def _truncate_and_stamp_handle(
    h_dst: int,
    dst_lp: str,
    exact_size: int,
    ft_create: FILETIME,
    ft_access: FILETIME,
    ft_write: FILETIME,
    has_times: bool,
) -> bool:
    """Set exact EOF on ``h_dst`` (or reopen buffered if driver rejects unbuffered EOF)."""
    assert KERNEL32 is not None
    eof_info = FILE_END_OF_FILE_INFO(EndOfFile=exact_size)
    eof_ok = bool(
        KERNEL32.SetFileInformationByHandle(
            h_dst,
            FILE_END_OF_FILE_INFO_CLASS,
            ctypes.byref(eof_info),
            ctypes.sizeof(eof_info),
        )
    )
    if eof_ok:
        if has_times:
            KERNEL32.SetFileTime(
                h_dst,
                ctypes.byref(ft_create),
                ctypes.byref(ft_access),
                ctypes.byref(ft_write),
            )
        return True

    # Fallback for filesystems that disallow SetFileInformationByHandle(EndOfFile) on NO_BUFFERING handles.
    KERNEL32.CloseHandle(h_dst)
    h_buf = KERNEL32.CreateFileW(
        dst_lp,
        GENERIC_WRITE,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        None,
        OPEN_EXISTING,
        FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if not h_buf or h_buf == INVALID_HANDLE_VALUE:
        return False
    try:
        if KERNEL32.SetFilePointerEx(h_buf, exact_size, None, 0):
            KERNEL32.SetEndOfFile(h_buf)
        if has_times:
            KERNEL32.SetFileTime(
                h_buf,
                ctypes.byref(ft_create),
                ctypes.byref(ft_access),
                ctypes.byref(ft_write),
            )
        return True
    finally:
        KERNEL32.CloseHandle(h_buf)


def copy_file_unbuffered_pipelined(
    src_str: str,
    dst_str: str,
    *,
    fail_if_exists: bool = False,
    cancel_event: threading.Event | None = None,
    on_bytes: Callable[[int], None] | None = None,
    config: FastIOConfig = DEFAULT_IO_CONFIG,
) -> bool:
    """Copy a large file at 200-300+ MB/s via double-buffered ``FILE_FLAG_NO_BUFFERING`` I/O.

    Uses two OS page-aligned ``VirtualAlloc`` buffers (8 MB each by default) so one
    thread reads the next 8 MB chunk while the writer flushes the previous 8 MB chunk
    directly to storage without polluting Windows System Cache.

    Returns:
        True if completed successfully; False if the filesystem does not support
        unbuffered I/O cleanly and the caller should fall back to ``CopyFileExW``.
    """
    if KERNEL32 is None:
        return False

    src_lp = to_long_path(src_str)
    dst_lp = to_long_path(dst_str)
    sector_align = get_sector_alignment(dst_str)
    chunk_bytes = _align_up(max(sector_align, config.unbuffered_chunk_size), sector_align)

    src_attrs = int(KERNEL32.GetFileAttributesW(src_lp))

    h_src, h_dst = _open_unbuffered_pair(src_lp, dst_lp, fail_if_exists=fail_if_exists)
    dst_closed = False

    file_size_c = ctypes.c_int64(0)
    if not KERNEL32.GetFileSizeEx(h_src, ctypes.byref(file_size_c)):
        KERNEL32.CloseHandle(h_src)
        KERNEL32.CloseHandle(h_dst)
        return False
    exact_size = int(file_size_c.value)

    # Size pooled buffers proportionally for medium-large files (4-8 MB) to avoid over-allocation
    if 0 < exact_size < chunk_bytes:
        half_chunk = _align_up(max(sector_align, chunk_bytes // 2), sector_align)
        if exact_size <= half_chunk:
            chunk_bytes = half_chunk

    # Acquire 2 page-aligned buffers from the reusable VirtualAlloc pool (zero page-faults on reuse)
    buf_a = _BUFFER_POOL.acquire(chunk_bytes)
    buf_b = _BUFFER_POOL.acquire(chunk_bytes)
    if not buf_a or not buf_b:
        if buf_a:
            _BUFFER_POOL.release(chunk_bytes, buf_a)
        if buf_b:
            _BUFFER_POOL.release(chunk_bytes, buf_b)
        KERNEL32.CloseHandle(h_src)
        KERNEL32.CloseHandle(h_dst)
        return False

    completed = False
    try:
        ft_create, ft_access, ft_write = FILETIME(), FILETIME(), FILETIME()
        has_times = bool(
            KERNEL32.GetFileTime(
                h_src,
                ctypes.byref(ft_create),
                ctypes.byref(ft_access),
                ctypes.byref(ft_write),
            )
        )

        # Pre-allocate contiguous disk clusters to avoid NTFS fragmentation
        if config.preallocate_destination and exact_size > 0:
            alloc_info = FILE_ALLOCATION_INFO(
                AllocationSize=_align_up(exact_size, sector_align)
            )
            KERNEL32.SetFileInformationByHandle(
                h_dst,
                FILE_ALLOCATION_INFO_CLASS,
                ctypes.byref(alloc_info),
                ctypes.sizeof(alloc_info),
            )

        # Double-buffer pipeline: reader fills free buffer while writer drains ready buffer
        free_q: queue.Queue[int] = queue.Queue(maxsize=2)
        ready_q: queue.Queue[tuple[int, int] | None] = queue.Queue(maxsize=2)
        free_q.put(int(buf_a))
        free_q.put(int(buf_b))

        reader_error: list[Exception] = []
        stop_reader = threading.Event()

        def _reader_thread() -> None:
            bytes_read = wintypes.DWORD(0)
            try:
                while not stop_reader.is_set():
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    buf_ptr = free_q.get()
                    if stop_reader.is_set():
                        break
                    ctypes.set_last_error(0)
                    ok = KERNEL32.ReadFile(
                        h_src,
                        buf_ptr,
                        chunk_bytes,
                        ctypes.byref(bytes_read),
                        None,
                    )
                    if not ok:
                        win_err = ctypes.get_last_error()
                        reader_error.append(map_win32_error(win_err, src_str))
                        break
                    n_read = int(bytes_read.value)
                    if n_read == 0:
                        break
                    ready_q.put((buf_ptr, n_read))
            finally:
                ready_q.put(None)

        reader = threading.Thread(target=_reader_thread, name="FastIOReader", daemon=True)
        reader.start()

        total_written_logical = 0
        bytes_written = wintypes.DWORD(0)
        try:
            while True:
                item = ready_q.get()
                if item is None:
                    break
                buf_ptr, n_read = item
                if cancel_event is not None and cancel_event.is_set():
                    stop_reader.set()
                    free_q.put(buf_ptr)
                    raise IOTransferCancelledError("Transferencia cancelada por el usuario.")

                write_len = _align_up(n_read, sector_align)
                ctypes.set_last_error(0)
                ok = KERNEL32.WriteFile(
                    h_dst,
                    buf_ptr,
                    write_len,
                    ctypes.byref(bytes_written),
                    None,
                )
                free_q.put(buf_ptr)
                if not ok:
                    stop_reader.set()
                    raise map_win32_error(ctypes.get_last_error(), dst_str)

                total_written_logical += n_read
                if on_bytes is not None:
                    on_bytes(n_read)
        except BaseException:
            stop_reader.set()
            try:
                free_q.put_nowait(int(buf_a))
            except queue.Full:
                pass
            reader.join(timeout=5.0)
            raise

        reader.join(timeout=5.0)
        if cancel_event is not None and cancel_event.is_set():
            raise IOTransferCancelledError("Transferencia cancelada por el usuario.")
        if reader_error:
            raise reader_error[0]

        final_size = exact_size if total_written_logical == exact_size else total_written_logical
        if not _truncate_and_stamp_handle(
            h_dst,
            dst_lp,
            final_size,
            ft_create,
            ft_access,
            ft_write,
            has_times,
        ):
            dst_closed = True
            return False

        # Close handles before setting file attributes (e.g., hidden/archive)
        KERNEL32.CloseHandle(h_dst)
        dst_closed = True

        if src_attrs != INVALID_FILE_ATTRIBUTES:
            # Preserve standard file attributes (keep destination writable if readonly wasn't requested)
            keep_mask = FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM | FILE_ATTRIBUTE_READONLY
            preserved = src_attrs & keep_mask
            if preserved:
                KERNEL32.SetFileAttributesW(dst_lp, preserved)

        completed = True
        return True
    finally:
        KERNEL32.CloseHandle(h_src)
        if not dst_closed:
            KERNEL32.CloseHandle(h_dst)
        _BUFFER_POOL.release(chunk_bytes, buf_a)
        _BUFFER_POOL.release(chunk_bytes, buf_b)
        if not completed:
            try:
                fast_delete_file(dst_str)
            except OSError:
                pass


def _copy_file2_win32(
    src_str: str,
    dst_str: str,
    *,
    fail_if_exists: bool,
    no_buffering: bool,
    cancel_event: threading.Event | None,
    size_hint: int,
    on_bytes: Callable[[int], None] | None,
) -> bool:
    """Modern Windows 10/11 ``kernel32.CopyFile2`` leveraging ODX/offload and sparse copy."""
    if KERNEL32 is None or not hasattr(KERNEL32, "CopyFile2"):
        return False
    if cancel_event is not None and cancel_event.is_set():
        raise IOTransferCancelledError("Transferencia cancelada por el usuario.")

    src_lp = to_long_path(src_str)
    dst_lp = to_long_path(dst_str)
    flags = COPY_FILE_ALLOW_DECRYPTED_DESTINATION | COPY_FILE_ENABLE_SPARSE_COPY
    if fail_if_exists:
        flags |= COPY_FILE_FAIL_IF_EXISTS
    if no_buffering:
        flags |= COPY_FILE_NO_BUFFERING

    cancel_flag = wintypes.BOOL(0)
    params = COPYFILE2_EXTENDED_PARAMETERS(
        dwSize=ctypes.sizeof(COPYFILE2_EXTENDED_PARAMETERS),
        dwCopyFlags=flags,
        pfCancel=ctypes.pointer(cancel_flag),
        pProgressRoutine=None,
        pvCallbackContext=None,
    )

    hr = int(KERNEL32.CopyFile2(src_lp, dst_lp, ctypes.byref(params)))
    if hr != 0 and (flags & COPY_FILE_ENABLE_SPARSE_COPY):
        # Older Windows builds before Win11 22H2 may reject COPY_FILE_ENABLE_SPARSE_COPY (E_INVALIDARG).
        params.dwCopyFlags = flags & ~COPY_FILE_ENABLE_SPARSE_COPY
        hr = int(KERNEL32.CopyFile2(src_lp, dst_lp, ctypes.byref(params)))

    if hr == 0:
        if on_bytes is not None and size_hint > 0:
            on_bytes(size_hint)
        return True

    win_err = (hr & 0xFFFF) if (hr & 0xFFFF0000) == 0x80070000 else 0
    if win_err == ERROR_ACCESS_DENIED and not fail_if_exists:
        clear_readonly_attribute(dst_lp)
        hr = int(KERNEL32.CopyFile2(src_lp, dst_lp, ctypes.byref(params)))
        if hr == 0:
            if on_bytes is not None and size_hint > 0:
                on_bytes(size_hint)
            return True
        win_err = (hr & 0xFFFF) if (hr & 0xFFFF0000) == 0x80070000 else 0

    if win_err == ERROR_REQUEST_ABORTED or (cancel_event is not None and cancel_event.is_set()):
        raise IOTransferCancelledError("Transferencia cancelada por el usuario.")
    if win_err in (
        ERROR_ACCESS_DENIED,
        ERROR_FILE_NOT_FOUND,
        ERROR_SHARING_VIOLATION,
        ERROR_LOCK_VIOLATION,
    ):
        raise map_win32_error(win_err, dst_str)
    return False


def _copy_file_ex_win32(
    src_str: str,
    dst_str: str,
    *,
    fail_if_exists: bool,
    no_buffering: bool,
    cancel_event: threading.Event | None,
    on_bytes: Callable[[int], None] | None,
) -> bool:
    """Native ``CopyFileExW`` copy with optional ``COPY_FILE_NO_BUFFERING`` and throttled progress."""
    if KERNEL32 is None:
        return False

    src_lp = to_long_path(src_str)
    dst_lp = to_long_path(dst_str)
    flags = COPY_FILE_ALLOW_DECRYPTED_DESTINATION
    if fail_if_exists:
        flags |= COPY_FILE_FAIL_IF_EXISTS
    if no_buffering:
        flags |= COPY_FILE_NO_BUFFERING

    last_transferred = 0
    pending_bytes = 0
    cancel_flag = wintypes.BOOL(0)
    # Throttle callback dispatch to every >= 2 MB to avoid GIL/lock thrashing
    report_stride = 2 * 1024 * 1024

    progress_cb: object = LPPROGRESS_ROUTINE(0)
    if on_bytes is not None or cancel_event is not None:

        @LPPROGRESS_ROUTINE
        def _cb(
            _total_size: int,
            total_transferred: int,
            _stream_size: int,
            _stream_transferred: int,
            _stream_num: int,
            _reason: int,
            _h_src: int,
            _h_dst: int,
            _data: int,
        ) -> int:
            nonlocal last_transferred, pending_bytes
            if cancel_event is not None and cancel_event.is_set():
                cancel_flag.value = 1
                return PROGRESS_CANCEL
            delta = total_transferred - last_transferred
            if delta > 0:
                last_transferred = total_transferred
                pending_bytes += delta
                if on_bytes is not None and (
                    pending_bytes >= report_stride or total_transferred >= _total_size
                ):
                    on_bytes(pending_bytes)
                    pending_bytes = 0
            return PROGRESS_CONTINUE

        progress_cb = _cb

    ctypes.set_last_error(0)
    ok = KERNEL32.CopyFileExW(
        src_lp,
        dst_lp,
        progress_cb,
        None,
        ctypes.byref(cancel_flag),
        flags,
    )
    if ok:
        if pending_bytes > 0 and on_bytes is not None:
            on_bytes(pending_bytes)
        return True

    win_err = ctypes.get_last_error()
    if win_err == ERROR_ACCESS_DENIED and not fail_if_exists:
        clear_readonly_attribute(dst_lp)
        last_transferred = 0
        pending_bytes = 0
        cancel_flag.value = 0
        ctypes.set_last_error(0)
        if KERNEL32.CopyFileExW(
            src_lp,
            dst_lp,
            progress_cb,
            None,
            ctypes.byref(cancel_flag),
            flags,
        ):
            if pending_bytes > 0 and on_bytes is not None:
                on_bytes(pending_bytes)
            return True
        win_err = ctypes.get_last_error()

    if win_err == ERROR_REQUEST_ABORTED or (cancel_event is not None and cancel_event.is_set()):
        raise IOTransferCancelledError("Transferencia cancelada por el usuario.")

    # Some virtual/network drives reject COPY_FILE_NO_BUFFERING; let caller retry buffered
    if no_buffering and win_err not in (
        ERROR_ACCESS_DENIED,
        ERROR_FILE_NOT_FOUND,
        ERROR_SHARING_VIOLATION,
        ERROR_LOCK_VIOLATION,
    ):
        return False

    raise map_win32_error(win_err, dst_str)


def _copy_file_buffered_python(
    src_str: str,
    dst_str: str,
    *,
    cancel_event: threading.Event | None,
    on_bytes: Callable[[int], None] | None,
) -> None:
    """8 MB buffered Python streaming fallback for non-Windows or exotic filesystems."""
    try:
        with open(src_str, "rb", buffering=FALLBACK_STREAM_BUFFER_BYTES) as f_in, open(
            dst_str, "wb", buffering=FALLBACK_STREAM_BUFFER_BYTES
        ) as f_out:
            buf = bytearray(FALLBACK_STREAM_BUFFER_BYTES)
            view = memoryview(buf)
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise IOTransferCancelledError("Transferencia cancelada por el usuario.")
                n_read = f_in.readinto(buf)
                if not n_read:
                    break
                f_out.write(view[:n_read])
                if on_bytes is not None:
                    on_bytes(n_read)
        try:
            shutil.copystat(src_str, dst_str, follow_symlinks=False)
        except OSError:
            pass
    except BaseException:
        try:
            if os.path.exists(dst_str):
                os.unlink(dst_str)
        except OSError:
            pass
        raise


def fast_copy_file(
    src_str: str,
    dst_str: str,
    *,
    size_hint: int = -1,
    fail_if_exists: bool = False,
    cancel_event: threading.Event | None = None,
    on_bytes: Callable[[int], None] | None = None,
    config: FastIOConfig = DEFAULT_IO_CONFIG,
) -> None:
    """Copy a single file using the fastest Win32 tier for its size.

    - ``< 4 MB``: Direct ``kernel32.CopyFileW`` (zero Python callback / zero GIL overhead).
    - ``>= 4 MB``: Double-buffered 8 MB ``FILE_FLAG_NO_BUFFERING`` + pre-allocation pipeline
      (targets 200-300+ MB/s on SSD/NVMe), with automatic fallback to
      ``CopyFileExW(COPY_FILE_NO_BUFFERING)`` -> ``CopyFileExW(0)`` -> 8 MB Python stream.
    """
    if cancel_event is not None and cancel_event.is_set():
        raise IOTransferCancelledError("Transferencia cancelada por el usuario.")

    if KERNEL32 is None:
        _copy_file_buffered_python(src_str, dst_str, cancel_event=cancel_event, on_bytes=on_bytes)
        return

    file_size = size_hint
    if file_size < 0:
        try:
            file_size = os.path.getsize(src_str)
        except OSError:
            file_size = 0

    src_lp = to_long_path(src_str)
    dst_lp = to_long_path(dst_str)

    # Tier 1: Small & medium files (< 4 MB) — single CopyFileW C call, zero callback overhead
    if file_size < config.large_file_threshold:
        ctypes.set_last_error(0)
        if KERNEL32.CopyFileW(src_lp, dst_lp, bool(fail_if_exists)):
            if on_bytes is not None and file_size > 0:
                on_bytes(file_size)
            return
        win_err = ctypes.get_last_error()
        if win_err == ERROR_ACCESS_DENIED and not fail_if_exists:
            clear_readonly_attribute(dst_lp)
            ctypes.set_last_error(0)
            if KERNEL32.CopyFileW(src_lp, dst_lp, False):
                if on_bytes is not None and file_size > 0:
                    on_bytes(file_size)
                return
            win_err = ctypes.get_last_error()
        raise map_win32_error(win_err, dst_str)

    # Tier 2: Large files (>= 4 MB) — 8 MB page-aligned double-buffered unbuffered I/O
    if config.use_unbuffered_pipeline:
        try:
            if copy_file_unbuffered_pipelined(
                src_str,
                dst_str,
                fail_if_exists=fail_if_exists,
                cancel_event=cancel_event,
                on_bytes=on_bytes,
                config=config,
            ):
                return
        except (IOTransferCancelledError, PermissionError, FileNotFoundError, FileExistsError):
            raise
        except OSError as exc:
            if exc.errno == 28:  # ENOSPC
                raise
            logger.debug(
                "Unbuffered pipeline fell back to CopyFileExW for %s: %s", src_str, exc
            )

    # Tier 3: Modern Windows 11 CopyFile2 (when live callback isn't required), then CopyFileExW
    if on_bytes is None and _copy_file2_win32(
        src_str,
        dst_str,
        fail_if_exists=fail_if_exists,
        no_buffering=True,
        cancel_event=cancel_event,
        size_hint=file_size,
        on_bytes=on_bytes,
    ):
        return
    if _copy_file_ex_win32(
        src_str,
        dst_str,
        fail_if_exists=fail_if_exists,
        no_buffering=True,
        cancel_event=cancel_event,
        on_bytes=on_bytes,
    ):
        return
    if _copy_file_ex_win32(
        src_str,
        dst_str,
        fail_if_exists=fail_if_exists,
        no_buffering=False,
        cancel_event=cancel_event,
        on_bytes=on_bytes,
    ):
        return

    # Tier 4: 8 MB buffered Python fallback
    _copy_file_buffered_python(src_str, dst_str, cancel_event=cancel_event, on_bytes=on_bytes)


def fast_delete_file(path_str: str) -> None:
    """Delete a file via native ``kernel32.DeleteFileW`` (clears read-only only on error)."""
    if KERNEL32 is None:
        if os.path.exists(path_str):
            os.unlink(path_str)
        return
    lp = to_long_path(path_str)
    ctypes.set_last_error(0)
    if KERNEL32.DeleteFileW(lp):
        return
    win_err = ctypes.get_last_error()
    if win_err == ERROR_ACCESS_DENIED:
        clear_readonly_attribute(lp)
        ctypes.set_last_error(0)
        if KERNEL32.DeleteFileW(lp):
            return
        win_err = ctypes.get_last_error()
    if win_err != ERROR_FILE_NOT_FOUND:
        raise map_win32_error(win_err, path_str)


def fast_move_file(
    src_str: str,
    dst_str: str,
    *,
    same_drive: bool,
    replace_existing: bool = True,
    size_hint: int = -1,
    cancel_event: threading.Event | None = None,
    on_bytes: Callable[[int], None] | None = None,
    config: FastIOConfig = DEFAULT_IO_CONFIG,
) -> None:
    """Move a file at maximum speed: O(1) MFT rename on same drive, unbuffered copy+delete cross-drive."""
    if same_drive:
        if KERNEL32 is not None:
            src_lp = to_long_path(src_str)
            dst_lp = to_long_path(dst_str)
            flags = MOVEFILE_REPLACE_EXISTING if replace_existing else 0
            ctypes.set_last_error(0)
            if KERNEL32.MoveFileExW(src_lp, dst_lp, flags):
                if on_bytes is not None and size_hint > 0:
                    on_bytes(size_hint)
                return
            win_err = ctypes.get_last_error()
            if win_err == ERROR_ACCESS_DENIED and replace_existing:
                clear_readonly_attribute(dst_lp)
                ctypes.set_last_error(0)
                if KERNEL32.MoveFileExW(src_lp, dst_lp, flags):
                    if on_bytes is not None and size_hint > 0:
                        on_bytes(size_hint)
                    return
                win_err = ctypes.get_last_error()
            if win_err in (
                ERROR_ACCESS_DENIED,
                ERROR_FILE_NOT_FOUND,
                ERROR_SHARING_VIOLATION,
                ERROR_LOCK_VIOLATION,
            ):
                raise map_win32_error(win_err, src_str)
        else:
            try:
                os.replace(src_str, dst_str)
                if on_bytes is not None and size_hint > 0:
                    on_bytes(size_hint)
                return
            except OSError:
                pass

    fast_copy_file(
        src_str,
        dst_str,
        size_hint=size_hint,
        fail_if_exists=not replace_existing,
        cancel_event=cancel_event,
        on_bytes=on_bytes,
        config=config,
    )
    fast_delete_file(src_str)

"""High-speed parallel file/directory move and copy engine with os.scandir and Win32 CopyFileExW."""

from __future__ import annotations

import ctypes
import errno
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from src.config.models import ActionType
from src.utils.logger import get_logger

logger = get_logger("core.file_ops")

# High-throughput 4 MB streaming buffer for fallback copies.
COPY_BUFFER_BYTES = 4 * 1024 * 1024
PROGRESS_EMIT_INTERVAL_SEC = 0.06
MAX_PARALLEL_WORKERS = min(8, max(2, os.cpu_count() or 4))

# Win32 CopyFileExW constants
_COPY_FILE_FAIL_IF_EXISTS = 0x00000001
_PROGRESS_CONTINUE = 0
_PROGRESS_CANCEL = 1
_ERROR_REQUEST_ABORTED = 1235
_ERROR_ACCESS_DENIED = 5
_ERROR_SHARING_VIOLATION = 32
_ERROR_LOCK_VIOLATION = 33
_ERROR_DISK_FULL = 112
_ERROR_FILE_NOT_FOUND = 2
_ERROR_PATH_NOT_FOUND = 3

_LPPROGRESS_ROUTINE = ctypes.WINFUNCTYPE(
    wintypes.DWORD,
    ctypes.c_int64,  # TotalFileSize
    ctypes.c_int64,  # TotalBytesTransferred
    ctypes.c_int64,  # StreamSize
    ctypes.c_int64,  # StreamBytesTransferred
    wintypes.DWORD,  # dwStreamNumber
    wintypes.DWORD,  # dwCallbackReason
    wintypes.HANDLE,  # hSourceFile
    wintypes.HANDLE,  # hDestinationFile
    wintypes.LPVOID,  # lpData
)


class InsufficientSpaceError(OSError):
    """Raised when the destination drive does not have enough free space."""

    def __init__(self, required_bytes: int, available_bytes: int, destination: Path) -> None:
        self.required_bytes = required_bytes
        self.available_bytes = available_bytes
        self.destination = destination
        message = (
            f"Espacio insuficiente en '{destination}'. "
            f"Requerido: {format_bytes(required_bytes)}, "
            f"disponible: {format_bytes(available_bytes)}."
        )
        super().__init__(errno.ENOSPC, message, str(destination))


class DestinationUnavailableError(FileNotFoundError):
    """Raised when the destination folder does not exist or its drive is offline."""

    def __init__(self, destination: Path, reason: str | None = None) -> None:
        self.destination = destination
        detail = reason or f"La ruta destino no existe o el disco no está disponible: {destination}"
        super().__init__(errno.ENOENT, detail, str(destination))


class SelfTransferError(ValueError):
    """Raised when attempting to move or copy a folder into itself or a child folder."""


class TransferCancelledError(RuntimeError):
    """Raised internally when the user cancels an active file transfer."""


@dataclass(slots=True)
class TransferProgress:
    """Real-time progress snapshot emitted during copy/move operations."""

    bytes_done: int
    total_bytes: int
    files_done: int
    total_files: int
    current_file: str
    speed_bps: float
    eta_seconds: float | None
    elapsed_seconds: float
    phase: str = "transferring"  # "scanning" | "transferring" | "done" | "cancelled"

    @property
    def percent(self) -> float:
        """Compute completion percentage in [0.0, 100.0]."""
        if self.total_bytes > 0:
            return min(100.0, max(0.0, (self.bytes_done / self.total_bytes) * 100.0))
        if self.total_files > 0:
            return min(100.0, max(0.0, (self.files_done / self.total_files) * 100.0))
        return 100.0 if self.phase == "done" else 0.0


@dataclass(slots=True)
class TransferItemResult:
    """Result record for a single top-level transferred file or directory."""

    source: Path
    destination: Path
    renamed: bool = False


@dataclass(slots=True)
class TransferReport:
    """Aggregated outcome of a batch move or copy operation."""

    action: ActionType
    destination: Path
    succeeded: list[TransferItemResult] = field(default_factory=list)
    skipped: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False
    total_bytes_transferred: int = 0
    elapsed_seconds: float = 0.0

    @property
    def success_count(self) -> int:
        """Number of top-level items transferred successfully."""
        return len(self.succeeded)

    @property
    def renamed_count(self) -> int:
        """Number of transferred items auto-renamed due to collision."""
        return sum(1 for item in self.succeeded if item.renamed)

    @property
    def has_errors(self) -> bool:
        """Whether at least one error occurred during the transfer."""
        return bool(self.errors)

    def format_notification(self) -> tuple[str, str]:
        """Build a concise Spanish notification title and body for the tray icon."""
        dest_str = str(self.destination)

        if self.cancelled:
            if self.success_count > 0:
                return (
                    "Transferencia cancelada",
                    f"Operación detenida por el usuario ({self.success_count} completados antes de cancelar).",
                )
            return ("Transferencia cancelada", "La operación fue cancelada por el usuario.")

        if self.success_count > 0 and not self.errors:
            count = self.success_count
            noun = "elemento" if count == 1 else "elementos"
            verb = (
                self.action.past_participle_singular
                if count == 1
                else self.action.past_participle_plural
            )
            suffix = ""
            if self.renamed_count > 0:
                ren_word = "renombrado" if self.renamed_count == 1 else "renombrados"
                suffix = f" ({self.renamed_count} {ren_word} por colisión)"
            return (
                "QuickShortcut",
                f"{count} {noun} {verb} a {dest_str}{suffix}",
            )

        if self.success_count > 0 and self.errors:
            count = self.success_count
            noun = "elemento" if count == 1 else "elementos"
            verb = (
                self.action.past_participle_singular
                if count == 1
                else self.action.past_participle_plural
            )
            return (
                "QuickShortcut (con avisos)",
                f"{count} {noun} {verb}; {len(self.errors)} con error: {self.errors[0]}",
            )

        if self.errors:
            return ("Error en QuickShortcut", self.errors[0])

        if self.skipped:
            return (
                "QuickShortcut",
                "Los elementos seleccionados ya se encuentran en la carpeta destino.",
            )

        return ("QuickShortcut", "No se procesó ningún elemento.")


def format_bytes(num_bytes: int | float) -> str:
    """Format a byte count into a clean human-readable string."""
    size = float(max(num_bytes, 0))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{size:.1f} TB"


def format_speed(bytes_per_sec: float) -> str:
    """Format transfer throughput into a clean string (e.g., ``342.8 MB/s``)."""
    return f"{format_bytes(max(bytes_per_sec, 0.0))}/s"


def format_duration(seconds: float | None) -> str:
    """Format seconds into a human-readable Spanish duration string."""
    if seconds is None or seconds < 0:
        return "Calculando..."
    secs = int(round(seconds))
    if secs < 60:
        return f"{secs} s"
    minutes, rem_s = divmod(secs, 60)
    if minutes < 60:
        return f"{minutes} min {rem_s:02d} s"
    hours, rem_m = divmod(minutes, 60)
    return f"{hours} h {rem_m:02d} min"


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


def fast_scan_tree(root_path: Path) -> tuple[list[tuple[Path, int]], list[Path], int]:
    """Scan a file or directory tree rapidly using ``os.scandir()``.

    On Windows, ``DirEntry.stat(follow_symlinks=False)`` reuses ``WIN32_FIND_DATA``
    returned by ``FindFirstFile``/``FindNextFile`` without extra kernel ``stat()`` calls.

    Args:
        root_path: Source file or directory.

    Returns:
        Tuple ``(file_entries, subdirs, total_bytes)`` where ``file_entries`` is
        a list of ``(file_path, size_bytes)`` and ``subdirs`` contains relative
        directories discovered under ``root_path``.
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

    stack: list[Path] = [root_path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            dir_path = Path(entry.path)
                            subdirs.append(dir_path)
                            stack.append(dir_path)
                        else:
                            size = entry.stat(follow_symlinks=False).st_size
                            files.append((Path(entry.path), size))
                            total_bytes += size
                    except OSError:
                        continue
        except OSError:
            continue

    return files, subdirs, total_bytes


def compute_path_size(path: Path) -> int:
    """Compute the total size in bytes of a file or directory tree using ``os.scandir``."""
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


def _is_self_or_descendant(source_dir: Path, destination_dir: Path) -> bool:
    try:
        src_resolved = source_dir.resolve()
        dst_resolved = destination_dir.resolve()
        return dst_resolved == src_resolved or dst_resolved.is_relative_to(src_resolved)
    except OSError:
        return False


class _ProgressTracker:
    """Thread-safe byte/file progress tracker with smoothed speed and ETA calculation."""

    def __init__(
        self,
        total_bytes: int,
        total_files: int,
        callback: Callable[[TransferProgress], None] | None,
    ) -> None:
        self._total_bytes = max(0, total_bytes)
        self._total_files = max(0, total_files)
        self._callback = callback
        self._lock = threading.Lock()
        self._bytes_done = 0
        self._files_done = 0
        self._current_file = ""
        self._start_time = time.perf_counter()
        self._last_emit_time = 0.0
        self._last_sample_time = self._start_time
        self._last_sample_bytes = 0
        self._ema_speed = 0.0

    @property
    def bytes_done(self) -> int:
        with self._lock:
            return self._bytes_done

    @property
    def elapsed_seconds(self) -> float:
        return max(0.0, time.perf_counter() - self._start_time)

    def emit_phase(self, phase: str, current_file: str = "") -> None:
        if self._callback is None:
            return
        with self._lock:
            if current_file:
                self._current_file = current_file
            snapshot = self._build_snapshot_locked(phase=phase)
            self._last_emit_time = time.perf_counter()
        self._safe_emit(snapshot)

    def add_bytes(self, delta_bytes: int, current_file: str = "") -> None:
        if delta_bytes <= 0 and not current_file:
            return
        snapshot: TransferProgress | None = None
        now = time.perf_counter()
        with self._lock:
            if delta_bytes > 0:
                self._bytes_done += delta_bytes
            if current_file:
                self._current_file = current_file
            if now - self._last_emit_time >= PROGRESS_EMIT_INTERVAL_SEC:
                self._update_speed_locked(now)
                snapshot = self._build_snapshot_locked(phase="transferring")
                self._last_emit_time = now
        if snapshot is not None:
            self._safe_emit(snapshot)

    def complete_file(self, current_file: str = "") -> None:
        snapshot: TransferProgress | None = None
        now = time.perf_counter()
        with self._lock:
            self._files_done += 1
            if current_file:
                self._current_file = current_file
            if now - self._last_emit_time >= PROGRESS_EMIT_INTERVAL_SEC or self._files_done >= self._total_files:
                self._update_speed_locked(now)
                snapshot = self._build_snapshot_locked(phase="transferring")
                self._last_emit_time = now
        if snapshot is not None:
            self._safe_emit(snapshot)

    def _update_speed_locked(self, now: float) -> None:
        dt = now - self._last_sample_time
        if dt >= 0.12:
            inst_speed = max(0.0, (self._bytes_done - self._last_sample_bytes) / dt)
            if self._ema_speed <= 0.0:
                self._ema_speed = inst_speed
            else:
                self._ema_speed = self._ema_speed * 0.65 + inst_speed * 0.35
            self._last_sample_time = now
            self._last_sample_bytes = self._bytes_done
        elif self._ema_speed <= 0.0:
            total_dt = max(0.001, now - self._start_time)
            self._ema_speed = self._bytes_done / total_dt

    def _build_snapshot_locked(self, phase: str) -> TransferProgress:
        elapsed = max(0.0, time.perf_counter() - self._start_time)
        speed = self._ema_speed
        if speed <= 0.0 and elapsed > 0.05 and self._bytes_done > 0:
            speed = self._bytes_done / elapsed

        remaining_bytes = max(0, self._total_bytes - self._bytes_done)
        eta: float | None = None
        if phase == "done":
            eta = 0.0
        elif speed > 1.0 and self._total_bytes > 0:
            eta = remaining_bytes / speed

        return TransferProgress(
            bytes_done=min(self._bytes_done, self._total_bytes) if self._total_bytes else self._bytes_done,
            total_bytes=self._total_bytes,
            files_done=min(self._files_done, self._total_files) if self._total_files else self._files_done,
            total_files=self._total_files,
            current_file=self._current_file,
            speed_bps=speed,
            eta_seconds=eta,
            elapsed_seconds=elapsed,
            phase=phase,
        )

    def _safe_emit(self, snapshot: TransferProgress) -> None:
        if self._callback is None:
            return
        try:
            self._callback(snapshot)
        except Exception:  # noqa: BLE001
            logger.debug("Progress callback raised an exception.", exc_info=True)


def _win32_copy_file_ex(
    src: Path,
    dst: Path,
    tracker: _ProgressTracker,
    cancel_event: threading.Event | None,
) -> bool:
    """Copy a file using Windows native ``kernel32.CopyFileExW`` with progress and cancel.

    Returns:
        True if completed via ``CopyFileExW``, False if caller should fall back.

    Raises:
        TransferCancelledError: If cancelled via ``cancel_event``.
        PermissionError, FileNotFoundError, OSError: Mapped directly from Win32 error codes.
    """
    if os.name != "nt":
        return False

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        copy_fn = kernel32.CopyFileExW
        copy_fn.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            _LPPROGRESS_ROUTINE,
            wintypes.LPVOID,
            ctypes.POINTER(wintypes.BOOL),
            wintypes.DWORD,
        ]
        copy_fn.restype = wintypes.BOOL
    except (AttributeError, OSError):
        return False

    last_transferred = 0
    cancel_flag = wintypes.BOOL(0)
    filename = src.name

    @_LPPROGRESS_ROUTINE
    def _progress_cb(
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
        nonlocal last_transferred
        if cancel_event is not None and cancel_event.is_set():
            cancel_flag.value = 1
            return _PROGRESS_CANCEL
        delta = total_transferred - last_transferred
        if delta > 0:
            last_transferred = total_transferred
            tracker.add_bytes(delta, filename)
        return _PROGRESS_CONTINUE

    ctypes.set_last_error(0)
    ok = copy_fn(
        str(src),
        str(dst),
        _progress_cb,
        None,
        ctypes.byref(cancel_flag),
        _COPY_FILE_FAIL_IF_EXISTS,
    )
    if ok:
        return True

    win_err = ctypes.get_last_error()
    if win_err == _ERROR_REQUEST_ABORTED or (cancel_event is not None and cancel_event.is_set()):
        raise TransferCancelledError("Transferencia cancelada por el usuario.")
    if win_err in (_ERROR_ACCESS_DENIED, _ERROR_SHARING_VIOLATION, _ERROR_LOCK_VIOLATION):
        raise PermissionError(errno.EACCES, f"Archivo bloqueado o sin permisos (Win32 {win_err})", str(src))
    if win_err == _ERROR_DISK_FULL:
        raise OSError(errno.ENOSPC, "Espacio insuficiente en el disco destino.", str(dst))
    if win_err in (_ERROR_FILE_NOT_FOUND, _ERROR_PATH_NOT_FOUND):
        raise FileNotFoundError(errno.ENOENT, f"Ruta no encontrada (Win32 {win_err})", str(src))

    # Fall back to buffered Python copy for unusual filesystem error codes.
    return False


def _fast_copy_single_file(
    src: Path,
    dst: Path,
    expected_size: int,
    tracker: _ProgressTracker,
    cancel_event: threading.Event | None,
) -> None:
    """Copy a single file at maximum speed with live progress and cancellation support."""
    if cancel_event is not None and cancel_event.is_set():
        raise TransferCancelledError("Transferencia cancelada por el usuario.")

    # Use native kernel32 CopyFileExW on Windows for kernel-accelerated I/O.
    if _win32_copy_file_ex(src, dst, tracker, cancel_event):
        tracker.complete_file(src.name)
        return

    # Fallback: 4 MB buffered streaming copy (fast, GIL-friendly, cancellable).
    try:
        with src.open("rb", buffering=COPY_BUFFER_BYTES) as f_in, dst.open(
            "wb", buffering=COPY_BUFFER_BYTES
        ) as f_out:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise TransferCancelledError("Transferencia cancelada por el usuario.")
                chunk = f_in.read(COPY_BUFFER_BYTES)
                if not chunk:
                    break
                f_out.write(chunk)
                tracker.add_bytes(len(chunk), src.name)
        try:
            shutil.copystat(str(src), str(dst), follow_symlinks=False)
        except OSError:
            pass
    except TransferCancelledError:
        try:
            if dst.exists():
                dst.unlink()
        except OSError:
            pass
        raise
    except Exception:
        try:
            if dst.exists():
                dst.unlink()
        except OSError:
            pass
        raise

    if expected_size == 0:
        tracker.add_bytes(0, src.name)
    tracker.complete_file(src.name)


@dataclass(slots=True)
class _PlannedTopItem:
    """Represents one validated top-level source scheduled for move or copy."""

    source: Path
    target: Path
    is_dir: bool
    renamed: bool
    same_device_move: bool
    file_tasks: list[tuple[Path, Path, int]]
    dir_paths: list[Path]
    total_bytes: int


def execute_transfer(
    sources: Sequence[str | Path],
    destination: str | Path,
    action: ActionType,
    progress_callback: Callable[[TransferProgress], None] | None = None,
    cancel_event: threading.Event | None = None,
    max_workers: int | None = None,
) -> TransferReport:
    """Move or copy selected files and folders with ``os.scandir`` + ``ThreadPoolExecutor``.

    - Same-volume ``MOVE`` uses O(1) instant NTFS rename via ``shutil.move``.
    - ``COPY`` and cross-volume ``MOVE`` scan rapidly with ``os.scandir()``, verify free
      disk space upfront, execute native ``CopyFileExW`` (or 4 MB buffered fallback) in
      parallel via ``ThreadPoolExecutor``, report real-time speed/ETA, and support safe
      cancellation without overwriting existing files.

    Args:
        sources: Selected file and/or directory paths.
        destination: Target directory path.
        action: ``ActionType.MOVE`` or ``ActionType.COPY``.
        progress_callback: Optional callback invoked with ``TransferProgress`` snapshots.
        cancel_event: Optional ``threading.Event`` allowing clean cancellation.
        max_workers: Optional override for parallel worker count.

    Returns:
        ``TransferReport`` describing successes, skips, cancellation, and specific errors.
    """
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


    # Phase 1: Fast os.scandir() planning & validation
    scan_tracker = _ProgressTracker(total_bytes=0, total_files=len(source_paths), callback=progress_callback)
    scan_tracker.emit_phase("scanning", "Analizando archivos...")

    planned: list[_PlannedTopItem] = []
    required_disk_bytes = 0
    total_work_bytes = 0
    total_work_files = 0
    reserved_names: set[str] = set()

    for src in source_paths:
        if cancel_event is not None and cancel_event.is_set():
            report.cancelled = True
            return report


        if not src.exists():
            report.errors.append(
                f"No se encontró '{src.name}' o la unidad dejó de estar disponible."
            )
            continue

        is_dir = src.is_dir()
        if is_dir and _is_self_or_descendant(src, dest_path):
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

        target = _reserve_unique_target(dest_path, src.name, is_dir, reserved_names)
        was_renamed = target.name != src.name
        same_dev_move = action is ActionType.MOVE and is_same_device(src, dest_path)

        if same_dev_move:
            size_est = 0 if is_dir else _safe_file_size(src)
            planned.append(
                _PlannedTopItem(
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
                _PlannedTopItem(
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

    if not planned:
        report.elapsed_seconds = time.perf_counter() - start_ts
        return report


    # Phase 2: Disk space check before writing anything
    if required_disk_bytes > 0:
        try:
            free_bytes = shutil.disk_usage(dest_path).free
            if required_disk_bytes > free_bytes:
                exc = InsufficientSpaceError(required_disk_bytes, free_bytes, dest_path)
                logger.error("Insufficient disk space: %s", exc)
                report.errors.append(exc.strerror or str(exc))
                report.elapsed_seconds = time.perf_counter() - start_ts
                return report

        except OSError as exc:
            logger.warning("Could not inspect disk usage for %s: %s", dest_path, exc)

    # Phase 3: High-speed execution
    tracker = _ProgressTracker(
        total_bytes=total_work_bytes,
        total_files=total_work_files,
        callback=progress_callback,
    )
    tracker.emit_phase("transferring", planned[0].source.name)

    worker_count = max_workers or MAX_PARALLEL_WORKERS

    for item in planned:
        if cancel_event is not None and cancel_event.is_set():
            report.cancelled = True
            break

        if item.same_device_move:
            _execute_same_device_move(item, tracker, report)
        else:
            _execute_parallel_copy_item(
                item=item,
                action=action,
                tracker=tracker,
                cancel_event=cancel_event,
                worker_count=worker_count,
                report=report,
            )

    report.total_bytes_transferred = tracker.bytes_done
    report.elapsed_seconds = time.perf_counter() - start_ts

    final_phase = "cancelled" if report.cancelled else "done"
    tracker.emit_phase(final_phase)
    return report



def _reserve_unique_target(
    dest_dir: Path,
    name: str,
    is_dir: bool,
    reserved_lower: set[str],
) -> Path:
    """Reserve a unique collision-free target path within a single batch."""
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


def _safe_file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _execute_same_device_move(
    item: _PlannedTopItem,
    tracker: _ProgressTracker,
    report: TransferReport,
) -> None:
    """Perform an O(1) instant same-volume rename via ``shutil.move``."""
    try:
        shutil.move(str(item.source), str(item.target))
        if item.total_bytes > 0:
            tracker.add_bytes(item.total_bytes, item.source.name)
        tracker.complete_file(item.source.name)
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


def _execute_parallel_copy_item(
    item: _PlannedTopItem,
    action: ActionType,
    tracker: _ProgressTracker,
    cancel_event: threading.Event | None,
    worker_count: int,
    report: TransferReport,
) -> None:
    """Copy a file or folder tree in parallel using ``ThreadPoolExecutor``."""
    try:
        for dir_path in item.dir_paths:
            dir_path.mkdir(parents=True, exist_ok=True)
    except PermissionError as exc:
        logger.error("Permission error creating destination dir %s: %s", item.target, exc)
        report.errors.append(
            f"Sin permisos para crear la carpeta '{item.target.name}' en el destino."
        )
        return
    except OSError as exc:
        logger.error("OS error creating destination dir %s: %s", item.target, exc)
        report.errors.append(
            f"No se pudo crear la carpeta '{item.target.name}': {exc.strerror or exc}"
        )
        return

    tasks = item.file_tasks
    if not tasks:
        tracker.complete_file(item.source.name)
        if action is ActionType.MOVE:
            try:
                shutil.rmtree(str(item.source))
            except OSError as exc:
                report.errors.append(f"Copiado pero no se pudo eliminar origen '{item.source.name}': {exc}")
                return
        report.succeeded.append(
            TransferItemResult(source=item.source, destination=item.target, renamed=item.renamed)
        )
        return

    item_errors: list[str] = []
    was_cancelled = False

    effective_workers = 1 if len(tasks) == 1 else min(worker_count, len(tasks))

    if effective_workers == 1:
        for src_f, dst_f, f_size in tasks:
            try:
                _fast_copy_single_file(src_f, dst_f, f_size, tracker, cancel_event)
            except TransferCancelledError:
                was_cancelled = True
                break
            except Exception as exc:  # noqa: BLE001
                item_errors.append(_format_file_error(src_f, exc))
    else:
        with ThreadPoolExecutor(max_workers=effective_workers) as pool:
            future_map = {
                pool.submit(_fast_copy_single_file, src_f, dst_f, f_size, tracker, cancel_event): src_f
                for src_f, dst_f, f_size in tasks
            }
            for future in as_completed(future_map):
                src_f = future_map[future]
                try:
                    future.result()
                except TransferCancelledError:
                    was_cancelled = True
                except Exception as exc:  # noqa: BLE001
                    item_errors.append(_format_file_error(src_f, exc))

    if was_cancelled or (cancel_event is not None and cancel_event.is_set()):
        report.cancelled = True
        return

    if item_errors:
        report.errors.extend(item_errors)
        return

    if item.is_dir:
        try:
            shutil.copystat(str(item.source), str(item.target), follow_symlinks=False)
        except OSError:
            pass

    if action is ActionType.MOVE:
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
        "%s '%s' -> '%s' (files=%d, bytes=%d, renamed=%s)",
        action.value.upper(),
        item.source,
        item.target,
        len(tasks),
        item.total_bytes,
        item.renamed,
    )
    report.succeeded.append(
        TransferItemResult(source=item.source, destination=item.target, renamed=item.renamed)
    )


def _format_file_error(src: Path, exc: Exception) -> str:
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


def undo_move_batch(items: Sequence[TransferItemResult]) -> TransferReport:
    """Safely restore items moved during a previous ``ActionType.MOVE`` batch."""
    first_parent = items[0].source.parent if items else Path(".")
    report = TransferReport(action=ActionType.MOVE, destination=first_parent)

    for item in items:
        moved_path = item.destination
        original_dir = item.source.parent
        try:
            if not moved_path.exists():
                report.errors.append(
                    f"No se puede deshacer: '{moved_path.name}' ya no está en '{moved_path.parent}'."
                )
                continue
            original_dir.mkdir(parents=True, exist_ok=True)
            restore_target = resolve_collision(
                original_dir,
                item.source.name,
                is_dir=moved_path.is_dir(),
            )
            shutil.move(str(moved_path), str(restore_target))
            was_renamed = restore_target.name != item.source.name
            report.succeeded.append(
                TransferItemResult(
                    source=moved_path,
                    destination=restore_target,
                    renamed=was_renamed,
                )
            )
            logger.info("UNDO MOVE '%s' -> '%s'", moved_path, restore_target)
        except PermissionError as exc:
            logger.error("Permission error undoing move for %s: %s", moved_path, exc)
            report.errors.append(
                f"'{moved_path.name}' está bloqueado y no se pudo restaurar."
            )
        except OSError as exc:
            logger.error("OS error undoing move for %s: %s", moved_path, exc)
            report.errors.append(
                f"No se pudo restaurar '{moved_path.name}': {exc.strerror or exc}"
            )

    return report

_INVALID_WINDOWS_NAME_CHARS = frozenset('<>:"|?*')
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def validate_folder_name(raw_name: str) -> list[str]:
    """Validate a new folder name (or nested relative subpath) for Windows.

    Supports single folder names (e.g. ``"Documentos"``) and nested relative paths
    using ``/`` or ``\\`` (e.g. ``"2026/Facturas"``).

    Args:
        raw_name: Raw folder name entered by the user.

    Returns:
        Non-empty list of validated folder path segments.

    Raises:
        ValueError: If the name is empty, absolute, contains invalid Windows
            characters, uses ``..``, or matches a reserved Windows device name.
    """
    cleaned = raw_name.strip()
    if not cleaned:
        raise ValueError("El nombre de la carpeta no puede estar vacío.")

    if cleaned.startswith(("\\", "/")) or (len(cleaned) >= 2 and cleaned[1] == ":"):
        raise ValueError(
            "Escribe solo el nombre de la carpeta o una subruta relativa (sin unidad ni raíz)."
        )

    normalized = cleaned.replace("\\", "/")
    raw_segments = [seg for seg in normalized.split("/") if seg != ""]
    if not raw_segments:
        raise ValueError("El nombre de la carpeta no puede estar vacío.")

    segments: list[str] = []
    for raw_seg in raw_segments:
        seg = raw_seg.strip()
        if not seg or seg in (".", ".."):
            raise ValueError(f"Nombre de carpeta no válido: '{raw_seg}'.")
        if raw_seg.endswith((".", " ")):
            raise ValueError(
                f"El nombre '{raw_seg}' no puede terminar en punto o espacio en Windows."
            )
        if any(ch in _INVALID_WINDOWS_NAME_CHARS or ord(ch) < 32 for ch in seg):
            raise ValueError(
                f"El nombre '{seg}' contiene caracteres no permitidos en Windows (< > : \" | ? *)."
            )
        base_upper = seg.split(".", 1)[0].upper()
        if base_upper in _WINDOWS_RESERVED_NAMES:
            raise ValueError(f"'{seg}' es un nombre reservado por Windows y no puede usarse.")
        segments.append(seg)

    return segments


def create_directory(
    parent_dir: str | Path,
    folder_name: str,
    *,
    auto_rename: bool = False,
) -> Path:
    """Create a new directory (or nested relative subdirectories) inside ``parent_dir``.

    Args:
        parent_dir: Existing base directory where the folder will be created.
        folder_name: Folder name or relative subpath validated via ``validate_folder_name``.
        auto_rename: If True and the target already exists, append ``(1)``, ``(2)``, etc.

    Returns:
        Absolute ``Path`` to the newly created directory.

    Raises:
        DestinationUnavailableError: If ``parent_dir`` does not exist or is not a directory.
        ValueError: If ``folder_name`` is invalid for Windows.
        FileExistsError: If the directory already exists and ``auto_rename`` is False.
        PermissionError: If Windows denies creating the directory in ``parent_dir``.
    """
    base = Path(str(parent_dir).strip())
    if not str(parent_dir).strip():
        raise DestinationUnavailableError(
            base,
            "No se especificó ninguna carpeta base donde crear el directorio.",
        )
    try:
        exists_dir = base.exists() and base.is_dir()
    except OSError as exc:
        raise DestinationUnavailableError(
            base,
            f"La ruta base no está disponible ({exc.strerror or exc}): {base}",
        ) from exc
    if not exists_dir:
        raise DestinationUnavailableError(
            base,
            f"La ruta base no existe o no es una carpeta válida: {base}",
        )

    segments = validate_folder_name(folder_name)
    target = base.joinpath(*segments)

    if target.exists():
        if auto_rename:
            target = resolve_collision(target.parent, target.name, is_dir=True)
        else:
            raise FileExistsError(f"La carpeta '{target.name}' ya existe en '{target.parent}'.")

    target.mkdir(parents=True, exist_ok=False)
    logger.info("CREATE_FOLDER '%s'", target)
    return target

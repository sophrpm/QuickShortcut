"""Thread-safe throttled transfer progress tracker with smoothed EMA speed and ETA."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

from src.utils.logger import get_logger

logger = get_logger("shared.io_engine.progress")

PROGRESS_EMIT_INTERVAL_SEC = 0.06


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


class ProgressTracker:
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

    def complete_file(self, current_file: str = "", bytes_delta: int = 0) -> None:
        snapshot: TransferProgress | None = None
        now = time.perf_counter()
        with self._lock:
            if bytes_delta > 0:
                self._bytes_done += bytes_delta
            self._files_done += 1
            if current_file:
                self._current_file = current_file
            if (
                now - self._last_emit_time >= PROGRESS_EMIT_INTERVAL_SEC
                or self._files_done >= self._total_files
            ):
                self._update_speed_locked(now)
                snapshot = self._build_snapshot_locked(phase="transferring")
                self._last_emit_time = now
        if snapshot is not None:
            self._safe_emit(snapshot)

    def _update_speed_locked(self, now: float) -> None:
        dt = now - self._last_sample_time
        if dt >= 0.10:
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
        if speed <= 0.0 and elapsed > 0.02 and self._bytes_done > 0:
            speed = self._bytes_done / elapsed

        remaining_bytes = max(0, self._total_bytes - self._bytes_done)
        eta: float | None = None
        if phase == "done":
            eta = 0.0
        elif speed > 1.0 and self._total_bytes > 0:
            eta = remaining_bytes / speed

        return TransferProgress(
            bytes_done=(
                min(self._bytes_done, self._total_bytes)
                if self._total_bytes
                else self._bytes_done
            ),
            total_bytes=self._total_bytes,
            files_done=(
                min(self._files_done, self._total_files)
                if self._total_files
                else self._files_done
            ),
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

"""Pre-warmed persistent STA worker pool for sub-millisecond global shortcut dispatch."""

from __future__ import annotations

import queue
import threading
from typing import Any, Callable

from src.shared.win32_explorer import cleanup_thread_com_shell, init_thread_com_shell
from src.utils.logger import get_logger

logger = get_logger("app.worker_pool")


class ShortcutWorkerPool:
    """Persistent pool of pre-warmed COM STA threads eliminating cold thread/COM startup latency.

    When a global hotkey fires, the task is handed directly to an already-running STA worker
    with ``Shell.Application`` pre-initialized. If all pooled workers are occupied by long
    transfers, extra triggers spill cleanly onto a daemon thread so hotkeys never stall.
    """

    def __init__(self, size: int = 2) -> None:
        self._size = max(1, int(size))
        self._queue: queue.SimpleQueue[tuple[Callable[..., Any], tuple[Any, ...]] | None] = (
            queue.SimpleQueue()
        )
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self._busy = 0
        self._started = False
        self._stopped = False

    def start(self) -> None:
        """Spawn and pre-warm the persistent STA worker threads."""
        with self._lock:
            if self._started and not self._stopped:
                return
            self._stopped = False
            self._started = True
            self._threads = [
                threading.Thread(
                    target=self._worker_loop,
                    name=f"ShortcutWorkerPool-{idx}",
                    daemon=True,
                )
                for idx in range(self._size)
            ]
        for thread in self._threads:
            thread.start()
        logger.debug("Pre-warmed %d persistent STA shortcut worker thread(s).", self._size)

    def submit(self, fn: Callable[..., Any], *args: Any) -> None:
        """Dispatch ``fn(*args)`` with near-zero handoff latency."""
        with self._lock:
            stopped = self._stopped
            started = self._started
            all_busy = self._busy >= self._size

        if stopped:
            return
        if not started or all_busy:
            threading.Thread(
                target=self._run_ephemeral,
                args=(fn, args),
                name="ShortcutWorkerSpill",
                daemon=True,
            ).start()
            return
        self._queue.put((fn, args))

    def stop(self) -> None:
        """Signal all persistent workers to release COM and exit."""
        with self._lock:
            if not self._started or self._stopped:
                return
            self._stopped = True
            threads = list(self._threads)
        for _ in threads:
            self._queue.put(None)
        for thread in threads:
            thread.join(timeout=1.5)

    def _worker_loop(self) -> None:
        init_thread_com_shell()
        try:
            while True:
                item = self._queue.get()
                if item is None:
                    break
                fn, args = item
                with self._lock:
                    self._busy += 1
                try:
                    fn(*args)
                except Exception:  # noqa: BLE001
                    logger.exception("Unhandled error in pooled shortcut worker.")
                finally:
                    with self._lock:
                        self._busy = max(0, self._busy - 1)
        finally:
            cleanup_thread_com_shell()

    @staticmethod
    def _run_ephemeral(fn: Callable[..., Any], args: tuple[Any, ...]) -> None:
        try:
            fn(*args)
        except Exception:  # noqa: BLE001
            logger.exception("Unhandled error in spillover shortcut worker.")


__all__ = ["ShortcutWorkerPool"]

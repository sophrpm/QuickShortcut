"""Native Win32 real-time directory watcher using ``ReadDirectoryChangesW``."""

from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Sequence

from src.utils.logger import get_logger

logger = get_logger("features.syncer.watcher")

_FILE_LIST_DIRECTORY = 0x0001
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_FILE_SHARE_DELETE = 0x00000004
_OPEN_EXISTING = 3
_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_FILE_FLAG_OVERLAPPED = 0x40000000

_FILE_NOTIFY_CHANGE_FILE_NAME = 0x00000001
_FILE_NOTIFY_CHANGE_DIR_NAME = 0x00000002
_FILE_NOTIFY_CHANGE_SIZE = 0x00000008
_FILE_NOTIFY_CHANGE_LAST_WRITE = 0x00000010
_WATCH_FILTER = (
    _FILE_NOTIFY_CHANGE_FILE_NAME
    | _FILE_NOTIFY_CHANGE_DIR_NAME
    | _FILE_NOTIFY_CHANGE_SIZE
    | _FILE_NOTIFY_CHANGE_LAST_WRITE
)

_WAIT_OBJECT_0 = 0x00000000
_WAIT_TIMEOUT = 0x00000102
_INFINITE = 0xFFFFFFFF
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_BUFFER_SIZE = 64 * 1024


class _OVERLAPPED(ctypes.Structure):
    _fields_ = [
        ("Internal", ctypes.c_size_t),
        ("InternalHigh", ctypes.c_size_t),
        ("Offset", wintypes.DWORD),
        ("OffsetHigh", wintypes.DWORD),
        ("hEvent", ctypes.c_void_p),
    ]


def _init_watcher_k32() -> ctypes.WinDLL | None:
    if os.name != "nt":
        return None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    k32.CreateFileW.restype = ctypes.c_void_p

    k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CreateEventW.restype = ctypes.c_void_p

    k32.SetEvent.argtypes = [ctypes.c_void_p]
    k32.SetEvent.restype = wintypes.BOOL

    k32.ResetEvent.argtypes = [ctypes.c_void_p]
    k32.ResetEvent.restype = wintypes.BOOL

    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = wintypes.BOOL

    k32.CancelIoEx.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k32.CancelIoEx.restype = wintypes.BOOL

    k32.ReadDirectoryChangesW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(_OVERLAPPED),
        ctypes.c_void_p,
    ]
    k32.ReadDirectoryChangesW.restype = wintypes.BOOL

    k32.GetOverlappedResult.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_OVERLAPPED),
        ctypes.POINTER(wintypes.DWORD),
        wintypes.BOOL,
    ]
    k32.GetOverlappedResult.restype = wintypes.BOOL

    k32.WaitForMultipleObjects.argtypes = [
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.BOOL,
        wintypes.DWORD,
    ]
    k32.WaitForMultipleObjects.restype = wintypes.DWORD
    return k32


_K32 = _init_watcher_k32()


class RealTimeDirectoryWatcher:
    """Monitors one or more directories via ``ReadDirectoryChangesW`` with idle debounce."""

    def __init__(
        self,
        directories: Sequence[str],
        idle_seconds: float,
        on_idle_trigger: Callable[[str], None],
        on_change_detected: Callable[[str], None] | None = None,
    ) -> None:
        self._directories = [str(Path(d)) for d in directories if d and Path(d).is_dir()]
        self._idle_seconds = max(1.0, float(idle_seconds))
        self._on_idle_trigger = on_idle_trigger
        self._on_change_detected = on_change_detected

        self._stop_flag = threading.Event()
        self._paused = threading.Event()
        self._stop_win_event: int | None = None
        self._threads: list[threading.Thread] = []
        self._debounce_lock = threading.Lock()
        self._last_change_ts: float = 0.0
        self._last_changed_dir: str = ""
        self._pending_trigger = False
        self._debounce_thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return bool(self._threads) and not self._stop_flag.is_set()

    def set_paused(self, paused: bool) -> None:
        if paused:
            self._paused.set()
            with self._debounce_lock:
                self._pending_trigger = False
        else:
            self._paused.clear()

    def start(self) -> bool:
        if _K32 is None or not self._directories:
            return False
        self.stop()
        self._stop_flag.clear()
        self._stop_win_event = int(_K32.CreateEventW(None, True, False, None))
        if not self._stop_win_event:
            return False

        for directory in self._directories:
            t = threading.Thread(
                target=self._watch_single_dir,
                args=(directory,),
                name=f"SyncerWatch-{Path(directory).name[:12]}",
                daemon=True,
            )
            self._threads.append(t)
            t.start()

        self._debounce_thread = threading.Thread(
            target=self._debounce_loop,
            name="SyncerWatchDebounce",
            daemon=True,
        )
        self._debounce_thread.start()
        logger.info(
            "RealTimeDirectoryWatcher started for %d folder(s) (idle=%.1fs).",
            len(self._directories),
            self._idle_seconds,
        )
        return True

    def stop(self) -> None:
        self._stop_flag.set()
        if _K32 is not None and self._stop_win_event:
            _K32.SetEvent(self._stop_win_event)

        for t in self._threads:
            t.join(timeout=2.0)
        self._threads.clear()

        if self._debounce_thread is not None:
            self._debounce_thread.join(timeout=2.0)
            self._debounce_thread = None

        if _K32 is not None and self._stop_win_event:
            _K32.CloseHandle(self._stop_win_event)
            self._stop_win_event = None

    def _record_change(self, directory: str) -> None:
        if self._paused.is_set() or self._stop_flag.is_set():
            return
        with self._debounce_lock:
            self._last_change_ts = time.monotonic()
            self._last_changed_dir = directory
            self._pending_trigger = True
        if self._on_change_detected is not None:
            try:
                self._on_change_detected(directory)
            except Exception:  # noqa: BLE001
                logger.exception("Error in on_change_detected callback.")

    def _debounce_loop(self) -> None:
        while not self._stop_flag.wait(timeout=0.25):
            if self._paused.is_set():
                continue
            fire_dir: str | None = None
            with self._debounce_lock:
                if (
                    self._pending_trigger
                    and (time.monotonic() - self._last_change_ts) >= self._idle_seconds
                ):
                    self._pending_trigger = False
                    fire_dir = self._last_changed_dir
            if fire_dir is not None:
                try:
                    self._on_idle_trigger(fire_dir)
                except Exception:  # noqa: BLE001
                    logger.exception("Error in on_idle_trigger callback.")

    def _watch_single_dir(self, directory: str) -> None:
        assert _K32 is not None
        dir_handle = _K32.CreateFileW(
            directory,
            _FILE_LIST_DIRECTORY,
            _FILE_SHARE_READ | _FILE_SHARE_WRITE | _FILE_SHARE_DELETE,
            None,
            _OPEN_EXISTING,
            _FILE_FLAG_BACKUP_SEMANTICS | _FILE_FLAG_OVERLAPPED,
            None,
        )
        if not dir_handle or dir_handle == _INVALID_HANDLE_VALUE:
            logger.warning("Cannot open directory for watching: %s", directory)
            return

        io_event = _K32.CreateEventW(None, True, False, None)
        if not io_event:
            _K32.CloseHandle(dir_handle)
            return

        buf = ctypes.create_string_buffer(_BUFFER_SIZE)
        bytes_returned = wintypes.DWORD(0)
        overlapped = _OVERLAPPED()
        overlapped.hEvent = io_event
        wait_handles = (ctypes.c_void_p * 2)(self._stop_win_event, io_event)

        try:
            while not self._stop_flag.is_set():
                _K32.ResetEvent(io_event)
                ok = _K32.ReadDirectoryChangesW(
                    dir_handle,
                    buf,
                    _BUFFER_SIZE,
                    True,
                    _WATCH_FILTER,
                    ctypes.byref(bytes_returned),
                    ctypes.byref(overlapped),
                    None,
                )
                if not ok:
                    break

                wait_res = int(_K32.WaitForMultipleObjects(2, wait_handles, False, _INFINITE))
                if wait_res == _WAIT_OBJECT_0:
                    _K32.CancelIoEx(dir_handle, ctypes.byref(overlapped))
                    break
                if wait_res == _WAIT_OBJECT_0 + 1:
                    transferred = wintypes.DWORD(0)
                    if _K32.GetOverlappedResult(
                        dir_handle, ctypes.byref(overlapped), ctypes.byref(transferred), False
                    ):
                        if transferred.value > 0:
                            self._record_change(directory)
                elif wait_res != _WAIT_TIMEOUT:
                    break
        finally:
            _K32.CloseHandle(io_event)
            _K32.CloseHandle(dir_handle)

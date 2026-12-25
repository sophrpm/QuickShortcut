"""Win32 global hotkey listener thread powered by ``RegisterHotKey`` and ``GetMessageW``."""

from __future__ import annotations

import ctypes
import queue
import threading
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable, Sequence

from src.config.models import Shortcut
from src.shared.hotkeys.parser import (
    InvalidHotkeyError,
    format_hotkey_display,
    parse_hotkey,
)
from src.utils.logger import get_logger

logger = get_logger("shared.hotkeys.manager")

# Win32 message identifiers
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_APP_SYNC = 0x8001

# Win32 error codes & thread scheduling priority
ERROR_HOTKEY_ALREADY_REGISTERED = 1409
THREAD_PRIORITY_ABOVE_NORMAL = 1


@dataclass(slots=True)
class _SyncCommand:
    """Internal command posted to the Win32 hotkey message-loop thread."""

    shortcuts: list[Shortcut]
    paused: bool
    done_event: threading.Event
    conflicts: dict[str, str]


class HotkeyManager:
    """Registers and listens for Windows global hotkeys via ``RegisterHotKey``.

    Runs a zero-CPU-idle Win32 ``GetMessageW`` loop in a dedicated daemon thread so
    hotkey registration and dispatch never block the Qt GUI thread.
    """

    def __init__(self, on_trigger: Callable[[str], None]) -> None:
        self._on_trigger = on_trigger
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._bind_win32_prototypes()

        self._thread: threading.Thread | None = None
        self._win_thread_id: int | None = None
        self._ready_event = threading.Event()
        self._command_queue: queue.Queue[_SyncCommand] = queue.Queue()

        self._registered_ids: dict[int, str] = {}
        self._next_hotkey_id = 1
        self._shortcuts: list[Shortcut] = []
        self._paused = False
        self._lock = threading.Lock()

    def _bind_win32_prototypes(self) -> None:
        """Bind Win32 prototypes once so the hotkey loop runs with minimal ctypes overhead."""
        u32 = self._user32
        k32 = self._kernel32
        u32.RegisterHotKey.argtypes = [
            wintypes.HWND,
            ctypes.c_int,
            wintypes.UINT,
            wintypes.UINT,
        ]
        u32.RegisterHotKey.restype = wintypes.BOOL
        u32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        u32.UnregisterHotKey.restype = wintypes.BOOL
        u32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
        ]
        u32.GetMessageW.restype = wintypes.BOOL
        u32.PeekMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
            wintypes.UINT,
        ]
        u32.PeekMessageW.restype = wintypes.BOOL
        u32.PostThreadMessageW.argtypes = [
            wintypes.DWORD,
            wintypes.UINT,
            ctypes.c_size_t,
            ctypes.c_ssize_t,
        ]
        u32.PostThreadMessageW.restype = wintypes.BOOL
        k32.GetCurrentThreadId.argtypes = []
        k32.GetCurrentThreadId.restype = wintypes.DWORD
        k32.GetCurrentThread.argtypes = []
        k32.GetCurrentThread.restype = wintypes.HANDLE
        k32.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
        k32.SetThreadPriority.restype = wintypes.BOOL

    @property
    def is_paused(self) -> bool:
        """Return True if global hotkeys are currently paused."""
        with self._lock:
            return self._paused

    def start(self) -> None:
        """Start the background Win32 hotkey message loop thread."""
        if self._thread is not None and self._thread.is_alive():
            return

        self._ready_event.clear()
        self._thread = threading.Thread(
            target=self._message_loop,
            name="Win32HotkeyLoop",
            daemon=True,
        )
        self._thread.start()
        self._ready_event.wait(timeout=3.0)

    def stop(self) -> None:
        """Unregister all active hotkeys and terminate the message loop thread."""
        thread = self._thread
        win_thread_id = self._win_thread_id
        if thread is None or not thread.is_alive():
            return

        if win_thread_id is not None:
            self._user32.PostThreadMessageW(win_thread_id, WM_QUIT, 0, 0)

        thread.join(timeout=3.0)
        self._thread = None
        self._win_thread_id = None

    def sync_shortcuts(self, shortcuts: Sequence[Shortcut]) -> dict[str, str]:
        """Synchronize OS-level hotkey registrations with the given shortcuts."""
        with self._lock:
            self._shortcuts = list(shortcuts)
            paused = self._paused

        return self._dispatch_sync(list(shortcuts), paused=paused)

    def set_paused(self, paused: bool) -> dict[str, str]:
        """Pause or resume all global hotkeys."""
        with self._lock:
            self._paused = paused
            shortcuts_copy = list(self._shortcuts)

        logger.info("Global hotkeys %s", "paused" if paused else "resumed")
        return self._dispatch_sync(shortcuts_copy, paused=paused)

    def _dispatch_sync(self, shortcuts: list[Shortcut], paused: bool) -> dict[str, str]:
        """Send a synchronous registration update to the Win32 message thread."""
        if self._thread is None or not self._thread.is_alive():
            self.start()

        if self._win_thread_id is None:
            logger.error("Hotkey thread failed to start; cannot register hotkeys.")
            return {s.id: "El hilo de atajos globales no está activo." for s in shortcuts}

        cmd = _SyncCommand(
            shortcuts=shortcuts,
            paused=paused,
            done_event=threading.Event(),
            conflicts={},
        )
        self._command_queue.put(cmd)
        self._user32.PostThreadMessageW(self._win_thread_id, WM_APP_SYNC, 0, 0)
        cmd.done_event.wait(timeout=5.0)
        return cmd.conflicts

    def _message_loop(self) -> None:
        """Win32 thread message loop handling ``WM_HOTKEY`` and sync commands."""
        self._win_thread_id = int(self._kernel32.GetCurrentThreadId())
        # Prioritize hotkey dispatch over heavy background disk I/O (Microsoft Learn best practice).
        try:
            self._kernel32.SetThreadPriority(
                self._kernel32.GetCurrentThread(),
                THREAD_PRIORITY_ABOVE_NORMAL,
            )
        except OSError:
            pass

        msg = wintypes.MSG()
        self._user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._ready_event.set()
        logger.info("Win32 hotkey message loop started (tid=%d, priority=ABOVE_NORMAL)", self._win_thread_id)

        try:
            while True:
                result = self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result <= 0:
                    break

                if msg.message == WM_APP_SYNC:
                    self._process_pending_syncs()
                elif msg.message == WM_HOTKEY:
                    hotkey_id = int(msg.wParam)
                    shortcut_id = self._registered_ids.get(hotkey_id)
                    if shortcut_id is not None:
                        try:
                            self._on_trigger(shortcut_id)
                        except Exception:  # noqa: BLE001
                            logger.exception(
                                "Unhandled error in hotkey trigger callback for %s",
                                shortcut_id,
                            )
        finally:
            self._unregister_all()
            logger.info("Win32 hotkey message loop stopped.")

    def _process_pending_syncs(self) -> None:
        """Apply all queued registration updates on the message-loop thread."""
        while True:
            try:
                cmd = self._command_queue.get_nowait()
            except queue.Empty:
                break

            try:
                self._unregister_all()
                if not cmd.paused:
                    self._register_batch(cmd.shortcuts, cmd.conflicts)
            finally:
                cmd.done_event.set()

    def _unregister_all(self) -> None:
        """Unregister every currently registered Win32 hotkey."""
        for hotkey_id in list(self._registered_ids):
            self._user32.UnregisterHotKey(None, hotkey_id)
        self._registered_ids.clear()

    def _register_batch(
        self,
        shortcuts: Sequence[Shortcut],
        conflicts: dict[str, str],
    ) -> None:
        """Register each enabled shortcut with Win32 ``RegisterHotKey``."""
        for shortcut in shortcuts:
            if not shortcut.enabled:
                continue
            try:
                modifiers, vk_code = parse_hotkey(shortcut.hotkey)
            except InvalidHotkeyError as exc:
                conflicts[shortcut.id] = str(exc)
                logger.warning("Skipping invalid hotkey %s: %s", shortcut.hotkey, exc)
                continue

            hotkey_id = self._next_hotkey_id
            self._next_hotkey_id += 1
            if self._next_hotkey_id > 0xBFFF:
                self._next_hotkey_id = 1

            ctypes.set_last_error(0)
            ok = self._user32.RegisterHotKey(None, hotkey_id, modifiers, vk_code)
            if ok:
                self._registered_ids[hotkey_id] = shortcut.id
                logger.info(
                    "Registered global hotkey %s (id=%d -> shortcut=%s)",
                    shortcut.hotkey,
                    hotkey_id,
                    shortcut.id,
                )
            else:
                win_err = ctypes.get_last_error()
                display = format_hotkey_display(shortcut.hotkey)
                if win_err == ERROR_HOTKEY_ALREADY_REGISTERED:
                    msg = (
                        f"El atajo {display} ya está reservado por Windows u otra aplicación."
                    )
                else:
                    msg = (
                        f"No se pudo registrar el atajo {display} "
                        f"(error Win32 {win_err})."
                    )
                conflicts[shortcut.id] = msg
                logger.warning("Failed to register %s: %s", shortcut.hotkey, msg)

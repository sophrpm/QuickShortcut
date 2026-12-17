"""Global Windows hotkey registration, parsing, validation, and suggestion."""

from __future__ import annotations

import ctypes
import queue
import threading
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable, Iterable, Sequence

from src.config.models import Shortcut
from src.utils.logger import get_logger

logger = get_logger("core.hotkey_manager")

# Win32 modifier flags
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

# Win32 message identifiers
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_APP_SYNC = 0x8001

# Win32 error codes
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

# Canonical modifier order preserves "Ctrl+Alt+1" and "Ctrl+Shift+Alt+1".
MODIFIER_ORDER: tuple[str, ...] = ("Ctrl", "Shift", "Alt", "Win")

MODIFIER_ALIASES: dict[str, str] = {
    "ctrl": "Ctrl",
    "control": "Ctrl",
    "control_l": "Ctrl",
    "control_r": "Ctrl",
    "shift": "Shift",
    "shift_l": "Shift",
    "shift_r": "Shift",
    "alt": "Alt",
    "alt_l": "Alt",
    "alt_r": "Alt",
    "win": "Win",
    "super": "Win",
    "super_l": "Win",
    "super_r": "Win",
    "win_l": "Win",
    "win_r": "Win",
}

MODIFIER_FLAGS: dict[str, int] = {
    "Ctrl": MOD_CONTROL,
    "Shift": MOD_SHIFT,
    "Alt": MOD_ALT,
    "Win": MOD_WIN,
}

SPECIAL_VK_CODES: dict[str, int] = {
    "SPACE": 0x20,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "BACKSPACE": 0x08,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "INSERT": 0x2D,
    "INS": 0x2D,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PGUP": 0x21,
    "PRIOR": 0x21,
    "PAGEDOWN": 0x22,
    "PGDN": 0x22,
    "NEXT": 0x22,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    "PLUS": 0xBB,
    "MINUS": 0xBD,
    "COMMA": 0xBC,
    "PERIOD": 0xBE,
    "SLASH": 0xBF,
    "SEMICOLON": 0xBA,
    "BRACKETLEFT": 0xDB,
    "BRACKETRIGHT": 0xDD,
    "BACKSLASH": 0xDC,
    "QUOTE": 0xDE,
    "GRAVE": 0xC0,
}

CANONICAL_KEY_ALIASES: dict[str, str] = {
    "RETURN": "Enter",
    "ENTER": "Enter",
    "ESC": "Esc",
    "ESCAPE": "Esc",
    "DEL": "Delete",
    "DELETE": "Delete",
    "INS": "Insert",
    "INSERT": "Insert",
    "PGUP": "PageUp",
    "PAGEUP": "PageUp",
    "PRIOR": "PageUp",
    "PGDN": "PageDown",
    "PAGEDOWN": "PageDown",
    "NEXT": "PageDown",
    "SPACE": "Space",
    "TAB": "Tab",
    "BACKSPACE": "Backspace",
    "HOME": "Home",
    "END": "End",
    "UP": "Up",
    "DOWN": "Down",
    "LEFT": "Left",
    "RIGHT": "Right",
}


class InvalidHotkeyError(ValueError):
    """Raised when a hotkey expression cannot be parsed or lacks modifiers."""


class DuplicateHotkeyError(ValueError):
    """Raised when a shortcut duplicates an already configured hotkey."""


def normalize_hotkey(hotkey: str) -> str:
    """Normalize a hotkey string into canonical form (e.g., ``"Ctrl+Alt+1"``).

    Args:
        hotkey: Raw hotkey expression such as ``"alt + ctrl + 1"``.

    Returns:
        Canonical string with ordered modifiers and standardized main key.

    Raises:
        InvalidHotkeyError: If the expression is empty, lacks a modifier,
            lacks a main key, or contains unsupported tokens.
    """
    if not isinstance(hotkey, str) or not hotkey.strip():
        raise InvalidHotkeyError("La combinación de teclas no puede estar vacía.")

    raw_tokens = [token.strip() for token in hotkey.split("+") if token.strip()]
    if not raw_tokens:
        raise InvalidHotkeyError("La combinación de teclas no puede estar vacía.")

    modifiers: set[str] = set()
    main_key: str | None = None

    for token in raw_tokens:
        lower_token = token.lower()
        if lower_token in MODIFIER_ALIASES:
            modifiers.add(MODIFIER_ALIASES[lower_token])
            continue

        if main_key is not None:
            raise InvalidHotkeyError(
                f"La combinación '{hotkey}' contiene más de una tecla principal."
            )

        main_key = _normalize_main_key(token)

    if not modifiers:
        raise InvalidHotkeyError(
            "El atajo debe incluir al menos una tecla modificadora (Ctrl, Alt, Shift o Win)."
        )
    if main_key is None:
        raise InvalidHotkeyError(
            "El atajo debe incluir una tecla principal además de los modificadores."
        )

    ordered_mods = [mod for mod in MODIFIER_ORDER if mod in modifiers]
    return "+".join([*ordered_mods, main_key])


def format_hotkey_display(hotkey: str) -> str:
    """Format a hotkey string with readable spacing (e.g., ``"Ctrl + Alt + 1"``).

    Args:
        hotkey: Hotkey expression.

    Returns:
        Human-readable formatted string.
    """
    try:
        canonical = normalize_hotkey(hotkey)
    except InvalidHotkeyError:
        canonical = hotkey.strip()
    return " + ".join(part.strip() for part in canonical.split("+") if part.strip())


def parse_hotkey(hotkey: str) -> tuple[int, int]:
    """Convert a hotkey string into Win32 ``(modifiers, vk_code)`` values.

    Args:
        hotkey: Hotkey expression (normalized automatically).

    Returns:
        Tuple of ``(modifier_flags, virtual_key_code)``.

    Raises:
        InvalidHotkeyError: If the hotkey is malformed or unsupported.
    """
    canonical = normalize_hotkey(hotkey)
    parts = canonical.split("+")
    *mod_parts, key_part = parts

    mod_mask = MOD_NOREPEAT
    for mod in mod_parts:
        mod_mask |= MODIFIER_FLAGS[mod]

    vk_code = _key_to_vk(key_part)
    return mod_mask, vk_code


def has_duplicate_hotkey(
    hotkey: str,
    existing_shortcuts: Sequence[Shortcut],
    exclude_id: str | None = None,
) -> bool:
    """Check whether ``hotkey`` conflicts with any existing configured shortcut.

    Args:
        hotkey: Candidate hotkey expression.
        existing_shortcuts: Current list of configured shortcuts.
        exclude_id: Optional shortcut ID to ignore (when editing an entry).

    Returns:
        True if another shortcut already uses the same normalized hotkey.
    """
    candidate = normalize_hotkey(hotkey)
    for shortcut in existing_shortcuts:
        if exclude_id is not None and shortcut.id == exclude_id:
            continue
        try:
            existing_norm = normalize_hotkey(shortcut.hotkey)
        except InvalidHotkeyError:
            existing_norm = shortcut.hotkey.strip()
        if existing_norm == candidate:
            return True
    return False


def validate_unique_hotkey(
    hotkey: str,
    existing_shortcuts: Sequence[Shortcut],
    exclude_id: str | None = None,
) -> str:
    """Normalize and verify that ``hotkey`` is valid and not duplicated.

    Args:
        hotkey: Candidate hotkey expression.
        existing_shortcuts: Existing configured shortcuts.
        exclude_id: Optional shortcut ID to exclude when editing.

    Returns:
        Canonical normalized hotkey string.

    Raises:
        InvalidHotkeyError: If the hotkey syntax or key is invalid.
        DuplicateHotkeyError: If another shortcut already uses the hotkey.
    """
    normalized = normalize_hotkey(hotkey)
    if has_duplicate_hotkey(normalized, existing_shortcuts, exclude_id=exclude_id):
        raise DuplicateHotkeyError(
            f"El atajo '{format_hotkey_display(normalized)}' ya está asignado a otra ruta."
        )
    return normalized


def suggest_next_hotkey(existing_hotkeys: Iterable[str]) -> str:
    """Suggest the first free default hotkey combination.

    Allocation priority:
    1. ``Ctrl+Alt+1`` through ``Ctrl+Alt+9``
    2. ``Ctrl+Shift+Alt+1`` through ``Ctrl+Shift+Alt+9``
    3. ``Ctrl+Alt+0``, ``Ctrl+Shift+Alt+0``
    4. ``Ctrl+Alt+F1`` through ``Ctrl+Alt+F12``
    5. ``Ctrl+Shift+Alt+F1`` through ``Ctrl+Shift+Alt+F12``

    Args:
        existing_hotkeys: Iterable of currently used hotkey strings.

    Returns:
        First unassigned canonical hotkey string.
    """
    used: set[str] = set()
    for raw in existing_hotkeys:
        try:
            used.add(normalize_hotkey(raw))
        except InvalidHotkeyError:
            continue

    candidates: list[str] = [
        *(f"Ctrl+Alt+{digit}" for digit in range(1, 10)),
        *(f"Ctrl+Shift+Alt+{digit}" for digit in range(1, 10)),
        "Ctrl+Alt+0",
        "Ctrl+Shift+Alt+0",
        *(f"Ctrl+Alt+F{num}" for num in range(1, 13)),
        *(f"Ctrl+Shift+Alt+F{num}" for num in range(1, 13)),
    ]

    for candidate in candidates:
        if candidate not in used:
            return candidate

    return "Ctrl+Shift+Alt+9"


def _normalize_main_key(token: str) -> str:
    """Validate and standardize the non-modifier key token."""
    cleaned = token.strip()
    upper = cleaned.upper()

    if len(upper) == 1 and ("A" <= upper <= "Z" or "0" <= upper <= "9"):
        return upper

    if upper.startswith("F") and upper[1:].isdigit():
        fn_num = int(upper[1:])
        if 1 <= fn_num <= 24:
            return f"F{fn_num}"

    if upper in CANONICAL_KEY_ALIASES:
        return CANONICAL_KEY_ALIASES[upper]

    if upper in SPECIAL_VK_CODES:
        return upper.title()

    raise InvalidHotkeyError(f"Tecla no soportada para atajo global: '{token}'.")


def _key_to_vk(key: str) -> int:
    """Map a normalized main key token to a Win32 Virtual-Key code."""
    upper = key.upper()

    if len(upper) == 1 and ("A" <= upper <= "Z" or "0" <= upper <= "9"):
        return ord(upper)

    if upper.startswith("F") and upper[1:].isdigit():
        fn_num = int(upper[1:])
        if 1 <= fn_num <= 24:
            return 0x70 + (fn_num - 1)

    if upper in SPECIAL_VK_CODES:
        return SPECIAL_VK_CODES[upper]

    raise InvalidHotkeyError(f"No existe código virtual Win32 para la tecla '{key}'.")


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
    hotkey registration and dispatch never block the Tkinter UI thread.
    """

    def __init__(self, on_trigger: Callable[[str], None]) -> None:
        """Initialize the hotkey manager.

        Args:
            on_trigger: Callback invoked with ``shortcut.id`` when a registered
                hotkey is pressed.
        """
        self._on_trigger = on_trigger
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        self._thread: threading.Thread | None = None
        self._win_thread_id: int | None = None
        self._ready_event = threading.Event()
        self._command_queue: queue.Queue[_SyncCommand] = queue.Queue()

        self._registered_ids: dict[int, str] = {}
        self._next_hotkey_id = 1
        self._shortcuts: list[Shortcut] = []
        self._paused = False
        self._lock = threading.Lock()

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
        """Synchronize OS-level hotkey registrations with the given shortcuts.

        Args:
            shortcuts: Full list of shortcuts that should be registered.

        Returns:
            Mapping of ``shortcut_id -> Spanish error message`` for any shortcuts
            that could not be registered (e.g., reserved by Windows or another app).
        """
        with self._lock:
            self._shortcuts = list(shortcuts)
            paused = self._paused

        return self._dispatch_sync(list(shortcuts), paused=paused)

    def set_paused(self, paused: bool) -> dict[str, str]:
        """Pause or resume all global hotkeys.

        When paused, hotkeys are unregistered from Windows so other applications
        can receive them. When resumed, all configured hotkeys are re-registered.

        Args:
            paused: True to pause hotkeys, False to resume.

        Returns:
            Mapping of ``shortcut_id -> error message`` for any registration conflicts.
        """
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

        # Force message queue creation before signaling readiness.
        msg = wintypes.MSG()
        self._user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._ready_event.set()
        logger.info("Win32 hotkey message loop started (tid=%d)", self._win_thread_id)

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

"""Hotkey parsing, normalization, validation, and default-suggestion helpers."""

from __future__ import annotations

from typing import Iterable, Sequence

from src.config.models import Shortcut

# Win32 modifier flags
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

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
    """Normalize a hotkey string into canonical form (e.g., ``"Ctrl+Alt+1"``)."""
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
    """Format a hotkey string with readable spacing (e.g., ``"Ctrl + Alt + 1"``)."""
    try:
        canonical = normalize_hotkey(hotkey)
    except InvalidHotkeyError:
        canonical = hotkey.strip()
    return " + ".join(part.strip() for part in canonical.split("+") if part.strip())


def parse_hotkey(hotkey: str) -> tuple[int, int]:
    """Convert a hotkey string into Win32 ``(modifiers, vk_code)`` values."""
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
    """Check whether ``hotkey`` conflicts with any existing configured shortcut."""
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
    """Normalize and verify that ``hotkey`` is valid and not duplicated."""
    normalized = normalize_hotkey(hotkey)
    if has_duplicate_hotkey(normalized, existing_shortcuts, exclude_id=exclude_id):
        raise DuplicateHotkeyError(
            f"El atajo '{format_hotkey_display(normalized)}' ya está asignado a otra ruta."
        )
    return normalized


def suggest_next_hotkey(existing_hotkeys: Iterable[str]) -> str:
    """Suggest the first free default hotkey combination."""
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

"""Interactive Qt QLineEdit widget capturing Windows modifier + key combinations."""

from __future__ import annotations

import ctypes

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtWidgets import QLineEdit, QWidget

from src.shared.hotkeys import InvalidHotkeyError, format_hotkey_display, normalize_hotkey

_VK_SHIFT = 0x10
_VK_CONTROL = 0x11
_VK_MENU = 0x12
_VK_LWIN = 0x5B
_VK_RWIN = 0x5C

_MODIFIER_QT_KEYS = {
    Qt.Key.Key_Control,
    Qt.Key.Key_Shift,
    Qt.Key.Key_Alt,
    Qt.Key.Key_AltGr,
    Qt.Key.Key_Meta,
}

_QT_SPECIAL_KEYS: dict[int, str] = {
    int(Qt.Key.Key_Space): "Space",
    int(Qt.Key.Key_Tab): "Tab",
    int(Qt.Key.Key_Return): "Enter",
    int(Qt.Key.Key_Enter): "Enter",
    int(Qt.Key.Key_Backspace): "Backspace",
    int(Qt.Key.Key_Delete): "Delete",
    int(Qt.Key.Key_Insert): "Insert",
    int(Qt.Key.Key_Home): "Home",
    int(Qt.Key.Key_End): "End",
    int(Qt.Key.Key_PageUp): "PageUp",
    int(Qt.Key.Key_PageDown): "PageDown",
    int(Qt.Key.Key_Up): "Up",
    int(Qt.Key.Key_Down): "Down",
    int(Qt.Key.Key_Left): "Left",
    int(Qt.Key.Key_Right): "Right",
}


class HotkeyCaptureEdit(QLineEdit):
    """Interactive ``QLineEdit`` capturing Windows modifier + virtual-key combinations."""

    hotkey_captured = Signal(str)
    capture_hint = Signal(str, bool)

    def __init__(self, initial_hotkey: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._current_hotkey = initial_hotkey
        self.setObjectName("HotkeyCapture")
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setText(format_hotkey_display(initial_hotkey))

    def set_hotkey(self, hotkey: str) -> None:
        self._current_hotkey = hotkey
        self.setText(format_hotkey_display(hotkey))

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        self.capture_hint.emit("Presiona ahora la combinación deseada (ej. Ctrl + Alt + 1)...", True)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        self.setText(format_hotkey_display(self._current_hotkey))
        self.capture_hint.emit(
            "Haz clic en el recuadro y presiona la combinación deseada (ej. Ctrl + Alt + 1).",
            False,
        )

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        modifiers = self._detect_modifiers(event)

        if key in _MODIFIER_QT_KEYS:
            if modifiers:
                self.setText(" + ".join(modifiers) + " + ...")
            event.accept()
            return

        if key == int(Qt.Key.Key_Escape) and not modifiers:
            self.clearFocus()
            event.accept()
            return

        main_key = self._extract_main_key(event)
        if main_key is None:
            self.capture_hint.emit("Tecla no soportada. Usa letras, números o F1-F12.", True)
            event.accept()
            return

        if not modifiers:
            self.capture_hint.emit(
                "Incluye al menos un modificador (Ctrl, Alt, Shift o Win).",
                True,
            )
            event.accept()
            return

        try:
            normalized = normalize_hotkey("+".join([*modifiers, main_key]))
        except InvalidHotkeyError as exc:
            self.capture_hint.emit(str(exc), True)
            event.accept()
            return

        self._current_hotkey = normalized
        self.setText(format_hotkey_display(normalized))
        self.hotkey_captured.emit(normalized)
        event.accept()

    @staticmethod
    def _detect_modifiers(event: QKeyEvent) -> list[str]:
        qt_mods = event.modifiers()
        user32 = ctypes.windll.user32

        ctrl_down = bool(qt_mods & Qt.KeyboardModifier.ControlModifier) or bool(
            user32.GetAsyncKeyState(_VK_CONTROL) & 0x8000
        )
        shift_down = bool(qt_mods & Qt.KeyboardModifier.ShiftModifier) or bool(
            user32.GetAsyncKeyState(_VK_SHIFT) & 0x8000
        )
        alt_down = bool(qt_mods & Qt.KeyboardModifier.AltModifier) or bool(
            user32.GetAsyncKeyState(_VK_MENU) & 0x8000
        )
        win_down = (
            bool(qt_mods & Qt.KeyboardModifier.MetaModifier)
            or bool(user32.GetAsyncKeyState(_VK_LWIN) & 0x8000)
            or bool(user32.GetAsyncKeyState(_VK_RWIN) & 0x8000)
        )

        mods: list[str] = []
        if ctrl_down:
            mods.append("Ctrl")
        if shift_down:
            mods.append("Shift")
        if alt_down:
            mods.append("Alt")
        if win_down:
            mods.append("Win")
        return mods

    @staticmethod
    def _extract_main_key(event: QKeyEvent) -> str | None:
        vk = int(event.nativeVirtualKey())
        if 0x30 <= vk <= 0x39:
            return chr(vk)
        if 0x41 <= vk <= 0x5A:
            return chr(vk)
        if 0x70 <= vk <= 0x87:
            return f"F{vk - 0x70 + 1}"

        qt_key = int(event.key())
        if qt_key in _QT_SPECIAL_KEYS:
            return _QT_SPECIAL_KEYS[qt_key]

        text = event.text().strip()
        if len(text) == 1 and text.isalnum():
            return text.upper()
        return None


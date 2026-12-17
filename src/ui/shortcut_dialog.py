"""Backward-compatible facade re-exporting ``HotkeyCaptureEdit`` and ``ShortcutDialog``."""

from __future__ import annotations

from src.ui.components.hotkey_capture import HotkeyCaptureEdit
from src.ui.views.shortcut_dialog import ShortcutDialog

__all__ = ["HotkeyCaptureEdit", "ShortcutDialog"]

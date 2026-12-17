"""Public API for the QuickShortcut UI theme system."""

from src.ui.theme.icons import create_vector_icon
from src.ui.theme.palette import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    apply_windows_titlebar_theme,
    detect_windows_theme,
    resolve_palette,
)
from src.ui.theme.stylesheet import build_stylesheet

__all__ = [
    "DARK_PALETTE",
    "LIGHT_PALETTE",
    "apply_windows_titlebar_theme",
    "build_stylesheet",
    "create_vector_icon",
    "detect_windows_theme",
    "resolve_palette",
]

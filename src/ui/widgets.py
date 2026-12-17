"""Backward-compatible facade re-exporting ``ui.theme`` and ``ui.components``."""

from __future__ import annotations

from src.ui.components import (
    ActionConfirmationDialog,
    AnimatedStackedWidget,
    AnimatedToggleSwitch,
    BrandOrbWidget,
    CreateFolderDialog,
    ElidedPathLabel,
    SidebarNavButton,
    apply_subtle_shadow,
)
from src.ui.theme import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    apply_windows_titlebar_theme,
    build_stylesheet,
    create_vector_icon,
    detect_windows_theme,
    resolve_palette,
)

__all__ = [
    "DARK_PALETTE",
    "LIGHT_PALETTE",
    "ActionConfirmationDialog",
    "AnimatedStackedWidget",
    "AnimatedToggleSwitch",
    "BrandOrbWidget",
    "CreateFolderDialog",
    "ElidedPathLabel",
    "SidebarNavButton",
    "apply_subtle_shadow",
    "apply_windows_titlebar_theme",
    "build_stylesheet",
    "create_vector_icon",
    "detect_windows_theme",
    "resolve_palette",
]

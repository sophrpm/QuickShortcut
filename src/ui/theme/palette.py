"""Minimalist neutral Fluent Light/Dark palettes (+ single functional accent) and Windows title-bar sync."""

from __future__ import annotations

import ctypes

try:
    import winreg
except ImportError:  # pragma: no cover - Windows-only module
    winreg = None  # type: ignore[assignment]

from PySide6.QtWidgets import QWidget

from src.config.models import ThemeMode

# Minimalist neutral surface ramp (Windows 11 Fluent / native desktop utility)
# with a single restrained Cobalt/Windows Blue accent and accessible contrast (>= 4.5:1).
LIGHT_PALETTE: dict[str, str] = {
    "sidebar": "#F3F3F5",
    "bg": "#FAFAFB",
    "surface": "#FFFFFF",
    "surface_alt": "#F1F1F4",
    "card": "#FFFFFF",
    "card_hover": "#F7F7F9",
    "card_inactive": "#F6F6F8",
    "hover": "#EAEAEF",
    "border": "#E4E4E8",
    "border_hover": "#CFCFD6",
    "input_bg": "#FFFFFF",
    "fg": "#18181B",
    "muted": "#52525B",
    "dim_fg": "#8A8A94",
    "accent": "#0067C0",
    "accent_hover": "#0058A3",
    "accent_pressed": "#004A8A",
    "accent_soft": "#EDF5FC",
    "accent_border": "#B8D6F3",
    "warning": "#B45309",
    "warning_soft": "#FEF6E7",
    "warning_border": "#F3D39B",
    "danger": "#C42B1C",
    "danger_soft": "#FDECEC",
    "danger_border": "#F0B9B4",
    "move_bg": "#0067C0",
    "move_hover": "#0058A3",
    "copy_bg": "#0F6CBD",
    "copy_hover": "#0B5A9F",
    "folder_bg": "#3F3F46",
    "sync_bg": "#0067C0",
    "program_bg": "#3F3F46",
    "window_bg": "#52525B",
    "power_bg": "#27272A",
    "lock_bg": "#3F3F46",
    "badge_bg": "#F4F4F6",
    "badge_border": "#DDDDE2",
    "badge_fg": "#18181B",
    "inactive_badge_bg": "#F1F1F4",
    "inactive_badge_fg": "#8A8A94",
    "switch_off": "#D1D1D8",
    "switch_on": "#0067C0",
    "switch_thumb": "#FFFFFF",
    "open_bg": "#FFFFFF",
    "open_hover": "#F1F1F4",
    "open_border": "#DCDCDE",
    "open_fg": "#18181B",
    "edit_bg": "#FFFFFF",
    "edit_hover": "#EDF5FC",
    "edit_hover_fg": "#0058A3",
    "edit_border": "#DCDCDE",
    "edit_fg": "#18181B",
    "delete_bg": "#FFFFFF",
    "delete_hover": "#FDECEC",
    "delete_hover_fg": "#C42B1C",
    "delete_border": "#DCDCDE",
    "delete_fg": "#52525B",
    "status_active": "#107C10",
    "status_active_soft": "#EBF7EB",
    "status_paused": "#71717A",
    "status_paused_soft": "#EFEFF2",
    "info_bg": "#F4F6F9",
    "info_border": "#DCE2EA",
    "info_fg": "#27272A",
    "scrollbar_handle": "#D0D0D7",
    "scrollbar_hover": "#A8A8B3",
    "shadow": "#00000000",
}

DARK_PALETTE: dict[str, str] = {
    "sidebar": "#18181B",
    "bg": "#1F1F23",
    "surface": "#26262B",
    "surface_alt": "#2E2E34",
    "card": "#26262B",
    "card_hover": "#2C2C32",
    "card_inactive": "#222227",
    "hover": "#313138",
    "border": "#35353D",
    "border_hover": "#4A4A55",
    "input_bg": "#1C1C20",
    "fg": "#F4F4F5",
    "muted": "#A1A1AA",
    "dim_fg": "#71717A",
    "accent": "#2F81F7",
    "accent_hover": "#4493F8",
    "accent_pressed": "#1F6FEB",
    "accent_soft": "#1C293B",
    "accent_border": "#2E4A6F",
    "warning": "#E5A00D",
    "warning_soft": "#2E2616",
    "warning_border": "#5E491E",
    "danger": "#F87171",
    "danger_soft": "#301D20",
    "danger_border": "#613036",
    "move_bg": "#2F81F7",
    "move_hover": "#4493F8",
    "copy_bg": "#2563EB",
    "copy_hover": "#3B82F6",
    "folder_bg": "#3A3A42",
    "sync_bg": "#2F81F7",
    "program_bg": "#3A3A42",
    "window_bg": "#3A3A42",
    "power_bg": "#3F3F46",
    "lock_bg": "#3A3A42",
    "badge_bg": "#1C1C20",
    "badge_border": "#383842",
    "badge_fg": "#E4E4E7",
    "inactive_badge_bg": "#232328",
    "inactive_badge_fg": "#71717A",
    "switch_off": "#3E3E47",
    "switch_on": "#2F81F7",
    "switch_thumb": "#FFFFFF",
    "open_bg": "#2A2A30",
    "open_hover": "#34343C",
    "open_border": "#3C3C46",
    "open_fg": "#E4E4E7",
    "edit_bg": "#2A2A30",
    "edit_hover": "#1C293B",
    "edit_hover_fg": "#8BC2FF",
    "edit_border": "#3C3C46",
    "edit_fg": "#E4E4E7",
    "delete_bg": "#2A2A30",
    "delete_hover": "#301D20",
    "delete_hover_fg": "#FCA5A5",
    "delete_border": "#3C3C46",
    "delete_fg": "#A1A1AA",
    "status_active": "#3FB950",
    "status_active_soft": "#1A2E22",
    "status_paused": "#8B8B95",
    "status_paused_soft": "#28282E",
    "info_bg": "#242730",
    "info_border": "#363B48",
    "info_fg": "#E4E4E7",
    "scrollbar_handle": "#3E3E48",
    "scrollbar_hover": "#545462",
    "shadow": "#00000000",
}


def detect_windows_theme() -> str:
    """Detect whether Windows currently prefers light or dark app mode."""
    if winreg is None:
        return "light"
    try:
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return "light" if int(value) == 1 else "dark"
    except OSError:
        return "light"


def resolve_palette(theme_mode: ThemeMode) -> tuple[str, dict[str, str]]:
    """Resolve a ``ThemeMode`` preference into ``(effective_theme, palette)``."""
    effective = detect_windows_theme() if theme_mode is ThemeMode.SYSTEM else theme_mode.value
    palette = DARK_PALETTE if effective == "dark" else LIGHT_PALETTE
    return effective, palette


def apply_windows_titlebar_theme(widget: QWidget, is_dark: bool) -> None:
    """Synchronize the native Windows 10/11 title bar with Light/Dark mode."""
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return
        value = ctypes.c_int(1 if is_dark else 0)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd,
                attr,
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
    except (AttributeError, OSError, RuntimeError):
        pass

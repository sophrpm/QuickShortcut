"""Blue-only Light/Dark color palettes and Windows 10/11 title-bar theme sync."""

from __future__ import annotations

import ctypes

try:
    import winreg
except ImportError:  # pragma: no cover - Windows-only module
    winreg = None  # type: ignore[assignment]

from PySide6.QtWidgets import QWidget

from src.config.models import ThemeMode

# Strictly cohesive Blue + Ice/Midnight Slate palettes (Light & Dark).
LIGHT_PALETTE: dict[str, str] = {
    "sidebar": "#EAF1FA",
    "bg": "#F4F8FD",
    "surface": "#FFFFFF",
    "surface_alt": "#E5EEF9",
    "card": "#FFFFFF",
    "card_hover": "#F0F6FF",
    "card_inactive": "#F6F9FD",
    "hover": "#DAE7F8",
    "border": "#D2E0F2",
    "border_hover": "#60A5FA",
    "input_bg": "#F2F6FC",
    "fg": "#0B1B36",
    "muted": "#4F678E",
    "dim_fg": "#91A6C7",
    "accent": "#2563EB",
    "accent_hover": "#1D4ED8",
    "accent_pressed": "#1E40AF",
    "accent_soft": "#DCEAFF",
    "accent_border": "#93C5FD",
    "move_bg": "#2563EB",
    "move_hover": "#1D4ED8",
    "copy_bg": "#0284C7",
    "copy_hover": "#0369A1",
    "folder_bg": "#0369A1",
    "sync_bg": "#0284C7",
    "program_bg": "#1E40AF",
    "window_bg": "#3B5E91",
    "power_bg": "#0F2A56",
    "lock_bg": "#0369A1",
    "badge_bg": "#F4F8FE",
    "badge_border": "#C5D7F0",
    "badge_fg": "#10284D",
    "inactive_badge_bg": "#E9F0FA",
    "inactive_badge_fg": "#8EA3C3",
    "switch_off": "#C2D3EA",
    "switch_on": "#2563EB",
    "switch_thumb": "#FFFFFF",
    "open_bg": "#FFFFFF",
    "open_hover": "#E6F0FD",
    "open_border": "#C5D7F0",
    "open_fg": "#13305C",
    "edit_bg": "#E6F0FF",
    "edit_hover": "#2563EB",
    "edit_hover_fg": "#FFFFFF",
    "edit_border": "#93C5FD",
    "edit_fg": "#1D4ED8",
    "delete_bg": "#EDF3FB",
    "delete_hover": "#1E3A8A",
    "delete_hover_fg": "#FFFFFF",
    "delete_border": "#B8CCE8",
    "delete_fg": "#1E3A68",
    "status_active": "#0EA5E9",
    "status_active_soft": "#E0F2FE",
    "status_paused": "#64748B",
    "status_paused_soft": "#E2E8F0",
    "info_bg": "#E8F2FF",
    "info_border": "#93C5FD",
    "info_fg": "#153266",
    "scrollbar_handle": "#BFD3EE",
    "scrollbar_hover": "#93B4E2",
    "shadow": "#182563EB",
}

DARK_PALETTE: dict[str, str] = {
    "sidebar": "#070D19",
    "bg": "#0B1221",
    "surface": "#111C31",
    "surface_alt": "#182744",
    "card": "#111C31",
    "card_hover": "#172745",
    "card_inactive": "#0E1729",
    "hover": "#1E3156",
    "border": "#1F3357",
    "border_hover": "#3B82F6",
    "input_bg": "#0B1324",
    "fg": "#EFF6FF",
    "muted": "#8AA4CB",
    "dim_fg": "#51698F",
    "accent": "#3B82F6",
    "accent_hover": "#60A5FA",
    "accent_pressed": "#2563EB",
    "accent_soft": "#132952",
    "accent_border": "#2563EB",
    "move_bg": "#2563EB",
    "move_hover": "#3B82F6",
    "copy_bg": "#0284C7",
    "copy_hover": "#0EA5E9",
    "folder_bg": "#0284C7",
    "sync_bg": "#0EA5E9",
    "program_bg": "#1D4ED8",
    "window_bg": "#2B4C7E",
    "power_bg": "#1E3A8A",
    "lock_bg": "#0369A1",
    "badge_bg": "#0D1628",
    "badge_border": "#27416E",
    "badge_fg": "#DBEAFE",
    "inactive_badge_bg": "#15223B",
    "inactive_badge_fg": "#5A739A",
    "switch_off": "#25385A",
    "switch_on": "#3B82F6",
    "switch_thumb": "#FFFFFF",
    "open_bg": "#14223B",
    "open_hover": "#1E345C",
    "open_border": "#284270",
    "open_fg": "#DBEAFE",
    "edit_bg": "#132952",
    "edit_hover": "#2563EB",
    "edit_hover_fg": "#FFFFFF",
    "edit_border": "#2563EB",
    "edit_fg": "#93C5FD",
    "delete_bg": "#16243E",
    "delete_hover": "#1D4ED8",
    "delete_hover_fg": "#FFFFFF",
    "delete_border": "#2D4775",
    "delete_fg": "#BFDBFE",
    "status_active": "#38BDF8",
    "status_active_soft": "#0E2A47",
    "status_paused": "#7C93B5",
    "status_paused_soft": "#172338",
    "info_bg": "#12264A",
    "info_border": "#2563EB",
    "info_fg": "#DBEAFE",
    "scrollbar_handle": "#27406B",
    "scrollbar_hover": "#3B5E98",
    "shadow": "#30000000",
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


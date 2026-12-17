"""PySide6 blue-only theme system, vector icons, and animated custom Qt widgets."""

from __future__ import annotations

import ctypes
import math
from pathlib import Path
from typing import Callable

try:
    import winreg
except ImportError:  # pragma: no cover - Windows-only module
    winreg = None  # type: ignore[assignment]

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QCheckBox,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.config.models import ThemeMode
from src.core.file_ops import validate_folder_name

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


def build_stylesheet(p: dict[str, str]) -> str:
    """Generate the cohesive blue-only Qt Style Sheet (QSS) for the active theme."""
    return f"""
    QMainWindow, QDialog {{
        background-color: {p['bg']};
        color: {p['fg']};
        font-family: "Segoe UI", sans-serif;
    }}
    QWidget {{
        color: {p['fg']};
        font-family: "Segoe UI", sans-serif;
    }}
    QToolTip {{
        background-color: {p['surface']};
        color: {p['fg']};
        border: 1px solid {p['border_hover']};
        border-radius: 8px;
        padding: 6px 10px;
        font-size: 9pt;
    }}
    QFrame#Sidebar {{
        background-color: {p['sidebar']};
        border-right: 1px solid {p['border']};
    }}
    QFrame#ContentArea {{
        background-color: {p['bg']};
    }}
    QFrame#SurfaceCard {{
        background-color: {p['surface']};
        border: 1px solid {p['border']};
        border-radius: 14px;
    }}
    QFrame#ShortcutCard {{
        background-color: {p['card']};
        border: 1px solid {p['border']};
        border-radius: 12px;
    }}
    QFrame#ShortcutCard:hover {{
        background-color: {p['card_hover']};
        border: 1px solid {p['border_hover']};
    }}
    QFrame#ShortcutCard[inactive="true"] {{
        background-color: {p['card_inactive']};
        border: 1px solid {p['border']};
    }}
    QFrame#ShortcutCard[conflict="true"] {{
        border: 1.5px solid {p['accent']};
    }}
    QFrame#PathBox {{
        background-color: {p['input_bg']};
        border: 1px solid {p['border']};
        border-radius: 9px;
    }}
    QFrame#InfoBanner {{
        background-color: {p['info_bg']};
        border: 1px solid {p['info_border']};
        border-radius: 12px;
    }}
    QFrame#SearchContainer {{
        background-color: {p['surface']};
        border: 1px solid {p['border']};
        border-radius: 10px;
    }}
    QFrame#SearchContainer:focus-within {{
        border: 1.5px solid {p['accent']};
    }}
    QFrame#StatusCard {{
        background-color: transparent;
        border-radius: 10px;
    }}
    QFrame#StatusCard:hover {{
        background-color: {p['hover']};
    }}
    QLineEdit {{
        background-color: {p['input_bg']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 10px;
        padding: 8px 12px;
        font-size: 10pt;
        selection-background-color: {p['accent']};
        selection-color: #FFFFFF;
    }}
    QLineEdit:focus {{
        border: 1.5px solid {p['accent']};
        background-color: {p['surface']};
    }}
    QLineEdit#SearchInput {{
        background-color: transparent;
        border: none;
        padding: 4px 4px;
        font-size: 9.5pt;
    }}
    QLineEdit#HotkeyCapture {{
        font-family: "Consolas", "Cascadia Mono", monospace;
        font-size: 12pt;
        font-weight: 700;
        padding: 10px 14px;
        border: 1.5px solid {p['border']};
        border-radius: 10px;
        background-color: {p['input_bg']};
        color: {p['fg']};
    }}
    QLineEdit#HotkeyCapture:focus {{
        border: 2px solid {p['accent']};
        background-color: {p['surface']};
    }}
    QComboBox {{
        background-color: {p['input_bg']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 10px;
        padding: 9px 14px;
        font-size: 10pt;
        font-weight: 600;
        min-height: 22px;
    }}
    QComboBox:hover, QComboBox:focus {{
        border: 1.5px solid {p['accent']};
        background-color: {p['surface']};
    }}
    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: top right;
        width: 34px;
        border: none;
    }}
    QComboBox QAbstractItemView {{
        background-color: {p['surface']};
        color: {p['fg']};
        border: 1px solid {p['border_hover']};
        border-radius: 10px;
        padding: 4px;
        outline: 0;
        selection-background-color: {p['accent_soft']};
        selection-color: {p['accent']};
    }}
    QComboBox QAbstractItemView::item {{
        padding: 8px 12px;
        border-radius: 6px;
        min-height: 24px;
    }}
    QComboBox QAbstractItemView::item:hover {{
        background-color: {p['hover']};
    }}
    QTextEdit {{
        background-color: {p['input_bg']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 10px;
        padding: 14px;
        font-size: 10pt;
    }}
    QPushButton#PrimaryBtn {{
        background-color: {p['accent']};
        color: #FFFFFF;
        border: none;
        border-radius: 10px;
        padding: 8px 18px;
        font-size: 9.5pt;
        font-weight: 600;
        min-height: 20px;
    }}
    QPushButton#PrimaryBtn:hover {{
        background-color: {p['accent_hover']};
    }}
    QPushButton#PrimaryBtn:pressed {{
        background-color: {p['accent_pressed']};
    }}
    QPushButton#SecondaryBtn {{
        background-color: {p['surface']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 10px;
        padding: 8px 16px;
        font-size: 9.5pt;
        font-weight: 600;
        min-height: 20px;
    }}
    QPushButton#SecondaryBtn:hover {{
        background-color: {p['hover']};
        border: 1px solid {p['border_hover']};
    }}
    QPushButton#IconBtn {{
        background-color: {p['surface']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 10px;
        padding: 6px;
    }}
    QPushButton#IconBtn:hover {{
        background-color: {p['hover']};
        border: 1px solid {p['border_hover']};
    }}
    QPushButton#SidebarIconBtn {{
        background-color: transparent;
        border: none;
        border-radius: 9px;
        padding: 4px;
    }}
    QPushButton#SidebarIconBtn:hover {{
        background-color: {p['hover']};
    }}
    QPushButton#QuickFilterBtn {{
        background-color: {p['surface']};
        color: {p['accent']};
        border: 1px solid {p['border']};
        border-radius: 14px;
        padding: 4px 12px;
        font-size: 8.5pt;
        font-weight: 600;
    }}
    QPushButton#QuickFilterBtn:hover {{
        background-color: {p['accent_soft']};
        border: 1px solid {p['accent_border']};
    }}
    QPushButton#QuickFilterBtn[active="true"] {{
        background-color: {p['accent']};
        color: #FFFFFF;
        border: 1px solid {p['accent']};
    }}
    QPushButton#TabPill {{
        background-color: {p['surface']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 10px;
        padding: 8px 16px;
        font-size: 9.5pt;
        font-weight: 600;
    }}
    QPushButton#TabPill:hover {{
        background-color: {p['hover']};
        border: 1px solid {p['border_hover']};
    }}
    QPushButton#TabPill[active="true"] {{
        background-color: {p['accent']};
        color: #FFFFFF;
        border: 1px solid {p['accent']};
    }}
    QPushButton#RowOpenBtn {{
        background-color: {p['open_bg']};
        color: {p['open_fg']};
        border: 1px solid {p['open_border']};
        border-radius: 9px;
        padding: 6px 12px;
        font-size: 8.8pt;
        font-weight: 600;
        min-height: 22px;
    }}
    QPushButton#RowOpenBtn:hover {{
        background-color: {p['open_hover']};
        border: 1px solid {p['border_hover']};
    }}
    QPushButton#RowEditBtn {{
        background-color: {p['edit_bg']};
        color: {p['edit_fg']};
        border: 1px solid {p['edit_border']};
        border-radius: 9px;
        padding: 6px 12px;
        font-size: 8.8pt;
        font-weight: 600;
        min-height: 22px;
    }}
    QPushButton#RowEditBtn:hover {{
        background-color: {p['edit_hover']};
        color: {p['edit_hover_fg']};
        border: 1px solid {p['edit_hover']};
    }}
    QPushButton#RowDeleteBtn {{
        background-color: {p['delete_bg']};
        color: {p['delete_fg']};
        border: 1px solid {p['delete_border']};
        border-radius: 9px;
        padding: 6px 12px;
        font-size: 8.8pt;
        font-weight: 600;
        min-height: 22px;
    }}
    QPushButton#RowDeleteBtn:hover {{
        background-color: {p['delete_hover']};
        color: {p['delete_hover_fg']};
        border: 1px solid {p['delete_hover']};
    }}
    QPushButton#ClearSearchBtn {{
        background-color: transparent;
        color: {p['muted']};
        border: none;
        border-radius: 8px;
        font-size: 11pt;
        font-weight: 700;
        padding: 0px 4px;
    }}
    QPushButton#ClearSearchBtn:hover {{
        color: {p['accent']};
        background-color: {p['accent_soft']};
    }}
    QScrollArea {{
        border: none;
        background-color: transparent;
    }}
    QScrollArea > QWidget > QWidget {{
        background-color: transparent;
    }}
    QScrollBar:vertical {{
        background-color: transparent;
        width: 10px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background-color: {p['scrollbar_handle']};
        border-radius: 5px;
        min-height: 30px;
    }}
    QScrollBar::handle:vertical:hover {{
        background-color: {p['scrollbar_hover']};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: none;
        height: 0px;
    }}
    """


def create_vector_icon(name: str, color: str, size: int = 18) -> QIcon:
    """Draw a crisp HiDPI vector ``QIcon`` using ``QPainter`` primitives."""
    scale = 2
    dim = size * scale
    pixmap = QPixmap(dim, dim)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    qcolor = QColor(color)
    pen = QPen(qcolor, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    s = float(size)
    cx = s / 2.0
    cy = s / 2.0

    if name == "dashboard":
        g = s * 0.17
        b = s * 0.27
        painter.drawRoundedRect(QRectF(g, g, b, b), 2, 2)
        painter.drawRoundedRect(QRectF(s - g - b, g, b, b), 2, 2)
        painter.drawRoundedRect(QRectF(g, s - g - b, b, b), 2, 2)
        painter.drawRoundedRect(QRectF(s - g - b, s - g - b, b, b), 2, 2)
    elif name == "files":
        painter.drawLine(QPointF(s * 0.2, s * 0.36), QPointF(s * 0.8, s * 0.36))
        painter.drawLine(QPointF(s * 0.64, s * 0.20), QPointF(s * 0.8, s * 0.36))
        painter.drawLine(QPointF(s * 0.64, s * 0.52), QPointF(s * 0.8, s * 0.36))
        painter.drawLine(QPointF(s * 0.8, s * 0.68), QPointF(s * 0.2, s * 0.68))
        painter.drawLine(QPointF(s * 0.36, s * 0.52), QPointF(s * 0.2, s * 0.68))
        painter.drawLine(QPointF(s * 0.36, s * 0.84), QPointF(s * 0.2, s * 0.68))
    elif name == "program":
        path = QPainterPath()
        path.moveTo(s * 0.30, s * 0.20)
        path.lineTo(s * 0.78, s * 0.50)
        path.lineTo(s * 0.30, s * 0.80)
        path.closeSubpath()
        painter.setBrush(qcolor)
        painter.drawPath(path)
    elif name == "system":
        path = QPainterPath()
        path.moveTo(s * 0.56, s * 0.14)
        path.lineTo(s * 0.26, s * 0.54)
        path.lineTo(s * 0.50, s * 0.54)
        path.lineTo(s * 0.44, s * 0.86)
        path.lineTo(s * 0.74, s * 0.46)
        path.lineTo(s * 0.50, s * 0.46)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "history":
        painter.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68))
        painter.drawLine(QPointF(cx, cy), QPointF(cx, s * 0.30))
        painter.drawLine(QPointF(cx, cy), QPointF(s * 0.66, cy + s * 0.08))
    elif name == "settings":
        for i in range(8):
            ang = i * (math.pi / 4.0)
            painter.drawLine(
                QPointF(cx + math.cos(ang) * s * 0.27, cy + math.sin(ang) * s * 0.27),
                QPointF(cx + math.cos(ang) * s * 0.40, cy + math.sin(ang) * s * 0.40),
            )
        painter.drawEllipse(QRectF(cx - s * 0.24, cy - s * 0.24, s * 0.48, s * 0.48))
        painter.setBrush(qcolor)
        painter.drawEllipse(QRectF(cx - s * 0.09, cy - s * 0.09, s * 0.18, s * 0.18))
    elif name == "legal":
        painter.drawRoundedRect(QRectF(s * 0.22, s * 0.14, s * 0.56, s * 0.72), 2.5, 2.5)
        painter.drawLine(QPointF(s * 0.34, s * 0.36), QPointF(s * 0.66, s * 0.36))
        painter.drawLine(QPointF(s * 0.34, s * 0.52), QPointF(s * 0.66, s * 0.52))
        painter.drawLine(QPointF(s * 0.34, s * 0.68), QPointF(s * 0.54, s * 0.68))
    elif name == "folder":
        path = QPainterPath()
        path.moveTo(s * 0.15, s * 0.26)
        path.lineTo(s * 0.40, s * 0.26)
        path.lineTo(s * 0.48, s * 0.36)
        path.lineTo(s * 0.85, s * 0.36)
        path.lineTo(s * 0.85, s * 0.76)
        path.lineTo(s * 0.15, s * 0.76)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "edit":
        painter.drawLine(QPointF(s * 0.22, s * 0.78), QPointF(s * 0.72, s * 0.28))
        painter.drawLine(QPointF(s * 0.62, s * 0.18), QPointF(s * 0.82, s * 0.38))
        tip = QPainterPath()
        tip.moveTo(s * 0.16, s * 0.84)
        tip.lineTo(s * 0.32, s * 0.78)
        tip.lineTo(s * 0.22, s * 0.68)
        tip.closeSubpath()
        painter.setBrush(qcolor)
        painter.drawPath(tip)
    elif name == "trash":
        painter.drawLine(QPointF(s * 0.18, s * 0.28), QPointF(s * 0.82, s * 0.28))
        painter.drawLine(QPointF(s * 0.38, s * 0.17), QPointF(s * 0.62, s * 0.17))
        body = QPainterPath()
        body.moveTo(s * 0.26, s * 0.32)
        body.lineTo(s * 0.74, s * 0.32)
        body.lineTo(s * 0.69, s * 0.82)
        body.lineTo(s * 0.31, s * 0.82)
        body.closeSubpath()
        painter.drawPath(body)
        painter.drawLine(QPointF(s * 0.43, s * 0.45), QPointF(s * 0.43, s * 0.70))
        painter.drawLine(QPointF(s * 0.57, s * 0.45), QPointF(s * 0.57, s * 0.70))
    elif name == "sun":
        painter.drawEllipse(QRectF(cx - s * 0.18, cy - s * 0.18, s * 0.36, s * 0.36))
        for i in range(8):
            ang = i * (math.pi / 4.0)
            painter.drawLine(
                QPointF(cx + math.cos(ang) * s * 0.28, cy + math.sin(ang) * s * 0.28),
                QPointF(cx + math.cos(ang) * s * 0.40, cy + math.sin(ang) * s * 0.40),
            )
    elif name == "moon":
        path = QPainterPath()
        path.addEllipse(QRectF(s * 0.20, s * 0.18, s * 0.60, s * 0.62))
        cut = QPainterPath()
        cut.addEllipse(QRectF(s * 0.38, s * 0.10, s * 0.56, s * 0.56))
        crescent = path.subtracted(cut)
        painter.setBrush(qcolor)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(crescent)
    elif name == "search":
        painter.drawEllipse(QRectF(s * 0.18, s * 0.18, s * 0.46, s * 0.46))
        painter.drawLine(QPointF(s * 0.58, s * 0.58), QPointF(s * 0.82, s * 0.82))
    elif name == "plus":
        painter.drawLine(QPointF(cx, s * 0.22), QPointF(cx, s * 0.78))
        painter.drawLine(QPointF(s * 0.22, cy), QPointF(s * 0.78, cy))
    elif name == "back":
        painter.drawLine(QPointF(s * 0.76, cy), QPointF(s * 0.24, cy))
        painter.drawLine(QPointF(s * 0.46, s * 0.26), QPointF(s * 0.24, cy))
        painter.drawLine(QPointF(s * 0.46, s * 0.74), QPointF(s * 0.24, cy))
    elif name == "collapse":
        painter.drawLine(QPointF(s * 0.52, s * 0.26), QPointF(s * 0.28, cy))
        painter.drawLine(QPointF(s * 0.28, cy), QPointF(s * 0.52, s * 0.74))
        painter.drawLine(QPointF(s * 0.74, s * 0.26), QPointF(s * 0.50, cy))
        painter.drawLine(QPointF(s * 0.50, cy), QPointF(s * 0.74, s * 0.74))
    elif name == "expand":
        painter.drawLine(QPointF(s * 0.26, s * 0.26), QPointF(s * 0.50, cy))
        painter.drawLine(QPointF(s * 0.50, cy), QPointF(s * 0.26, s * 0.74))
        painter.drawLine(QPointF(s * 0.48, s * 0.26), QPointF(s * 0.72, cy))
        painter.drawLine(QPointF(s * 0.72, cy), QPointF(s * 0.48, s * 0.74))
    elif name == "undo":
        painter.drawArc(QRectF(s * 0.24, s * 0.30, s * 0.54, s * 0.50), -40 * 16, 210 * 16)
        painter.drawLine(QPointF(s * 0.20, s * 0.42), QPointF(s * 0.34, s * 0.24))
        painter.drawLine(QPointF(s * 0.20, s * 0.42), QPointF(s * 0.38, s * 0.44))
    elif name == "shield":
        path = QPainterPath()
        path.moveTo(cx, s * 0.14)
        path.lineTo(s * 0.80, s * 0.26)
        path.lineTo(s * 0.80, s * 0.50)
        path.quadTo(s * 0.80, s * 0.74, cx, s * 0.86)
        path.quadTo(s * 0.20, s * 0.74, s * 0.20, s * 0.50)
        path.lineTo(s * 0.20, s * 0.26)
        path.closeSubpath()
        painter.drawPath(path)

    painter.end()
    return QIcon(pixmap)


class BrandOrbWidget(QWidget):
    """Smooth radial-gradient sapphire orb logo drawn with Qt Antialiasing."""

    def __init__(self, size: int = 34, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        grad = QRadialGradient(QPointF(w * 0.35, w * 0.30), w * 0.65)
        grad.setColorAt(0.0, QColor("#DBEAFE"))
        grad.setColorAt(0.35, QColor("#60A5FA"))
        grad.setColorAt(0.75, QColor("#2563EB"))
        grad.setColorAt(1.0, QColor("#1E3A8A"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(QRectF(1.5, 1.5, w - 3.0, w - 3.0))
        painter.end()


class AnimatedToggleSwitch(QAbstractButton):
    """Hardware-smooth animated pill toggle switch using ``QPropertyAnimation``."""

    toggled_value = Signal(bool)

    def __init__(
        self,
        checked: bool = False,
        on_color: str = "#2563EB",
        off_color: str = "#C2D3EA",
        thumb_color: str = "#FFFFFF",
        width: int = 42,
        height: int = 22,
        tooltip: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(width, height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if tooltip:
            self.setToolTip(tooltip)

        self._on_color = QColor(on_color)
        self._off_color = QColor(off_color)
        self._thumb_color = QColor(thumb_color)
        self._offset: float = 1.0 if checked else 0.0

        self._anim = QPropertyAnimation(self, b"thumb_offset", self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.clicked.connect(self._handle_click)

    def set_colors(self, on_color: str, off_color: str, thumb_color: str = "#FFFFFF") -> None:
        """Update switch colors cleanly when theme changes."""
        self._on_color = QColor(on_color)
        self._off_color = QColor(off_color)
        self._thumb_color = QColor(thumb_color)
        self.update()

    def set_checked_silent(self, checked: bool, animate: bool = False) -> None:
        """Update checked state without emitting ``toggled_value``."""
        self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(False)
        target = 1.0 if checked else 0.0
        if animate:
            self._animate_to(target)
        else:
            self._offset = target
            self.update()

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, val: float) -> None:
        self._offset = val
        self.update()

    thumb_offset = Property(float, _get_offset, _set_offset)

    def _handle_click(self) -> None:
        checked = self.isChecked()
        self._animate_to(1.0 if checked else 0.0)
        self.toggled_value.emit(checked)

    def _animate_to(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(target)
        self._anim.start()

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        t = max(0.0, min(1.0, self._offset))

        r = int(self._off_color.red() + (self._on_color.red() - self._off_color.red()) * t)
        g = int(self._off_color.green() + (self._on_color.green() - self._off_color.green()) * t)
        b = int(self._off_color.blue() + (self._on_color.blue() - self._off_color.blue()) * t)
        track_color = QColor(r, g, b)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_color)
        painter.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), h / 2.0, h / 2.0)

        margin = 3.0
        diam = h - margin * 2.0
        x = margin + (w - margin * 2.0 - diam) * t
        painter.setBrush(self._thumb_color)
        painter.drawEllipse(QRectF(x, margin, diam, diam))
        painter.end()


class SidebarNavButton(QPushButton):
    """Animated sidebar navigation pill with left blue accent bar, icon, label, and badge."""

    def __init__(
        self,
        icon_name: str,
        label: str,
        palette: dict[str, str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._label_text = label
        self._palette = palette
        self._active = False
        self._collapsed = False
        self._badge_count: int | None = None
        self._hovered = False

        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(label)

    def set_palette(self, palette: dict[str, str]) -> None:
        self._palette = palette
        self.update()

    def set_nav_state(
        self,
        active: bool | None = None,
        badge_count: int | None = None,
        collapsed: bool | None = None,
    ) -> None:
        if active is not None:
            self._active = active
        if badge_count is not None:
            self._badge_count = badge_count
        if collapsed is not None:
            self._collapsed = collapsed
        self.update()

    def enterEvent(self, event: object) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)  # type: ignore[arg-type]

    def leaveEvent(self, event: object) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)  # type: ignore[arg-type]

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p = self._palette
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)

        if self._active:
            painter.setBrush(QColor(p["accent_soft"]))
            painter.setPen(QPen(QColor(p["accent_border"]), 1.0))
            painter.drawRoundedRect(rect, 10.0, 10.0)
            # Crisp left accent indicator bar
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p["accent"]))
            painter.drawRoundedRect(QRectF(2.5, 8.0, 4.0, self.height() - 16.0), 2.0, 2.0)
            icon_color = p["accent"]
            text_color = p["fg"]
        elif self._hovered:
            painter.setBrush(QColor(p["hover"]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 10.0, 10.0)
            icon_color = p["accent"]
            text_color = p["fg"]
        else:
            icon_color = p["muted"]
            text_color = p["muted"]

        icon = create_vector_icon(self._icon_name, icon_color, size=18)
        if self._collapsed:
            icon_x = int((self.width() - 18) / 2)
            icon_y = int((self.height() - 18) / 2)
            icon.paint(painter, icon_x, icon_y, 18, 18)
        else:
            icon.paint(painter, 14, int((self.height() - 18) / 2), 18, 18)

            font = QFont("Segoe UI", 9)
            font.setWeight(QFont.Weight.DemiBold if self._active else QFont.Weight.Normal)
            painter.setFont(font)
            painter.setPen(QColor(text_color))

            right_reserve = 38 if (self._badge_count is not None and self._badge_count > 0) else 10
            text_rect = QRectF(40, 0, max(20, self.width() - 40 - right_reserve), self.height())
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self._label_text,
            )

            if self._badge_count is not None and self._badge_count > 0:
                badge_rect = QRectF(self.width() - 34, 10, 26, self.height() - 20)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(p["surface"] if self._active else p["surface_alt"]))
                painter.drawRoundedRect(badge_rect, 9.0, 9.0)
                b_font = QFont("Segoe UI", 8)
                b_font.setWeight(QFont.Weight.DemiBold)
                painter.setFont(b_font)
                painter.setPen(QColor(p["accent"] if self._active else p["muted"]))
                painter.drawText(
                    badge_rect,
                    Qt.AlignmentFlag.AlignCenter,
                    str(self._badge_count),
                )

        painter.end()


class ElidedPathLabel(QLabel):
    """Single-line label that elides long paths with ``...`` and auto-enables full tooltip."""

    def __init__(self, full_text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full_text = full_text
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(80)
        self._update_elided()

    def set_full_text(self, full_text: str) -> None:
        self._full_text = full_text
        self._update_elided()

    def resizeEvent(self, event: object) -> None:
        super().resizeEvent(event)  # type: ignore[arg-type]
        self._update_elided()

    def _update_elided(self) -> None:
        avail = max(40, self.width() - 4)
        metrics = QFontMetrics(self.font())
        elided = metrics.elidedText(self._full_text, Qt.TextElideMode.ElideRight, avail)
        super().setText(elided)
        if elided != self._full_text:
            self.setToolTip(self._full_text)
        else:
            self.setToolTip("")


class AnimatedStackedWidget(QStackedWidget):
    """``QStackedWidget`` providing a smooth opacity fade-in on view changes."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fade_anim: QPropertyAnimation | None = None

    def setCurrentWidgetAnimated(self, widget: QWidget) -> None:
        """Switch to ``widget`` with a fast, subtle opacity transition."""
        if self.currentWidget() is widget:
            return
        self.setCurrentWidget(widget)
        effect = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(150)
        anim.setStartValue(0.35)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(lambda: widget.setGraphicsEffect(None))
        self._fade_anim = anim
        anim.start()


def apply_subtle_shadow(widget: QWidget, palette: dict[str, str], is_dark: bool) -> None:
    """Attach a light elevation shadow to cards in Light Mode."""
    if is_dark:
        widget.setGraphicsEffect(None)
        return
    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(14)
    shadow.setOffset(0, 2)
    shadow.setColor(QColor(palette["shadow"]))
    widget.setGraphicsEffect(shadow)


class ActionConfirmationDialog(QDialog):
    """Topmost Qt 6 confirmation dialog styled in the active blue theme."""

    def __init__(
        self,
        title: str,
        action_label: str,
        detail_message: str,
        palette: dict[str, str],
        is_dark: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setMinimumWidth(440)
        self.setStyleSheet(build_stylesheet(palette))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 20, 20, 20)

        card = QFrame()
        card.setObjectName("SurfaceCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(22, 20, 22, 20)
        card_layout.setSpacing(12)

        badge = QLabel(action_label)
        badge.setStyleSheet(
            f"background-color: {palette['accent_soft']}; color: {palette['accent']};"
            f"border: 1px solid {palette['accent_border']}; border-radius: 12px;"
            "padding: 4px 12px; font-weight: 600; font-size: 9pt;"
        )
        badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        card_layout.addWidget(badge)

        heading = QLabel("¿Confirmar ejecución del atajo?")
        heading.setStyleSheet(f"font-size: 13pt; font-weight: 700; color: {palette['fg']};")
        card_layout.addWidget(heading)

        detail = QLabel(detail_message)
        detail.setWordWrap(True)
        detail.setStyleSheet(f"font-size: 10pt; color: {palette['muted']};")
        card_layout.addWidget(detail)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancelar")
        cancel_btn.setObjectName("SecondaryBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        confirm_btn = QPushButton("Confirmar")
        confirm_btn.setObjectName("PrimaryBtn")
        confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        confirm_btn.setDefault(True)
        confirm_btn.clicked.connect(self.accept)
        btn_row.addWidget(confirm_btn)

        card_layout.addSpacing(8)
        card_layout.addLayout(btn_row)
        outer.addWidget(card)

        apply_windows_titlebar_theme(self, is_dark)

    @property
    def confirmed(self) -> bool:
        """Return True if the user clicked Confirmar."""
        return self.result() == int(QDialog.DialogCode.Accepted)


class CreateFolderDialog(QDialog):
    """Topmost Qt 6 modal prompt asking for the new directory name inside ``parent_dir``."""

    def __init__(
        self,
        parent_dir: str,
        palette: dict[str, str],
        is_dark: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._parent_dir = Path(parent_dir)
        self._palette = palette
        self._folder_name: str | None = None

        self.setWindowTitle("Crear carpeta nueva")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setMinimumWidth(480)
        self.setStyleSheet(build_stylesheet(palette))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 20, 20, 20)

        card = QFrame()
        card.setObjectName("SurfaceCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(22, 20, 22, 20)
        card_layout.setSpacing(10)

        badge = QLabel("📁  Crear carpeta")
        badge.setStyleSheet(
            f"background-color: {palette['accent_soft']}; color: {palette['accent']};"
            f"border: 1px solid {palette['accent_border']}; border-radius: 12px;"
            "padding: 4px 12px; font-weight: 600; font-size: 9pt;"
        )
        badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        card_layout.addWidget(badge)

        heading = QLabel("Nombre del nuevo directorio")
        heading.setStyleSheet(f"font-size: 13pt; font-weight: 700; color: {palette['fg']};")
        card_layout.addWidget(heading)

        loc_box = QFrame()
        loc_box.setObjectName("PathBox")
        loc_row = QHBoxLayout(loc_box)
        loc_row.setContentsMargins(10, 7, 10, 7)
        loc_row.setSpacing(7)
        loc_icon = QLabel()
        loc_icon.setFixedSize(15, 15)
        loc_icon.setPixmap(create_vector_icon("folder", palette["muted"], 15).pixmap(15, 15))
        loc_row.addWidget(loc_icon)
        loc_lbl = ElidedPathLabel(str(self._parent_dir))
        loc_lbl.setStyleSheet(f"font-size: 9pt; color: {palette['muted']};")
        loc_row.addWidget(loc_lbl, 1)
        card_layout.addWidget(loc_box)

        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("Ej. Nuevo Proyecto  o  2026/Facturas")
        self._name_edit.textChanged.connect(self._refresh_validation)
        self._name_edit.returnPressed.connect(self._handle_submit)
        card_layout.addWidget(self._name_edit)

        self._status_lbl = QLabel("Puedes crear subcarpetas separando con / o \\.")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setStyleSheet(f"font-size: 8.5pt; color: {palette['muted']};")
        card_layout.addWidget(self._status_lbl)

        self._open_after_chk = QCheckBox("Abrir carpeta creada en el Explorador")
        self._open_after_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_after_chk.setStyleSheet(f"font-size: 9pt; color: {palette['fg']};")
        card_layout.addWidget(self._open_after_chk)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancelar")
        cancel_btn.setObjectName("SecondaryBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self._create_btn = QPushButton("Crear carpeta")
        self._create_btn.setObjectName("PrimaryBtn")
        self._create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._create_btn.setDefault(True)
        self._create_btn.setEnabled(False)
        self._create_btn.clicked.connect(self._handle_submit)
        btn_row.addWidget(self._create_btn)

        card_layout.addSpacing(6)
        card_layout.addLayout(btn_row)
        outer.addWidget(card)

        apply_windows_titlebar_theme(self, is_dark)
        self._name_edit.setFocus()

    @property
    def folder_name(self) -> str | None:
        """Return the validated folder name if accepted, or ``None`` if cancelled."""
        return self._folder_name

    @property
    def open_after_create(self) -> bool:
        """Return True if the user asked to open the created folder in File Explorer."""
        return self._open_after_chk.isChecked()

    def _refresh_validation(self, text: str) -> None:
        p = self._palette
        cleaned = text.strip()
        if not cleaned:
            self._create_btn.setEnabled(False)
            self._status_lbl.setText("Puedes crear subcarpetas separando con / o \\.")
            self._status_lbl.setStyleSheet(f"font-size: 8.5pt; color: {p['muted']};")
            return

        try:
            segments = validate_folder_name(cleaned)
        except ValueError as exc:
            self._create_btn.setEnabled(False)
            self._status_lbl.setText(f"⚠  {exc}")
            self._status_lbl.setStyleSheet(
                f"font-size: 8.5pt; font-weight: 600; color: {p['accent']};"
            )
            return

        candidate = self._parent_dir.joinpath(*segments)
        if candidate.exists():
            self._create_btn.setEnabled(False)
            self._status_lbl.setText(f"⚠  Ya existe '{candidate.name}' en esta ubicación.")
            self._status_lbl.setStyleSheet(
                f"font-size: 8.5pt; font-weight: 600; color: {p['accent']};"
            )
            return

        self._create_btn.setEnabled(True)
        self._status_lbl.setText(f"✓  Se creará: {candidate}")
        self._status_lbl.setStyleSheet(
            f"font-size: 8.5pt; font-weight: 600; color: {p['status_active']};"
        )

    def _handle_submit(self) -> None:
        cleaned = self._name_edit.text().strip()
        if not cleaned or not self._create_btn.isEnabled():
            return
        try:
            validate_folder_name(cleaned)
        except ValueError:
            return
        self._folder_name = cleaned
        self.accept()

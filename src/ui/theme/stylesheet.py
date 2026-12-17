"""Cohesive blue-only Qt 6 stylesheet builder."""

from __future__ import annotations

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


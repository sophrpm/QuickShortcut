"""Minimalist Windows 11 Fluent Qt 6 stylesheet builder (neutral ramp + single accent)."""

from __future__ import annotations


def build_stylesheet(p: dict[str, str]) -> str:
    """Generate a restrained, native-feeling Qt Style Sheet (QSS) without decorative clutter."""
    return f"""
    QMainWindow, QDialog, QMessageBox {{
        background-color: {p['bg']};
        color: {p['fg']};
        font-family: "Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI", sans-serif;
    }}
    QWidget {{
        color: {p['fg']};
        font-family: "Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI", sans-serif;
    }}
    QToolTip {{
        background-color: {p['surface']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 5px 9px;
        font-size: 8.5pt;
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
        border-radius: 8px;
    }}
    QFrame#ShortcutCard {{
        background-color: {p['card']};
        border: 1px solid {p['border']};
        border-radius: 8px;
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
        border: 1px solid {p.get('warning', p['accent'])};
    }}
    QFrame#PathBox {{
        background-color: {p['surface_alt']};
        border: 1px solid {p['border']};
        border-radius: 6px;
    }}
    QFrame#InfoBanner {{
        background-color: {p['info_bg']};
        border: 1px solid {p['info_border']};
        border-radius: 8px;
    }}
    QFrame#SearchContainer {{
        background-color: {p['input_bg']};
        border: 1px solid {p['border']};
        border-radius: 6px;
    }}
    QFrame#SearchContainer:focus-within {{
        border: 1px solid {p['accent']};
    }}
    QFrame#StatusCard {{
        background-color: transparent;
        border-radius: 6px;
    }}
    QFrame#StatusCard:hover {{
        background-color: {p['hover']};
    }}
    QLineEdit, QSpinBox {{
        background-color: {p['input_bg']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 6px 10px;
        font-size: 9.5pt;
        selection-background-color: {p['accent']};
        selection-color: #FFFFFF;
    }}
    QLineEdit:focus, QSpinBox:focus {{
        border: 1px solid {p['accent']};
        background-color: {p['surface']};
    }}
    QLineEdit#SearchInput {{
        background-color: transparent;
        border: none;
        padding: 3px 4px;
        font-size: 9pt;
    }}
    QLineEdit#HotkeyCapture {{
        font-family: "Cascadia Mono", "Consolas", monospace;
        font-size: 11pt;
        font-weight: 600;
        padding: 8px 12px;
        border: 1px solid {p['border']};
        border-radius: 6px;
        background-color: {p['input_bg']};
        color: {p['fg']};
    }}
    QLineEdit#HotkeyCapture:focus {{
        border: 1.5px solid {p['accent']};
        background-color: {p['surface']};
    }}
    QComboBox {{
        background-color: {p['input_bg']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 7px 12px;
        font-size: 9.5pt;
        font-weight: 500;
        min-height: 20px;
    }}
    QComboBox:hover, QComboBox:focus {{
        border: 1px solid {p['accent']};
        background-color: {p['surface']};
    }}
    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: top right;
        width: 30px;
        border: none;
    }}
    QComboBox QAbstractItemView {{
        background-color: {p['surface']};
        color: {p['fg']};
        border: 1px solid {p['border_hover']};
        border-radius: 6px;
        padding: 4px;
        outline: 0;
        selection-background-color: {p['accent_soft']};
        selection-color: {p['fg']};
    }}
    QComboBox QAbstractItemView::item {{
        padding: 6px 10px;
        border-radius: 4px;
        min-height: 22px;
    }}
    QComboBox QAbstractItemView::item:hover {{
        background-color: {p['hover']};
    }}
    QTextEdit {{
        background-color: {p['input_bg']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 12px;
        font-size: 9.5pt;
    }}
    QCheckBox {{
        spacing: 8px;
        font-size: 9pt;
        color: {p['fg']};
    }}
    QCheckBox::indicator {{
        width: 16px;
        height: 16px;
        border-radius: 4px;
        border: 1px solid {p['border_hover']};
        background-color: {p['input_bg']};
    }}
    QCheckBox::indicator:checked {{
        background-color: {p['accent']};
        border: 1px solid {p['accent']};
    }}
    QPushButton {{
        background-color: {p['surface']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 6px 14px;
        font-size: 9pt;
        font-weight: 500;
        min-height: 18px;
    }}
    QPushButton:hover {{
        background-color: {p['hover']};
        border-color: {p['border_hover']};
    }}
    QPushButton:pressed {{
        background-color: {p['surface_alt']};
    }}
    QPushButton#PrimaryBtn {{
        background-color: {p['accent']};
        color: #FFFFFF;
        border: 1px solid {p['accent']};
        border-radius: 6px;
        padding: 7px 16px;
        font-size: 9pt;
        font-weight: 600;
        min-height: 18px;
    }}
    QPushButton#PrimaryBtn:hover {{
        background-color: {p['accent_hover']};
        border-color: {p['accent_hover']};
    }}
    QPushButton#PrimaryBtn:pressed {{
        background-color: {p['accent_pressed']};
        border-color: {p['accent_pressed']};
    }}
    QPushButton#PrimaryBtn:disabled {{
        background-color: {p['surface_alt']};
        color: {p['dim_fg']};
        border-color: {p['border']};
    }}
    QPushButton#SecondaryBtn {{
        background-color: {p['surface']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 7px 14px;
        font-size: 9pt;
        font-weight: 500;
        min-height: 18px;
    }}
    QPushButton#SecondaryBtn:hover {{
        background-color: {p['hover']};
        border: 1px solid {p['border_hover']};
    }}
    QPushButton#IconBtn {{
        background-color: {p['surface']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 6px;
    }}
    QPushButton#IconBtn:hover {{
        background-color: {p['hover']};
        border: 1px solid {p['border_hover']};
    }}
    QPushButton#SidebarIconBtn {{
        background-color: transparent;
        border: none;
        border-radius: 6px;
        padding: 4px;
    }}
    QPushButton#SidebarIconBtn:hover {{
        background-color: {p['hover']};
    }}
    QPushButton#QuickFilterBtn {{
        background-color: {p['surface']};
        color: {p['muted']};
        border: 1px solid {p['border']};
        border-radius: 5px;
        padding: 4px 10px;
        font-size: 8.5pt;
        font-weight: 500;
    }}
    QPushButton#QuickFilterBtn:hover {{
        background-color: {p['hover']};
        color: {p['fg']};
        border: 1px solid {p['border_hover']};
    }}
    QPushButton#QuickFilterBtn[active="true"] {{
        background-color: {p['accent_soft']};
        color: {p['accent']};
        border: 1px solid {p['accent_border']};
        font-weight: 600;
    }}
    QPushButton#TabPill {{
        background-color: {p['surface']};
        color: {p['muted']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 6px 14px;
        font-size: 9pt;
        font-weight: 500;
    }}
    QPushButton#TabPill:hover {{
        background-color: {p['hover']};
        color: {p['fg']};
        border: 1px solid {p['border_hover']};
    }}
    QPushButton#TabPill[active="true"] {{
        background-color: {p['accent']};
        color: #FFFFFF;
        border: 1px solid {p['accent']};
        font-weight: 600;
    }}
    QPushButton#RowOpenBtn {{
        background-color: {p['open_bg']};
        color: {p['open_fg']};
        border: 1px solid {p['open_border']};
        border-radius: 6px;
        padding: 5px 10px;
        font-size: 8.5pt;
        font-weight: 500;
        min-height: 20px;
    }}
    QPushButton#RowOpenBtn:hover {{
        background-color: {p['open_hover']};
        border: 1px solid {p['border_hover']};
    }}
    QPushButton#RowEditBtn {{
        background-color: {p['edit_bg']};
        color: {p['edit_fg']};
        border: 1px solid {p['edit_border']};
        border-radius: 6px;
        padding: 5px 10px;
        font-size: 8.5pt;
        font-weight: 500;
        min-height: 20px;
    }}
    QPushButton#RowEditBtn:hover {{
        background-color: {p['edit_hover']};
        color: {p['edit_hover_fg']};
        border: 1px solid {p['accent_border']};
    }}
    QPushButton#RowDeleteBtn {{
        background-color: {p['delete_bg']};
        color: {p['delete_fg']};
        border: 1px solid {p['delete_border']};
        border-radius: 6px;
        padding: 5px 10px;
        font-size: 8.5pt;
        font-weight: 500;
        min-height: 20px;
    }}
    QPushButton#RowDeleteBtn:hover {{
        background-color: {p['delete_hover']};
        color: {p['delete_hover_fg']};
        border: 1px solid {p.get('danger_border', p['border_hover'])};
    }}
    QPushButton#ClearSearchBtn {{
        background-color: transparent;
        color: {p['muted']};
        border: none;
        border-radius: 4px;
        font-size: 11pt;
        font-weight: 600;
        padding: 0px 4px;
    }}
    QPushButton#ClearSearchBtn:hover {{
        color: {p['fg']};
        background-color: {p['hover']};
    }}
    QFileDialog QTreeView, QFileDialog QListView {{
        background-color: {p['surface']};
        color: {p['fg']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        alternate-background-color: {p['card_hover']};
        selection-background-color: {p['accent_soft']};
        selection-color: {p['fg']};
        outline: 0;
    }}
    QFileDialog QHeaderView::section {{
        background-color: {p['surface_alt']};
        color: {p['muted']};
        border: none;
        border-bottom: 1px solid {p['border']};
        padding: 5px 8px;
        font-size: 8.5pt;
        font-weight: 600;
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
        width: 8px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background-color: {p['scrollbar_handle']};
        border-radius: 4px;
        min-height: 28px;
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

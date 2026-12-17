"""Activity history card rendering for the QuickShortcut History view."""

from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout

from src.config.models import ActivityEntry
from src.shared.hotkeys import format_hotkey_display


def populate_history_cards(
    layout: QVBoxLayout,
    history: Sequence[ActivityEntry],
    palette: dict[str, str],
) -> None:
    """Populate ``layout`` with styled session activity history cards."""
    p = palette
    if not history:
        empty = QFrame()
        empty.setObjectName("SurfaceCard")
        el = QVBoxLayout(empty)
        el.setContentsMargins(28, 48, 28, 48)
        el.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t = QLabel("Sin actividad reciente")
        t.setStyleSheet("font-size: 13pt; font-weight: 700;")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s = QLabel("Aquí aparecerán los atajos que ejecutes durante esta sesión.")
        s.setStyleSheet(f"color: {p['muted']}; font-size: 9.5pt;")
        s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.addWidget(t)
        el.addWidget(s)
        layout.addWidget(empty)
        layout.addStretch(1)
        return

    for entry in history:
        card = QFrame()
        card.setObjectName("ShortcutCard")
        row = QHBoxLayout(card)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(10)

        badge = QLabel("✓" if entry.success else "!")
        badge.setFixedSize(26, 26)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            f"background-color: {p['accent_soft'] if entry.success else p['surface_alt']};"
            f"color: {p['accent'] if entry.success else p['muted']};"
            "border-radius: 13px; font-weight: 700;"
        )
        row.addWidget(badge)

        ts = QLabel(entry.timestamp)
        ts.setStyleSheet(
            f"font-family: 'Consolas', monospace; font-size: 9pt; color: {p['muted']};"
        )
        row.addWidget(ts)

        hk = QLabel(format_hotkey_display(entry.hotkey))
        hk.setStyleSheet(
            f"background-color: {p['badge_bg']}; color: {p['badge_fg']};"
            f"border: 1px solid {p['badge_border']}; border-radius: 8px;"
            "padding: 3px 10px; font-family: 'Consolas', monospace; font-weight: 700; font-size: 8.5pt;"
        )
        row.addWidget(hk)

        msg = QLabel(f"{entry.action_label}: {entry.summary}")
        msg.setWordWrap(True)
        msg.setStyleSheet("font-size: 9.5pt;")
        row.addWidget(msg, 1)

        layout.addWidget(card)
    layout.addStretch(1)

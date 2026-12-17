"""Public API for QuickShortcut application views and dialogs."""

from src.ui.views.history_page import populate_history_cards
from src.ui.views.legal_view import LegalView
from src.ui.views.progress_dialog import SpeedSparklineWidget, TransferProgressDialog
from src.ui.views.settings_view import SettingsView
from src.ui.views.shortcut_card import (
    ACTION_VISUALS,
    build_empty_card,
    build_shortcut_card,
    target_exists_safely,
)
from src.ui.views.shortcut_dialog import ShortcutDialog

__all__ = [
    "ACTION_VISUALS",
    "LegalView",
    "SettingsView",
    "ShortcutDialog",
    "SpeedSparklineWidget",
    "TransferProgressDialog",
    "build_empty_card",
    "build_shortcut_card",
    "populate_history_cards",
    "target_exists_safely",
]

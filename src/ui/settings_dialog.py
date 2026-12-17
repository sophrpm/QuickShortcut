"""Backward-compatible facade re-exporting ``SettingsView`` and ``LegalView``."""

from __future__ import annotations

from src.ui.views.legal_view import LegalView
from src.ui.views.settings_view import SettingsView

__all__ = ["LegalView", "SettingsView"]

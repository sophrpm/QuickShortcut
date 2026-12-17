"""Backward-compatible facade re-exporting ``src.features.syncer.ui``."""

from __future__ import annotations

from src.features.syncer.ui import SyncTableModel, SyncerWindow

__all__ = ["SyncTableModel", "SyncerWindow"]

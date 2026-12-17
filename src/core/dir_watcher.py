"""Backward-compatible facade delegating to ``src.features.syncer.watcher``."""

from __future__ import annotations

from src.features.syncer.watcher import RealTimeDirectoryWatcher

__all__ = ["RealTimeDirectoryWatcher"]

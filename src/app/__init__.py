"""Application orchestration package (composition root, signal bridge, instance guard)."""

from src.app.application import MAX_HISTORY_ITEMS, QuickMoveApplication
from src.app.instance_guard import (
    APP_USER_MODEL_ID,
    SINGLE_INSTANCE_MUTEX,
    acquire_single_instance_mutex,
    configure_windows_shell,
    release_mutex,
)
from src.app.signal_bridge import UiSignalBridge

__all__ = [
    "APP_USER_MODEL_ID",
    "MAX_HISTORY_ITEMS",
    "SINGLE_INSTANCE_MUTEX",
    "QuickMoveApplication",
    "UiSignalBridge",
    "acquire_single_instance_mutex",
    "configure_windows_shell",
    "release_mutex",
]

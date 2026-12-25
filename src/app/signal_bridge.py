"""Thread-safe Qt signal bridge marshalling worker-thread events onto the Qt GUI thread."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class UiSignalBridge(QObject):
    """Marshals background worker notifications, dialogs, and progress updates to Qt UI."""

    ui_state_dirty = Signal()
    restart_admin_requested = Signal()
    notify_requested = Signal(str, str)
    confirm_requested = Signal(str, str, str, object)
    conflict_requested = Signal(object, object)
    file_lock_requested = Signal(object, object)
    pick_folder_requested = Signal(str, str, object)
    create_folder_requested = Signal(str, object)
    syncer_requested = Signal(str)
    progress_open_requested = Signal(str, object)
    progress_update_requested = Signal(str, object)
    progress_finish_requested = Signal(str, object)

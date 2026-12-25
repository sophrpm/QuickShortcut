"""Slim PySide6 application entry point for QuickShortcut."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from PySide6.QtWidgets import QApplication

from src import __version__
from src.app import (
    APP_USER_MODEL_ID,
    SINGLE_INSTANCE_MUTEX,
    QuickMoveApplication,
    acquire_single_instance_mutex,
    configure_windows_shell,
    release_mutex,
)
from src.features.sistema import is_running_as_admin, set_startup_enabled
from src.ui.components.positioning import show_info_message
from src.ui.tray_icon import APP_NAME, load_tray_qicon
from src.utils.logger import get_logger, setup_logging

logger = get_logger("main")


def main() -> int:
    """Application entry point."""
    setup_logging()
    configure_windows_shell()

    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName(APP_NAME)
    qt_app.setApplicationVersion(__version__)
    qt_app.setQuitOnLastWindowClosed(False)
    qt_app.setWindowIcon(load_tray_qicon())

    restarting_elevated = "--elevated-restart" in sys.argv
    mutex_handle = acquire_single_instance_mutex(
        retries=25 if restarting_elevated else 1,
        delay_sec=0.1 if restarting_elevated else 0.0,
    )
    if mutex_handle is None:
        show_info_message(
            None,
            APP_NAME,
            (
                f"{APP_NAME} ya se está ejecutando.\n"
                "Busca su ícono en la bandeja del sistema (System Tray)."
            ),
        )
        return 0

    mutex_box: list[int | None] = [mutex_handle]

    def _release_active_mutex() -> None:
        if mutex_box[0] is not None:
            release_mutex(mutex_box[0])
            mutex_box[0] = None

    def _reacquire_active_mutex() -> None:
        if mutex_box[0] is None:
            mutex_box[0] = acquire_single_instance_mutex()

    try:
        app = QuickMoveApplication(
            qt_app,
            on_release_mutex=_release_active_mutex,
            on_reacquire_mutex=_reacquire_active_mutex,
        )
        return app.run()
    except Exception:  # noqa: BLE001
        logger.exception("Fatal unhandled exception in QuickMoveApplication.")
        return 1
    finally:
        _release_active_mutex()


__all__ = [
    "APP_USER_MODEL_ID",
    "SINGLE_INSTANCE_MUTEX",
    "QuickMoveApplication",
    "is_running_as_admin",
    "main",
    "set_startup_enabled",
    "threading",
]

if __name__ == "__main__":
    sys.exit(main())

"""Rotating file logging configuration stored in %APPDATA%."""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

APP_DIR_NAME = "QuickShortcut"
LOG_DIR_NAME = "logs"
LOG_FILE_NAME = "app.log"
MAX_LOG_BYTES = 2 * 1024 * 1024  # 2 MB
BACKUP_COUNT = 5


def get_app_data_dir() -> Path:
    """Return the application data directory under %APPDATA%.

    Creates the directory if it does not already exist. Falls back to the
    user's home directory if the APPDATA environment variable is unset.

    Returns:
        Path to ``%APPDATA%\\QuickShortcuts``.
    """
    appdata = os.environ.get("APPDATA")
    base_dir = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    app_dir = base_dir / APP_DIR_NAME
    if not app_dir.is_dir():
        app_dir.mkdir(parents=True, exist_ok=True)
    return app_dir


def get_log_file_path() -> Path:
    """Return the full path to the rotating log file.

    Ensures the logs subdirectory exists before returning.

    Returns:
        Path to ``%APPDATA%\\QuickShortcuts\\logs\\app.log``.
    """
    logs_dir = get_app_data_dir() / LOG_DIR_NAME
    logs_dir.mkdir(parents=True, exist_ok=True)
    return logs_dir / LOG_FILE_NAME


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure application-wide rotating file logging.

    Safe to call multiple times; avoids attaching duplicate handlers.

    Args:
        level: Logging threshold level (defaults to ``logging.INFO``).

    Returns:
        Configured root logger for the ``quick_move`` namespace.
    """
    logger = logging.getLogger("quick_move")
    logger.setLevel(level)

    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    try:
        log_path = get_log_file_path()
        file_handler = RotatingFileHandler(
            filename=str(log_path),
            maxBytes=MAX_LOG_BYTES,
            backupCount=BACKUP_COUNT,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        stream_handler = logging.StreamHandler()
        stream_handler.setLevel(level)
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

    logger.propagate = False
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the ``quick_move`` namespace.

    Args:
        name: Module or component identifier.

    Returns:
        Child ``logging.Logger`` instance.
    """
    return logging.getLogger(f"quick_move.{name}")

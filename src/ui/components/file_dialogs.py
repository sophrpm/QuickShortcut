"""Centered native Windows 11 File Explorer dialogs showing both folders and all files."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QWidget

from src.ui.components.native_file_dialog import (
    center_native_win32_dialog,
    pick_directory_native_win11,
)
from src.utils.logger import get_logger

logger = get_logger("ui.components.file_dialogs")


def _resolve_start_dir(initial_dir: str | Path) -> str:
    raw = str(initial_dir).strip()
    if raw:
        candidate = Path(raw)
        try:
            if candidate.is_dir():
                return str(candidate)
            if candidate.parent.is_dir():
                return str(candidate.parent)
        except OSError:
            pass
    return str(Path.home())


def _owner_hwnd_for(parent: QWidget | None) -> int:
    if parent is None:
        return 0
    try:
        top = parent.window()
        if top is not None and top.isVisible():
            return int(top.winId())
    except (AttributeError, RuntimeError, ValueError):
        pass
    return 0


def pick_directory_dialog(
    parent: QWidget | None,
    title: str,
    initial_dir: str | Path = "",
    *,
    palette: dict[str, str] | None = None,
    is_dark: bool | None = None,
    topmost: bool = False,
) -> str | None:
    """Open the native Windows 11 File Explorer dialog (showing all files + folders), centered."""
    del palette, is_dark
    start_dir = _resolve_start_dir(initial_dir)

    if os.name == "nt":
        try:
            return pick_directory_native_win11(
                owner_hwnd=_owner_hwnd_for(parent),
                title=title,
                initial_dir=start_dir,
                topmost=topmost,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Native Windows 11 folder dialog failed, falling back to Qt: %s", exc)

    with center_native_win32_dialog(topmost=topmost, owner_hwnd=_owner_hwnd_for(parent)):
        selected = QFileDialog.getExistingDirectory(parent, title, start_dir)
    return str(Path(selected)) if selected else None


def pick_open_file_dialog(
    parent: QWidget | None,
    title: str,
    initial_dir: str | Path = "",
    name_filter: str = "Todos los archivos (*.*)",
    *,
    palette: dict[str, str] | None = None,
    is_dark: bool | None = None,
) -> str | None:
    """Open the native Windows 11 Open File dialog centered on the active monitor."""
    del palette, is_dark
    start_dir = _resolve_start_dir(initial_dir)
    with center_native_win32_dialog(topmost=parent is None, owner_hwnd=_owner_hwnd_for(parent)):
        selected, _ = QFileDialog.getOpenFileName(parent, title, start_dir, name_filter)
    return str(Path(selected)) if selected else None


def pick_save_file_dialog(
    parent: QWidget | None,
    title: str,
    initial_path: str | Path = "",
    name_filter: str = "Todos los archivos (*.*)",
    *,
    palette: dict[str, str] | None = None,
    is_dark: bool | None = None,
) -> str | None:
    """Open the native Windows 11 Save File dialog centered on the active monitor."""
    del palette, is_dark
    raw = str(initial_path).strip()
    start_target = raw if raw else str(Path.home())
    with center_native_win32_dialog(topmost=parent is None, owner_hwnd=_owner_hwnd_for(parent)):
        selected, _ = QFileDialog.getSaveFileName(parent, title, start_target, name_filter)
    return str(Path(selected)) if selected else None


__all__ = [
    "pick_directory_dialog",
    "pick_open_file_dialog",
    "pick_save_file_dialog",
]

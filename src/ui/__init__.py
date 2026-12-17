"""Tkinter GUI and Windows System Tray user interface components."""

from __future__ import annotations

import sys
from pathlib import Path


def resolve_asset_path(relative_path: str) -> Path:
    """Resolve an asset file path for both source execution and PyInstaller builds.

    Args:
        relative_path: Path relative to the project root (e.g., ``"assets/icon.ico"``).

    Returns:
        Resolved ``Path`` to the asset.
    """
    bundle_base = getattr(sys, "_MEIPASS", None)
    if bundle_base:
        return Path(bundle_base) / relative_path
    return Path(__file__).resolve().parents[2] / relative_path

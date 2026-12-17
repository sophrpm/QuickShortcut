"""Backward-compatible facade aliasing ``src.shared.win32_explorer.bridge``."""

from __future__ import annotations

import sys

from src.shared.win32_explorer import bridge as _bridge

sys.modules[__name__] = _bridge

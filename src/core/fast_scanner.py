"""Backward-compatible facade aliasing ``src.shared.io_engine.fast_scanner``."""

from __future__ import annotations

import sys

from src.shared.io_engine import fast_scanner as _fast_scanner

sys.modules[__name__] = _fast_scanner

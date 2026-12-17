"""Shared lightweight result contracts across feature services."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class SystemActionResult:
    """Structured outcome of executing a program or Windows system command."""

    success: bool
    title: str
    message: str

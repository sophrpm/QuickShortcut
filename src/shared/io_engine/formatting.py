"""Human-readable byte/speed/duration formatting and Windows long-path helpers."""

from __future__ import annotations

import os


def to_long_path(path_str: str) -> str:
    """Apply the Win32 extended-length prefix when needed to bypass MAX_PATH (260)."""
    if os.name != "nt" or path_str.startswith("\\\\?\\"):
        return path_str
    if len(path_str) >= 240:
        if path_str.startswith("\\\\"):
            return "\\\\?\\UNC\\" + path_str[2:]
        return "\\\\?\\" + path_str
    return path_str


def to_win32_extended_path(path_str: str) -> str:
    """Always apply ``\\\\?\\`` to absolute Windows paths to skip Win32 normalization overhead."""
    if os.name != "nt" or not path_str or path_str.startswith("\\\\?\\"):
        return path_str
    abs_path = os.path.abspath(path_str)
    if abs_path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + abs_path[2:]
    return "\\\\?\\" + abs_path


def format_bytes(num_bytes: int | float) -> str:
    """Format a byte count into a clean human-readable string."""
    size = float(max(num_bytes, 0))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{size:.1f} TB"


def format_speed(bytes_per_sec: float) -> str:
    """Format transfer throughput into a clean string (e.g., ``342.8 MB/s``)."""
    return f"{format_bytes(max(bytes_per_sec, 0.0))}/s"


def format_duration(seconds: float | None) -> str:
    """Format seconds into a human-readable Spanish duration string."""
    if seconds is None or seconds < 0:
        return "Calculando..."
    secs = int(round(seconds))
    if secs < 60:
        return f"{secs} s"
    minutes, rem_s = divmod(secs, 60)
    if minutes < 60:
        return f"{minutes} min {rem_s:02d} s"
    hours, rem_m = divmod(minutes, 60)
    return f"{hours} h {rem_m:02d} min"

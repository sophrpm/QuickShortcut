"""FreeFileSync-compatible filter syntax, precompiled matcher, and time-shift parsing."""

from __future__ import annotations

import fnmatch
from typing import Any, Sequence


def parse_time_shifts(raw: str) -> list[float]:
    """Parse FreeFileSync-style time shift string (e.g. ``'1, 2, 4:30'``) into seconds."""
    shifts: list[float] = []
    for token in raw.replace(";", ",").split(","):
        cleaned = token.strip()
        if not cleaned:
            continue
        try:
            if ":" in cleaned:
                h_str, m_str = cleaned.split(":", 1)
                secs = abs(int(h_str)) * 3600.0 + abs(int(m_str)) * 60.0
            else:
                secs = abs(float(cleaned)) * 3600.0
            if secs > 0:
                shifts.append(secs)
        except ValueError:
            continue
    return shifts


def split_patterns(raw: str) -> list[str]:
    cleaned = raw.replace("|", "\n").replace(";", "\n").replace(",", "\n")
    return [tok.strip() for tok in cleaned.splitlines() if tok.strip()]


def optional_nonneg_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        num = int(val)
        return num if num >= 0 else None
    except (ValueError, TypeError):
        return None


def matches_ffs_pattern(rel_norm_low: str, name_low: str, is_dir: bool, pat: str) -> bool:
    """Match a single FreeFileSync-compatible filter phrase."""
    p = pat.replace("\\", "/").strip().lower()
    if not p:
        return False

    files_only = p.endswith(":")
    if files_only:
        if is_dir:
            return False
        p = p[:-1]

    dirs_only = p.endswith("/")
    if dirs_only:
        p = p.rstrip("/")

    rooted = p.startswith("/")
    if rooted:
        p = p.lstrip("/")

    if not p or p == "*":
        return (not dirs_only) or is_dir or ("/" in rel_norm_low)

    if dirs_only:
        if rooted:
            if is_dir and fnmatch.fnmatch(rel_norm_low, p):
                return True
            if "/" in rel_norm_low:
                prefix = rel_norm_low.split("/", 1)[0]
                if fnmatch.fnmatch(prefix, p) or fnmatch.fnmatch(rel_norm_low, p + "/*"):
                    return True
            return False
        parts = rel_norm_low.split("/")
        dir_parts = parts if is_dir else parts[:-1]
        return any(fnmatch.fnmatch(seg, p) for seg in dir_parts) or fnmatch.fnmatch(
            rel_norm_low, p + "/*"
        )

    if rooted or "/" in p:
        return fnmatch.fnmatch(rel_norm_low, p)

    if fnmatch.fnmatch(name_low, p):
        return True
    if not files_only:
        parts = rel_norm_low.split("/")
        return any(fnmatch.fnmatch(part, p) for part in parts)
    return False


class CompiledPatternSet:
    """Pre-compiled FreeFileSync filter matcher for O(1) hot-path checks on 100k+ files."""

    __slots__ = ("match_all", "exact_exts", "exact_names", "complex_pats")

    def __init__(self, patterns: Sequence[str]) -> None:
        self.match_all = False
        exts: set[str] = set()
        names: set[str] = set()
        complex_list: list[str] = []

        for raw in patterns:
            p = raw.replace("\\", "/").strip().lower()
            if not p:
                continue
            if p == "*":
                self.match_all = True
                continue
            if (
                p.startswith("*.")
                and len(p) > 2
                and not any(ch in p[2:] for ch in ("*", "?", "/", ":", "["))
            ):
                exts.add(p[1:])
                continue
            if not any(ch in p for ch in ("*", "?", "/", ":", "[")):
                names.add(p)
                continue
            complex_list.append(p)

        self.exact_exts = frozenset(exts)
        self.exact_names = frozenset(names)
        self.complex_pats = tuple(complex_list)

    def matches(self, rel_norm_low: str, name_low: str, ext_low: str, is_dir: bool) -> bool:
        if self.match_all:
            return True
        if name_low in self.exact_names:
            return True
        if not is_dir and ext_low and ext_low in self.exact_exts:
            return True
        for pat in self.complex_pats:
            if matches_ffs_pattern(rel_norm_low, name_low, is_dir, pat):
                return True
        return False

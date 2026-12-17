"""Persistent Two-Way synchronization state database for deletion & conflict tracking."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from src.utils.logger import get_app_data_dir, get_logger

logger = get_logger("features.syncer.state_db")
SYNC_DB_DIR_NAME = "syncer_db"


class SyncStateDatabase:
    """Persistent per-pair last-sync state database for Two-Way deletion & conflict tracking."""

    def __init__(self, left_root: str, right_root: str, db_dir: Path | None = None) -> None:
        self._dir = db_dir or (get_app_data_dir() / SYNC_DB_DIR_NAME)
        pair_key = (
            f"{os.path.normcase(os.path.normpath(left_root))}||"
            f"{os.path.normcase(os.path.normpath(right_root))}"
        )
        digest = hashlib.sha1(pair_key.encode("utf-8")).hexdigest()[:20]
        self._path = self._dir / f"pair_{digest}.json"

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> dict[str, tuple[bool, int, float]]:
        if not self._path.exists():
            return {}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        entries = raw.get("entries") if isinstance(raw, dict) else None
        if not isinstance(entries, dict):
            return {}
        out: dict[str, tuple[bool, int, float]] = {}
        for k, v in entries.items():
            if isinstance(v, list) and len(v) == 3:
                try:
                    out[str(k)] = (bool(v[0]), int(v[1]), float(v[2]))
                except (ValueError, TypeError):
                    continue
        return out

    def save(self, entries: dict[str, tuple[bool, int, float]]) -> None:
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "updated_at": time.time(),
                "entries": {k: [v[0], v[1], v[2]] for k, v in entries.items()},
            }
            tmp = self._path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError as exc:
            logger.warning("Could not persist SyncStateDatabase at %s: %s", self._path, exc)

"""Atomic JSON persistence for user-saved Syncer profiles."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Sequence

from src.features.syncer.models import SyncProfile
from src.utils.logger import get_app_data_dir

SYNC_PROFILES_FILE = "syncer_profiles.json"


class SyncProfileStorage:
    """JSON persistence for user-saved Syncer profiles (empty by default)."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or (get_app_data_dir() / SYNC_PROFILES_FILE)

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> list[SyncProfile]:
        if not self._path.exists():
            return []
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(raw, list):
            return []
        profiles: list[SyncProfile] = []
        for item in raw:
            if isinstance(item, dict):
                try:
                    profiles.append(SyncProfile.from_dict(item))
                except ValueError:
                    continue
        return profiles

    def save(self, profiles: Sequence[SyncProfile]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = [p.to_dict() for p in profiles]
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._path)

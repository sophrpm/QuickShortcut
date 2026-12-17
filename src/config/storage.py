"""Atomic JSON persistence for shortcut configurations and app settings."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from src.config.models import AppSettings, Shortcut
from src.utils.logger import get_app_data_dir, get_logger

CONFIG_FILE_NAME = "shortcuts_config.json"
CONFIG_SCHEMA_VERSION = 2

logger = get_logger("config.storage")


@dataclass(slots=True)
class LoadResult:
    """Outcome of loading shortcuts and settings from disk.

    Attributes:
        shortcuts: Successfully loaded shortcuts.
        settings: Persisted user preferences (defaults if absent).
        recovered_from_corruption: True if a corrupt file was backed up and reset.
        backup_path: Path to the ``.bak`` file if recovery occurred.
    """

    shortcuts: list[Shortcut] = field(default_factory=list)
    settings: AppSettings = field(default_factory=AppSettings)
    recovered_from_corruption: bool = False
    backup_path: Path | None = None


class ShortcutStorage:
    """Manages atomic reading and writing of ``shortcuts_config.json``."""

    def __init__(self, config_path: Path | None = None) -> None:
        """Initialize the storage manager.

        Args:
            config_path: Optional override path for the JSON configuration file.
                Defaults to ``%APPDATA%\\QuickShortcuts\\shortcuts_config.json``.
        """
        self._config_path = config_path or (get_app_data_dir() / CONFIG_FILE_NAME)

    @property
    def config_path(self) -> Path:
        """Return the active configuration file path."""
        return self._config_path

    def load_with_status(self) -> LoadResult:
        """Load shortcuts and settings from disk, recovering from corrupt JSON.

        If the file does not exist, a clean default configuration file is created.
        If the file is unreadable or structurally invalid, a ``.bak`` backup is
        created and a fresh empty configuration is written.

        Returns:
            ``LoadResult`` containing loaded shortcuts, settings, and recovery metadata.
        """
        self._config_path.parent.mkdir(parents=True, exist_ok=True)

        if not self._config_path.exists():
            logger.info("Configuration file not found; creating default at %s", self._config_path)
            default_settings = AppSettings()
            self.save([], default_settings)
            return LoadResult(shortcuts=[], settings=default_settings)

        try:
            raw_text = self._config_path.read_text(encoding="utf-8")
            payload = json.loads(raw_text)
            shortcuts, settings = self._parse_payload(payload)
            logger.info("Loaded %d shortcuts from %s", len(shortcuts), self._config_path)
            return LoadResult(shortcuts=shortcuts, settings=settings)
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError, TypeError) as exc:
            logger.error(
                "Corrupt configuration detected at %s: %s. Backing up and resetting.",
                self._config_path,
                exc,
            )
            backup_path = self._backup_corrupt_file()
            default_settings = AppSettings()
            self.save([], default_settings)
            return LoadResult(
                shortcuts=[],
                settings=default_settings,
                recovered_from_corruption=True,
                backup_path=backup_path,
            )
        except OSError as exc:
            logger.error("Failed to read configuration file %s: %s", self._config_path, exc)
            return LoadResult(shortcuts=[], settings=AppSettings())

    def load(self) -> list[Shortcut]:
        """Load and return the list of configured shortcuts.

        Returns:
            List of ``Shortcut`` instances.
        """
        return self.load_with_status().shortcuts

    def save(
        self,
        shortcuts: Sequence[Shortcut],
        settings: AppSettings | None = None,
    ) -> None:
        """Atomically write shortcuts and settings to ``shortcuts_config.json``.

        Writes to a temporary file in the same directory, flushes to disk with
        ``os.fsync``, and replaces the target file via ``os.replace``.

        Args:
            shortcuts: Sequence of ``Shortcut`` objects to persist.
            settings: Optional ``AppSettings`` to persist; defaults to ``AppSettings()``.

        Raises:
            OSError: If the configuration directory or file cannot be written.
        """
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        active_settings = settings if settings is not None else AppSettings()
        payload = {
            "version": CONFIG_SCHEMA_VERSION,
            "settings": active_settings.to_dict(),
            "shortcuts": [shortcut.to_dict() for shortcut in shortcuts],
        }
        serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"

        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(self._config_path.parent),
                prefix=".shortcuts_config_",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                temp_path = Path(tmp_file.name)
                tmp_file.write(serialized)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())

            os.replace(temp_path, self._config_path)
            logger.debug("Saved %d shortcuts atomically to %s", len(shortcuts), self._config_path)
        except OSError:
            if temp_path is not None and temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass
            raise

    def export_to(
        self,
        export_path: Path,
        shortcuts: Sequence[Shortcut],
        settings: AppSettings,
    ) -> None:
        """Export shortcuts and settings to an external JSON profile file.

        Args:
            export_path: Destination JSON file path chosen by the user.
            shortcuts: Shortcuts to include in the export.
            settings: Settings to include in the export.
        """
        exporter = ShortcutStorage(config_path=export_path)
        exporter.save(shortcuts, settings)
        logger.info("Exported %d shortcuts to %s", len(shortcuts), export_path)

    def import_from(self, import_path: Path) -> tuple[list[Shortcut], AppSettings]:
        """Load and validate shortcuts and settings from an external JSON profile.

        Args:
            import_path: Source JSON file path chosen by the user.

        Returns:
            Tuple ``(shortcuts, settings)``.

        Raises:
            OSError: If the file cannot be read.
            ValueError: If the file is not valid QuickMove Shortcuts JSON.
        """
        raw_text = import_path.read_text(encoding="utf-8")
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"El archivo JSON no es válido: {exc}") from exc
        return self._parse_payload(payload)

    def _parse_payload(self, payload: object) -> tuple[list[Shortcut], AppSettings]:
        """Validate the top-level JSON schema and deserialize shortcuts and settings."""
        if not isinstance(payload, dict):
            raise ValueError("Configuration root must be a JSON object.")

        raw_shortcuts = payload.get("shortcuts")
        if not isinstance(raw_shortcuts, list):
            raise ValueError("Configuration field 'shortcuts' must be a list.")

        shortcuts: list[Shortcut] = []
        seen_ids: set[str] = set()
        for entry in raw_shortcuts:
            shortcut = Shortcut.from_dict(entry)
            if shortcut.id in seen_ids:
                raise ValueError(f"Duplicate shortcut ID in configuration: {shortcut.id}")
            seen_ids.add(shortcut.id)
            shortcuts.append(shortcut)

        settings = AppSettings.from_dict(payload.get("settings"))
        return shortcuts, settings

    def _backup_corrupt_file(self) -> Path | None:
        """Copy a corrupted configuration file to ``shortcuts_config.json.bak``."""
        backup_path = self._config_path.with_name(f"{self._config_path.name}.bak")
        try:
            shutil.copy2(self._config_path, backup_path)
            logger.warning("Corrupt configuration backed up to %s", backup_path)
            return backup_path
        except OSError as exc:
            logger.error("Failed to create backup %s: %s", backup_path, exc)
            return None

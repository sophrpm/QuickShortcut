"""Carpetas feature service: create single or nested directories safely."""

from __future__ import annotations

from pathlib import Path

from src.features.carpetas.validator import validate_folder_name
from src.features.copiar.models import DestinationUnavailableError
from src.features.copiar.planner import resolve_collision
from src.utils.logger import get_logger

logger = get_logger("features.carpetas.service")


def create_directory(
    parent_dir: str | Path,
    folder_name: str,
    *,
    auto_rename: bool = False,
) -> Path:
    """Create a new directory (or nested relative subdirectories) inside ``parent_dir``."""
    base = Path(str(parent_dir).strip())
    if not str(parent_dir).strip():
        raise DestinationUnavailableError(
            base,
            "No se especificó ninguna carpeta base donde crear el directorio.",
        )
    try:
        exists_dir = base.exists() and base.is_dir()
    except OSError as exc:
        raise DestinationUnavailableError(
            base,
            f"La ruta base no está disponible ({exc.strerror or exc}): {base}",
        ) from exc
    if not exists_dir:
        raise DestinationUnavailableError(
            base,
            f"La ruta base no existe o no es una carpeta válida: {base}",
        )

    segments = validate_folder_name(folder_name)
    target = base.joinpath(*segments)

    if target.exists():
        if auto_rename:
            target = resolve_collision(target.parent, target.name, is_dir=True)
        else:
            raise FileExistsError(f"La carpeta '{target.name}' ya existe en '{target.parent}'.")

    target.mkdir(parents=True, exist_ok=False)
    logger.info("CREATE_FOLDER '%s'", target)
    return target


class CreateFolderService:
    """Service class encapsulating safe directory creation."""

    def create(self, parent_dir: str | Path, folder_name: str, *, auto_rename: bool = False) -> Path:
        return create_directory(parent_dir, folder_name, auto_rename=auto_rename)

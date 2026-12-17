"""Windows directory name validation for the Carpetas feature."""

from __future__ import annotations

_INVALID_WINDOWS_NAME_CHARS = frozenset('<>:"|?*')
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def validate_folder_name(raw_name: str) -> list[str]:
    """Validate a new folder name (or nested relative subpath) for Windows."""
    cleaned = raw_name.strip()
    if not cleaned:
        raise ValueError("El nombre de la carpeta no puede estar vacío.")

    if cleaned.startswith(("\\", "/")) or (len(cleaned) >= 2 and cleaned[1] == ":"):
        raise ValueError(
            "Escribe solo el nombre de la carpeta o una subruta relativa (sin unidad ni raíz)."
        )

    normalized = cleaned.replace("\\", "/")
    raw_segments = [seg for seg in normalized.split("/") if seg != ""]
    if not raw_segments:
        raise ValueError("El nombre de la carpeta no puede estar vacío.")

    segments: list[str] = []
    for raw_seg in raw_segments:
        seg = raw_seg.strip()
        if not seg or seg in (".", ".."):
            raise ValueError(f"Nombre de carpeta no válido: '{raw_seg}'.")
        if raw_seg.endswith((".", " ")):
            raise ValueError(
                f"El nombre '{raw_seg}' no puede terminar en punto o espacio en Windows."
            )
        if any(ch in _INVALID_WINDOWS_NAME_CHARS or ord(ch) < 32 for ch in seg):
            raise ValueError(
                f"El nombre '{seg}' contiene caracteres no permitidos en Windows (< > : \" | ? *)."
            )
        base_upper = seg.split(".", 1)[0].upper()
        if base_upper in _WINDOWS_RESERVED_NAMES:
            raise ValueError(f"'{seg}' es un nombre reservado por Windows y no puede usarse.")
        segments.append(seg)

    return segments

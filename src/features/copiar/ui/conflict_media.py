"""Spanish date/size formatters, native thumbnails, and HiDPI tile icons for FileConflictDialog."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QFileInfo, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImageReader, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFileIconProvider

from src.shared.io_engine import format_bytes
from src.ui.theme import create_vector_icon

_SPANISH_MONTHS = (
    "ene",
    "feb",
    "mar",
    "abr",
    "may",
    "jun",
    "jul",
    "ago",
    "sep",
    "oct",
    "nov",
    "dic",
)
_THUMBNAIL_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".ico"})


def format_spanish_date(ts: float) -> str:
    """Format timestamp as compact Spanish date/time (e.g. '25 jun 2017 · 14:23')."""
    if ts <= 0.0:
        return "Fecha desconocida"
    try:
        dt = datetime.fromtimestamp(ts)
        month = _SPANISH_MONTHS[dt.month - 1]
        return f"{dt.day} {month} {dt.year} · {dt.hour:02d}:{dt.minute:02d}"
    except (OSError, OverflowError, ValueError):
        return "Fecha desconocida"


def format_size_kb(size_bytes: int) -> str:
    """Format byte count clearly in Spanish with KB spacing (e.g. '411.7 MB (421 604 KB)')."""
    if size_bytes >= 1024:
        kb = max(1, (size_bytes + 512) // 1024)
        kb_spaced = f"{kb:,}".replace(",", " ")
        if size_bytes >= 1024 * 1024:
            return f"{format_bytes(size_bytes)} ({kb_spaced} KB)"
        return f"{kb_spaced} KB"
    return format_bytes(size_bytes)


def create_conflict_tile_icon(kind: str, color_hex: str, size: int = 30) -> QIcon:
    """Render crisp HiDPI vector icons for the 5 primary conflict action tiles."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    pen = QPen(
        QColor(color_hex),
        max(2.2, size / 11.5),
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
    )
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    s = float(size)
    cx, cy = s * 0.5, s * 0.5

    if kind in {"overwrite", "overwrite_all"}:
        top_y = s * 0.16 if kind == "overwrite" else s * 0.12
        tip_y = s * 0.80 if kind == "overwrite" else s * 0.84
        painter.drawLine(QPointF(cx, top_y), QPointF(cx, tip_y))
        painter.drawLine(QPointF(cx - s * 0.24, tip_y - s * 0.24), QPointF(cx, tip_y))
        painter.drawLine(QPointF(cx + s * 0.24, tip_y - s * 0.24), QPointF(cx, tip_y))
        if kind == "overwrite_all":
            mid_y = s * 0.44
            painter.drawLine(QPointF(cx - s * 0.19, mid_y - s * 0.17), QPointF(cx, mid_y))
            painter.drawLine(QPointF(cx + s * 0.19, mid_y - s * 0.17), QPointF(cx, mid_y))
    elif kind in {"skip", "skip_all"}:
        left_x = s * 0.18 if kind == "skip" else s * 0.12
        tip_x = s * 0.82 if kind == "skip" else s * 0.86
        painter.drawLine(QPointF(left_x, cy), QPointF(tip_x, cy))
        painter.drawLine(QPointF(tip_x - s * 0.24, cy - s * 0.24), QPointF(tip_x, cy))
        painter.drawLine(QPointF(tip_x - s * 0.24, cy + s * 0.24), QPointF(tip_x, cy))
        if kind == "skip_all":
            mid_x = s * 0.46
            painter.drawLine(QPointF(mid_x - s * 0.17, cy - s * 0.19), QPointF(mid_x, cy))
            painter.drawLine(QPointF(mid_x - s * 0.17, cy + s * 0.19), QPointF(mid_x, cy))
    elif kind == "keep_both":
        r = s * 0.09
        painter.drawRoundedRect(QRectF(s * 0.18, s * 0.18, s * 0.42, s * 0.42), r, r)
        painter.drawRoundedRect(QRectF(s * 0.40, s * 0.40, s * 0.42, s * 0.42), r, r)

    painter.end()
    return QIcon(pm)


def load_item_preview_pixmap(
    path: Path,
    is_dir: bool,
    palette: dict[str, str],
    box_size: int = 44,
) -> QPixmap:
    """Load an image thumbnail or native Windows shell icon for a file/folder."""
    if not is_dir and path.suffix.lower() in _THUMBNAIL_EXTENSIONS and path.exists():
        try:
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            img = reader.read()
            if not img.isNull():
                pm = QPixmap.fromImage(img)
                return pm.scaled(
                    box_size,
                    box_size,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
        except Exception:  # noqa: BLE001
            pass

    if path.exists():
        try:
            provider = QFileIconProvider()
            icon = provider.icon(QFileInfo(str(path)))
            if not icon.isNull():
                return icon.pixmap(QSize(34, 34))
        except Exception:  # noqa: BLE001
            pass

    return create_vector_icon(
        "folder" if is_dir else "files",
        palette["accent"],
        24,
    ).pixmap(24, 24)


__all__ = [
    "create_conflict_tile_icon",
    "format_size_kb",
    "format_spanish_date",
    "load_item_preview_pixmap",
]

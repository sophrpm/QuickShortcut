"""Virtualized QAbstractTableModel and lazy LRU icon cache for 100k+ Syncer rows."""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime
from typing import Any, Callable

from PySide6.QtCore import QAbstractTableModel, QFileInfo, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import QFileIconProvider

from src.features.syncer.models import SyncAction, SyncItem
from src.shared.io_engine import format_bytes

def _format_short_mtime(ts: float) -> str:
    if ts <= 0.0:
        return ""
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return ""



class _LruIconCache:
    """Lazy LRU cache mapping file extensions / folders to Qt system icons."""

    def __init__(self, maxsize: int = 256) -> None:
        self._maxsize = maxsize
        self._cache: OrderedDict[str, QIcon] = OrderedDict()
        self._provider = QFileIconProvider()

    def get_icon(self, ext_lower: str, is_dir: bool) -> QIcon:
        key = "__dir__" if is_dir else (ext_lower or "__file__")
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached

        if is_dir:
            icon = self._provider.icon(QFileIconProvider.IconType.Folder)
        else:
            dummy = f"item{ext_lower}" if ext_lower.startswith(".") else "item"
            icon = self._provider.icon(QFileInfo(dummy))
            if icon.isNull():
                icon = self._provider.icon(QFileIconProvider.IconType.File)

        self._cache[key] = icon
        if len(self._cache) > self._maxsize:
            self._cache.popitem(last=False)
        return icon


class SyncTableModel(QAbstractTableModel):
    """Virtualized ``QAbstractTableModel`` displaying only visible viewport rows."""

    selection_changed = Signal()

    COL_CHECK = 0
    COL_LEFT_PATH = 1
    COL_LEFT_SIZE = 2
    COL_LEFT_DATE = 3
    COL_ACTION = 4
    COL_RIGHT_PATH = 5
    COL_RIGHT_SIZE = 6
    COL_RIGHT_DATE = 7

    _HEADERS = (
        "✓",
        "Ruta A (relativa)",
        "Tamaño",
        "Modificado",
        "Acción",
        "Ruta B (relativa)",
        "Tamaño",
        "Modificado",
    )

    def __init__(self, palette: dict[str, str], is_dark: bool, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._is_dark = is_dark
        self._all_items: list[SyncItem] = []
        self._visible_indices: list[int] = []
        self._icon_cache = _LruIconCache(maxsize=256)

    def set_theme(self, palette: dict[str, str], is_dark: bool) -> None:
        self._palette = palette
        self._is_dark = is_dark
        if self._visible_indices:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._visible_indices) - 1, len(self._HEADERS) - 1),
            )

    @property
    def all_items(self) -> list[SyncItem]:
        return self._all_items

    @property
    def visible_indices(self) -> list[int]:
        return self._visible_indices

    def clear(self) -> None:
        self.beginResetModel()
        self._all_items = []
        self._visible_indices = []
        self.endResetModel()

    def set_all_items(
        self,
        items: list[SyncItem],
        predicate: Callable[[SyncItem], bool],
    ) -> None:
        self.beginResetModel()
        self._all_items = items
        self._visible_indices = [i for i, it in enumerate(items) if predicate(it)]
        self.endResetModel()

    def append_batch(
        self,
        batch: list[SyncItem],
        predicate: Callable[[SyncItem], bool],
    ) -> None:
        """Incrementally append a scanned batch without resetting the whole table."""
        if not batch:
            return
        start_all = len(self._all_items)
        self._all_items.extend(batch)
        new_vis = [start_all + offset for offset, it in enumerate(batch) if predicate(it)]
        if not new_vis:
            return
        first_row = len(self._visible_indices)
        last_row = first_row + len(new_vis) - 1
        self.beginInsertRows(QModelIndex(), first_row, last_row)
        self._visible_indices.extend(new_vis)
        self.endInsertRows()

    def apply_filter(self, predicate: Callable[[SyncItem], bool]) -> None:
        """Fast index-only re-filtering over raw in-memory ``SyncItem`` list."""
        self.beginResetModel()
        self._visible_indices = [i for i, it in enumerate(self._all_items) if predicate(it)]
        self.endResetModel()

    def item_at_row(self, row: int) -> SyncItem | None:
        if 0 <= row < len(self._visible_indices):
            return self._all_items[self._visible_indices[row]]
        return None

    def set_all_visible_checked(self, checked: bool) -> None:
        if not self._visible_indices:
            return
        for idx in self._visible_indices:
            it = self._all_items[idx]
            if it.action.is_actionable or not checked:
                it.included = checked
        self.dataChanged.emit(
            self.index(0, 0),
            self.index(len(self._visible_indices) - 1, 0),
            [Qt.ItemDataRole.CheckStateRole],
        )
        self.selection_changed.emit()

    def set_rows_checked(self, rows: list[int], checked: bool) -> None:
        """Mark or unmark a specific list of visible row indices (used by drag-selection)."""
        changed: list[int] = []
        for r in rows:
            it = self.item_at_row(r)
            if it is not None and it.included != checked:
                it.included = checked
                changed.append(r)
        if changed:
            lo, hi = min(changed), max(changed)
            self.dataChanged.emit(
                self.index(lo, self.COL_CHECK),
                self.index(hi, self.COL_CHECK),
                [Qt.ItemDataRole.CheckStateRole],
            )
            self.selection_changed.emit()

    def notify_rows_changed(self, rows: list[int]) -> None:
        if not rows:
            return
        lo = max(0, min(rows))
        hi = min(len(self._visible_indices) - 1, max(rows))
        if lo <= hi:
            self.dataChanged.emit(self.index(lo, 0), self.index(hi, len(self._HEADERS) - 1))
            self.selection_changed.emit()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._visible_indices)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._HEADERS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self._HEADERS):
                return self._HEADERS[section]
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == self.COL_CHECK:
            return base | Qt.ItemFlag.ItemIsUserCheckable
        return base

    def setData(
        self,
        index: QModelIndex,
        value: Any,
        role: int = Qt.ItemDataRole.EditRole,
    ) -> bool:
        if (
            not index.isValid()
            or index.column() != self.COL_CHECK
            or role != Qt.ItemDataRole.CheckStateRole
        ):
            return False
        item = self.item_at_row(index.row())
        if item is None:
            return False
        checked = value == Qt.CheckState.Checked or value == Qt.CheckState.Checked.value
        item.included = bool(checked)
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
        self.selection_changed.emit()
        return True

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        item = self.item_at_row(index.row())
        if item is None:
            return None
        col = index.column()

        if role == Qt.ItemDataRole.CheckStateRole and col == self.COL_CHECK:
            return Qt.CheckState.Checked if item.included else Qt.CheckState.Unchecked

        if role == Qt.ItemDataRole.DecorationRole:
            if col == self.COL_LEFT_PATH and item.left_exists:
                return self._icon_cache.get_icon(item.ext_lower, item.is_dir)
            if col == self.COL_RIGHT_PATH and item.right_exists:
                return self._icon_cache.get_icon(item.ext_lower, item.is_dir)
            return None

        if role == Qt.ItemDataRole.DisplayRole:
            if col == self.COL_LEFT_PATH:
                return item.rel_path if item.left_exists else ""
            if col == self.COL_LEFT_SIZE:
                if not item.left_exists:
                    return ""
                return "<Carpeta>" if item.is_dir else format_bytes(item.left_size)
            if col == self.COL_LEFT_DATE:
                if not item.left_exists or item.is_dir:
                    return ""
                return _format_short_mtime(item.left_mtime)
            if col == self.COL_ACTION:
                return item.action.symbol
            if col == self.COL_RIGHT_PATH:
                return item.rel_path if item.right_exists else ""
            if col == self.COL_RIGHT_SIZE:
                if not item.right_exists:
                    return ""
                return "<Carpeta>" if item.is_dir else format_bytes(item.right_size)
            if col == self.COL_RIGHT_DATE:
                if not item.right_exists or item.is_dir:
                    return ""
                return _format_short_mtime(item.right_mtime)
            return ""

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (
                self.COL_LEFT_SIZE,
                self.COL_LEFT_DATE,
                self.COL_RIGHT_SIZE,
                self.COL_RIGHT_DATE,
            ):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if col == self.COL_ACTION:
                return int(Qt.AlignmentFlag.AlignCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        if role == Qt.ItemDataRole.ForegroundRole:
            p = self._palette
            if col == self.COL_ACTION:
                if item.action in (
                    SyncAction.COPY_RIGHT,
                    SyncAction.UPDATE_RIGHT,
                    SyncAction.MOVE_RIGHT,
                ):
                    return QColor(p["accent"])
                if item.action in (SyncAction.COPY_LEFT, SyncAction.UPDATE_LEFT):
                    return QColor(p["status_active"])
                if item.action in (
                    SyncAction.DELETE_RIGHT,
                    SyncAction.DELETE_LEFT,
                    SyncAction.CONFLICT,
                ):
                    return QColor("#EF4444" if self._is_dark else "#DC2626")
                return QColor(p["muted"])
            if col in (self.COL_LEFT_DATE, self.COL_RIGHT_DATE):
                if (
                    item.left_exists
                    and item.right_exists
                    and not item.is_dir
                    and item.action is not SyncAction.EQUAL
                ):
                    if col == self.COL_LEFT_DATE and item.left_mtime > item.right_mtime:
                        return QColor(p["accent"])
                    if col == self.COL_RIGHT_DATE and item.right_mtime > item.left_mtime:
                        return QColor(p["status_active"])
                return QColor(p["muted"])

        if role == Qt.ItemDataRole.ToolTipRole:
            reason_line = f"\nMotivo: {item.diff_reason}" if item.diff_reason else ""
            if col in (self.COL_LEFT_PATH, self.COL_LEFT_SIZE, self.COL_LEFT_DATE) and item.left_exists:
                ts = datetime.fromtimestamp(item.left_mtime).strftime("%Y-%m-%d %H:%M:%S")
                return f"{item.left_path}\nModificado: {ts}\nTamaño: {item.left_size:,} B{reason_line}"
            if col in (self.COL_RIGHT_PATH, self.COL_RIGHT_SIZE, self.COL_RIGHT_DATE) and item.right_exists:
                ts = datetime.fromtimestamp(item.right_mtime).strftime("%Y-%m-%d %H:%M:%S")
                return f"{item.right_path}\nModificado: {ts}\nTamaño: {item.right_size:,} B{reason_line}"
            if col == self.COL_ACTION:
                detail = f"Motivo: {item.diff_reason}\n" if item.diff_reason else ""
                return f"{detail}Clic para alternar dirección u omitir · Clic derecho para eliminar o sincronizar selección"
        return None


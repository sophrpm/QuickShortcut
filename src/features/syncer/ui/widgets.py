"""Custom drag-select table view, drag-and-drop path input, and folder pair row for Syncer."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QTableView,
    QWidget,
)

from src.features.syncer.models import FolderPair
from src.features.syncer.ui.table_model import SyncTableModel
from src.ui.components import pick_directory_dialog

class _DragCheckTableView(QTableView):
    """Virtualized ``QTableView`` where dragging across rows automatically marks selected items."""

    drag_mark_rows = Signal(list, bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._left_pressed = False
        self._press_row = -1
        self._drag_active = False
        self._drag_mark_value = True

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self.indexAt(event.pos())
            self._left_pressed = idx.isValid()
            self._press_row = idx.row() if idx.isValid() else -1
            self._drag_active = False
            self._drag_mark_value = True
            if idx.isValid() and idx.column() == SyncTableModel.COL_CHECK:
                model = self.model()
                if isinstance(model, SyncTableModel):
                    item = model.item_at_row(idx.row())
                    if item is not None:
                        self._drag_mark_value = not item.included
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        if self._left_pressed and (event.buttons() & Qt.MouseButton.LeftButton):
            idx = self.indexAt(event.pos())
            if idx.isValid() and idx.row() != self._press_row:
                self._drag_active = True
            if self._drag_active:
                self._emit_drag_selection()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            if self._drag_active:
                self._emit_drag_selection()
            self._left_pressed = False
            self._press_row = -1
            self._drag_active = False

    def _emit_drag_selection(self) -> None:
        sel = self.selectionModel()
        if sel is None:
            return
        rows = sorted({idx.row() for idx in sel.selectedRows()})
        if rows:
            self.drag_mark_rows.emit(rows, self._drag_mark_value)


class _DropPathEdit(QLineEdit):
    """Path bar accepting drag-and-drop folders (including dropping 2 folders at once!)."""

    two_folders_dropped = Signal(str, str)

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        dirs = [u.toLocalFile() for u in urls if u.isLocalFile() and Path(u.toLocalFile()).is_dir()]
        if len(dirs) >= 2:
            self.two_folders_dropped.emit(str(Path(dirs[0])), str(Path(dirs[1])))
            event.acceptProposedAction()
        elif len(dirs) == 1:
            self.setText(str(Path(dirs[0])))
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class _FolderPairRow(QWidget):
    """Single left <-> right folder pair bar supporting cross-drive paths, macros, and Drag&Drop."""

    remove_requested = Signal(object)

    def __init__(
        self,
        left: str = "",
        right: str = "",
        removable: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        self.left_edit = _DropPathEdit(left)
        self.left_edit.setPlaceholderText(r"Ruta A (ej. C:\Proyectos o [MiDisco]\Datos)")
        self.left_edit.two_folders_dropped.connect(self._apply_two_dropped)
        row.addWidget(self.left_edit, 1)

        left_btn = QPushButton("Examinar")
        left_btn.setObjectName("SecondaryBtn")
        left_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        left_btn.clicked.connect(lambda: self._browse(self.left_edit, "Seleccionar Ruta A"))
        row.addWidget(left_btn)

        swap_btn = QPushButton("⇄")
        swap_btn.setObjectName("IconBtn")
        swap_btn.setFixedSize(34, 34)
        swap_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        swap_btn.setToolTip("Intercambiar Ruta A y Ruta B")
        swap_btn.clicked.connect(self._swap)
        row.addWidget(swap_btn)

        self.right_edit = _DropPathEdit(right)
        self.right_edit.setPlaceholderText(r"Ruta B (ej. D:\Respaldo o [Backup]\%Date%)")
        self.right_edit.two_folders_dropped.connect(self._apply_two_dropped)
        row.addWidget(self.right_edit, 1)

        right_btn = QPushButton("Examinar")
        right_btn.setObjectName("SecondaryBtn")
        right_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        right_btn.clicked.connect(lambda: self._browse(self.right_edit, "Seleccionar Ruta B"))
        row.addWidget(right_btn)

        self._remove_btn = QPushButton("×")
        self._remove_btn.setObjectName("IconBtn")
        self._remove_btn.setFixedSize(32, 32)
        self._remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._remove_btn.setToolTip("Quitar este par de carpetas")
        self._remove_btn.clicked.connect(lambda: self.remove_requested.emit(self))
        self._remove_btn.setVisible(removable)
        row.addWidget(self._remove_btn)

    def _apply_two_dropped(self, first: str, second: str) -> None:
        self.left_edit.setText(first)
        self.right_edit.setText(second)

    def set_removable(self, removable: bool) -> None:
        self._remove_btn.setVisible(removable)

    def to_folder_pair(self) -> FolderPair:
        return FolderPair(self.left_edit.text().strip(), self.right_edit.text().strip())

    def _swap(self) -> None:
        left_txt = self.left_edit.text()
        self.left_edit.setText(self.right_edit.text())
        self.right_edit.setText(left_txt)

    def _browse(self, target: QLineEdit, title: str) -> None:
        cur = target.text().strip()
        start = cur if cur and Path(cur).exists() else str(Path.home())
        picked = pick_directory_dialog(self.window(), title, start)
        if picked:
            target.setText(str(Path(picked)))


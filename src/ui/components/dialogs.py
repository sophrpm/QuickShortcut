"""Reusable modal confirmation and create-folder dialogs."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.features.carpetas import validate_folder_name
from src.ui.components.controls import ElidedPathLabel
from src.ui.theme import apply_windows_titlebar_theme, build_stylesheet, create_vector_icon

class ActionConfirmationDialog(QDialog):
    """Topmost Qt 6 confirmation dialog styled in the active blue theme."""

    def __init__(
        self,
        title: str,
        action_label: str,
        detail_message: str,
        palette: dict[str, str],
        is_dark: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setMinimumWidth(440)
        self.setStyleSheet(build_stylesheet(palette))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 20, 20, 20)

        card = QFrame()
        card.setObjectName("SurfaceCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(22, 20, 22, 20)
        card_layout.setSpacing(12)

        badge = QLabel(action_label)
        badge.setStyleSheet(
            f"background-color: {palette['accent_soft']}; color: {palette['accent']};"
            f"border: 1px solid {palette['accent_border']}; border-radius: 12px;"
            "padding: 4px 12px; font-weight: 600; font-size: 9pt;"
        )
        badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        card_layout.addWidget(badge)

        heading = QLabel("¿Confirmar ejecución del atajo?")
        heading.setStyleSheet(f"font-size: 13pt; font-weight: 700; color: {palette['fg']};")
        card_layout.addWidget(heading)

        detail = QLabel(detail_message)
        detail.setWordWrap(True)
        detail.setStyleSheet(f"font-size: 10pt; color: {palette['muted']};")
        card_layout.addWidget(detail)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancelar")
        cancel_btn.setObjectName("SecondaryBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        confirm_btn = QPushButton("Confirmar")
        confirm_btn.setObjectName("PrimaryBtn")
        confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        confirm_btn.setDefault(True)
        confirm_btn.clicked.connect(self.accept)
        btn_row.addWidget(confirm_btn)

        card_layout.addSpacing(8)
        card_layout.addLayout(btn_row)
        outer.addWidget(card)

        apply_windows_titlebar_theme(self, is_dark)

    @property
    def confirmed(self) -> bool:
        """Return True if the user clicked Confirmar."""
        return self.result() == int(QDialog.DialogCode.Accepted)


class CreateFolderDialog(QDialog):
    """Topmost Qt 6 modal prompt asking for the new directory name inside ``parent_dir``."""

    def __init__(
        self,
        parent_dir: str,
        palette: dict[str, str],
        is_dark: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._parent_dir = Path(parent_dir)
        self._palette = palette
        self._folder_name: str | None = None

        self.setWindowTitle("Crear carpeta nueva")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setMinimumWidth(480)
        self.setStyleSheet(build_stylesheet(palette))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 20, 20, 20)

        card = QFrame()
        card.setObjectName("SurfaceCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(22, 20, 22, 20)
        card_layout.setSpacing(10)

        badge = QLabel("📁  Crear carpeta")
        badge.setStyleSheet(
            f"background-color: {palette['accent_soft']}; color: {palette['accent']};"
            f"border: 1px solid {palette['accent_border']}; border-radius: 12px;"
            "padding: 4px 12px; font-weight: 600; font-size: 9pt;"
        )
        badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        card_layout.addWidget(badge)

        heading = QLabel("Nombre del nuevo directorio")
        heading.setStyleSheet(f"font-size: 13pt; font-weight: 700; color: {palette['fg']};")
        card_layout.addWidget(heading)

        loc_box = QFrame()
        loc_box.setObjectName("PathBox")
        loc_row = QHBoxLayout(loc_box)
        loc_row.setContentsMargins(10, 7, 10, 7)
        loc_row.setSpacing(7)
        loc_icon = QLabel()
        loc_icon.setFixedSize(15, 15)
        loc_icon.setPixmap(create_vector_icon("folder", palette["muted"], 15).pixmap(15, 15))
        loc_row.addWidget(loc_icon)
        loc_lbl = ElidedPathLabel(str(self._parent_dir))
        loc_lbl.setStyleSheet(f"font-size: 9pt; color: {palette['muted']};")
        loc_row.addWidget(loc_lbl, 1)
        card_layout.addWidget(loc_box)

        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("Ej. Nuevo Proyecto  o  2026/Facturas")
        self._name_edit.textChanged.connect(self._refresh_validation)
        self._name_edit.returnPressed.connect(self._handle_submit)
        card_layout.addWidget(self._name_edit)

        self._status_lbl = QLabel("Puedes crear subcarpetas separando con / o \\.")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setStyleSheet(f"font-size: 8.5pt; color: {palette['muted']};")
        card_layout.addWidget(self._status_lbl)

        self._open_after_chk = QCheckBox("Abrir carpeta creada en el Explorador")
        self._open_after_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_after_chk.setStyleSheet(f"font-size: 9pt; color: {palette['fg']};")
        card_layout.addWidget(self._open_after_chk)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancelar")
        cancel_btn.setObjectName("SecondaryBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self._create_btn = QPushButton("Crear carpeta")
        self._create_btn.setObjectName("PrimaryBtn")
        self._create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._create_btn.setDefault(True)
        self._create_btn.setEnabled(False)
        self._create_btn.clicked.connect(self._handle_submit)
        btn_row.addWidget(self._create_btn)

        card_layout.addSpacing(6)
        card_layout.addLayout(btn_row)
        outer.addWidget(card)

        apply_windows_titlebar_theme(self, is_dark)
        self._name_edit.setFocus()

    @property
    def folder_name(self) -> str | None:
        """Return the validated folder name if accepted, or ``None`` if cancelled."""
        return self._folder_name

    @property
    def open_after_create(self) -> bool:
        """Return True if the user asked to open the created folder in File Explorer."""
        return self._open_after_chk.isChecked()

    def _refresh_validation(self, text: str) -> None:
        p = self._palette
        cleaned = text.strip()
        if not cleaned:
            self._create_btn.setEnabled(False)
            self._status_lbl.setText("Puedes crear subcarpetas separando con / o \\.")
            self._status_lbl.setStyleSheet(f"font-size: 8.5pt; color: {p['muted']};")
            return

        try:
            segments = validate_folder_name(cleaned)
        except ValueError as exc:
            self._create_btn.setEnabled(False)
            self._status_lbl.setText(f"⚠  {exc}")
            self._status_lbl.setStyleSheet(
                f"font-size: 8.5pt; font-weight: 600; color: {p['accent']};"
            )
            return

        candidate = self._parent_dir.joinpath(*segments)
        if candidate.exists():
            self._create_btn.setEnabled(False)
            self._status_lbl.setText(f"⚠  Ya existe '{candidate.name}' en esta ubicación.")
            self._status_lbl.setStyleSheet(
                f"font-size: 8.5pt; font-weight: 600; color: {p['accent']};"
            )
            return

        self._create_btn.setEnabled(True)
        self._status_lbl.setText(f"✓  Se creará: {candidate}")
        self._status_lbl.setStyleSheet(
            f"font-size: 8.5pt; font-weight: 600; color: {p['status_active']};"
        )

    def _handle_submit(self) -> None:
        cleaned = self._name_edit.text().strip()
        if not cleaned or not self._create_btn.isEnabled():
            return
        try:
            validate_folder_name(cleaned)
        except ValueError:
            return
        self._folder_name = cleaned
        self.accept()

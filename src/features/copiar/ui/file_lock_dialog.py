"""Centered PySide6 modal dialog alerting the user when a file is in use (Retry / Cancel)."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src import __version__
from src.features.copiar.ui.conflict_media import load_item_preview_pixmap
from src.shared.io_engine import FileLockAction, FileLockInfo
from src.ui.components.controls import ElidedPathLabel
from src.ui.components.positioning import install_center_on_show
from src.ui.theme import apply_windows_titlebar_theme, build_stylesheet, create_vector_icon


class FileInUseDialog(QDialog):
    """Minimalist topmost modal shown when a file or folder is open in another program.

    Displays the locked file path, detected locking application(s) (via Windows Restart
    Manager when available), and prominent **Reintentar** / **Cancelar** controls.
    """

    def __init__(
        self,
        lock_info: FileLockInfo,
        palette: dict[str, str],
        is_dark: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._lock_info = lock_info
        self._decision = FileLockAction.CANCEL

        noun = "Carpeta en uso" if lock_info.is_dir else "Archivo en uso"
        self.setWindowTitle(f"{noun} — QuickShortcut v{__version__}")
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        self.setMinimumWidth(520)
        self.setStyleSheet(build_stylesheet(palette))

        self._build_ui(palette)
        self.adjustSize()
        apply_windows_titlebar_theme(self, is_dark)
        install_center_on_show(self)

    @property
    def decision(self) -> FileLockAction:
        """Return ``FileLockAction.RETRY`` or ``FileLockAction.CANCEL``."""
        return self._decision

    def _build_ui(self, p: dict[str, str]) -> None:
        info = self._lock_info
        warn_color = p.get("warning", p["accent"])
        warn_soft = p.get("warning_soft", p["accent_soft"])
        warn_border = p.get("warning_border", p["accent_border"])

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(16)

        # Header row: warning icon + title + concise instruction
        header = QHBoxLayout()
        header.setSpacing(12)

        icon_box = QLabel()
        icon_box.setFixedSize(36, 36)
        icon_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_box.setStyleSheet(
            f"background-color: {warn_soft}; border: 1px solid {warn_border}; border-radius: 6px;"
        )
        icon_box.setPixmap(create_vector_icon("warning", warn_color, 18).pixmap(18, 18))
        header.addWidget(icon_box, 0, Qt.AlignmentFlag.AlignTop)

        head_text = QVBoxLayout()
        head_text.setSpacing(3)
        subject = "La carpeta está en uso" if info.is_dir else "El archivo está en uso"
        title_lbl = QLabel(subject)
        title_lbl.setStyleSheet(f"font-size: 13pt; font-weight: 600; color: {p['fg']};")
        head_text.addWidget(title_lbl)

        instruction = (
            "No se puede completar la operación porque el elemento está abierto o bloqueado "
            "por otro programa. Ciérralo y presiona Reintentar."
        )
        desc_lbl = QLabel(instruction)
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet(f"font-size: 9pt; color: {p['muted']};")
        head_text.addWidget(desc_lbl)
        header.addLayout(head_text, 1)
        root.addLayout(header)

        # Locked file detail card (1px hairline border)
        card = QFrame()
        card.setObjectName("SurfaceCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        card_layout.setSpacing(10)

        file_row = QHBoxLayout()
        file_row.setSpacing(12)

        preview = QLabel()
        preview.setFixedSize(40, 40)
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview.setStyleSheet(
            f"background-color: {p['surface_alt']}; border: 1px solid {p['border']};"
            "border-radius: 6px;"
        )
        preview.setPixmap(load_item_preview_pixmap(info.path, info.is_dir, p, box_size=36))
        file_row.addWidget(preview, 0, Qt.AlignmentFlag.AlignVCenter)

        meta_col = QVBoxLayout()
        meta_col.setSpacing(2)

        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_lbl = QLabel(info.path.name)
        name_lbl.setStyleSheet(f"font-size: 10pt; font-weight: 600; color: {p['fg']};")
        name_row.addWidget(name_lbl, 0)

        op_badge = QLabel(info.operation)
        op_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        op_badge.setStyleSheet(
            f"background-color: {p['surface_alt']}; color: {p['muted']};"
            f"border: 1px solid {p['border']}; border-radius: 4px;"
            "padding: 1px 6px; font-size: 8pt; font-weight: 600;"
        )
        name_row.addWidget(op_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        name_row.addStretch(1)
        meta_col.addLayout(name_row)

        path_lbl = ElidedPathLabel(str(info.path.parent))
        path_lbl.setStyleSheet(f"font-size: 8.5pt; color: {p['muted']};")
        meta_col.addWidget(path_lbl)
        file_row.addLayout(meta_col, 1)
        card_layout.addLayout(file_row)

        if info.locking_processes:
            proc_list = ", ".join(info.locking_processes[:4])
            proc_lbl = QLabel(f"Abierto en: {proc_list}")
            proc_lbl.setWordWrap(True)
            proc_lbl.setStyleSheet(
                f"background-color: {warn_soft}; color: {p['fg']};"
                f"border: 1px solid {warn_border}; border-radius: 5px;"
                "padding: 6px 10px; font-size: 8.5pt; font-weight: 600;"
            )
            card_layout.addWidget(proc_lbl)

        if info.attempt > 1:
            retry_note = QLabel(
                f"Intento #{info.attempt}: el archivo sigue en uso. Verifica que el programa se haya cerrado por completo."
            )
            retry_note.setWordWrap(True)
            retry_note.setStyleSheet(f"font-size: 8.5pt; color: {warn_color}; font-weight: 600;")
            card_layout.addWidget(retry_note)

        root.addWidget(card)

        # Action buttons: Cancelar + Reintentar (default)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        cancel_btn = QPushButton("Cancelar")
        cancel_btn.setObjectName("SecondaryBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setToolTip("Cancelar esta operación sin modificar el archivo bloqueado")
        cancel_btn.clicked.connect(self._choose_cancel)
        btn_row.addWidget(cancel_btn)

        retry_btn = QPushButton("Reintentar")
        retry_btn.setObjectName("PrimaryBtn")
        retry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        retry_btn.setIcon(create_vector_icon("retry", "#FFFFFF", 14))
        retry_btn.setIconSize(QSize(14, 14))
        retry_btn.setDefault(True)
        retry_btn.setAutoDefault(True)
        retry_btn.setToolTip("Volver a intentar la operación ahora")
        retry_btn.clicked.connect(self._choose_retry)
        retry_btn.setFocus()
        btn_row.addWidget(retry_btn)

        root.addLayout(btn_row)

    def _choose_retry(self) -> None:
        self._decision = FileLockAction.RETRY
        self.accept()

    def _choose_cancel(self) -> None:
        self._decision = FileLockAction.CANCEL
        self.reject()


__all__ = ["FileInUseDialog"]

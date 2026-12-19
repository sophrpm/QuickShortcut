"""PySide6 TeraCopy-style comparative file/folder conflict resolution dialog (Spanish)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src import __version__
from src.config.models import ActionType
from src.features.copiar.conflicts import ConflictAction, ConflictDecision, ConflictInfo
from src.features.copiar.ui.conflict_media import (
    create_conflict_tile_icon,
    format_size_kb,
    format_spanish_date,
    load_item_preview_pixmap,
)
from src.ui.components import ElidedPathLabel
from src.ui.theme import apply_windows_titlebar_theme, build_stylesheet


class FileConflictDialog(QDialog):
    """Modal comparative conflict dialog (Spanish) inspired by TeraCopy / Windows Explorer.

    Displays source vs. destination metadata (recency, timestamp, size, preview) with
    5 primary action tiles (Sobrescribir, Sobrescribir todos, Omitir, Omitir todos,
    Conservar ambos) and 6 batch-level rules (más antiguos, más pequeños, tamaño diferente,
    renombrar copiados, renombrar destino, renombrar destinos más antiguos).
    """

    def __init__(
        self,
        conflict: ConflictInfo,
        palette: dict[str, str],
        is_dark: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._conflict = conflict
        self._is_dark = is_dark
        self._decision = ConflictDecision(action=ConflictAction.CANCEL, apply_to_all=False)

        header_title = (
            "La carpeta de destino ya existe"
            if conflict.is_dir
            else "El archivo de destino ya existe"
        )
        self.setWindowTitle(f"{header_title} — QuickShortcut v{__version__}")
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        self.setMinimumWidth(680)
        self.setStyleSheet(build_stylesheet(palette))

        self._build_ui(palette)
        self.adjustSize()
        apply_windows_titlebar_theme(self, is_dark)

    @property
    def decision(self) -> ConflictDecision:
        """Return the user's chosen ``ConflictDecision``."""
        return self._decision

    def _build_ui(self, p: dict[str, str]) -> None:
        conflict = self._conflict
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 14)
        root.setSpacing(0)

        # Optional same-file/folder safety notice
        if conflict.is_same_file:
            same_noun = "la misma carpeta" if conflict.is_dir else "el mismo archivo"
            warn = QLabel(
                f"Aviso: el origen y el destino apuntan exactamente a {same_noun}. "
                "Elige Omitir o Conservar ambos para crear una copia."
            )
            warn.setWordWrap(True)
            warn.setStyleSheet(
                f"background-color: {p['info_bg']}; color: {p['info_fg']};"
                f"border-bottom: 1px solid {p['info_border']};"
                "padding: 8px 18px; font-size: 8.5pt; font-weight: 600;"
            )
            root.addWidget(warn)

        # 1) Top row: Source file (being copied)
        src_date_tag, src_date_highlight = self._date_label_for(is_source=True)
        src_size_text = (
            "Carpeta de origen" if conflict.is_dir else format_size_kb(conflict.source_size)
        )
        root.addWidget(
            self._build_item_row(
                path=conflict.source,
                role_tag="Origen",
                date_text=src_date_tag,
                date_highlight=src_date_highlight,
                size_text=src_size_text,
                is_dir=conflict.is_dir,
                palette=p,
            )
        )

        # 2) Middle 5-Tile Primary Action Strip
        root.addWidget(self._build_primary_tile_strip(p))

        # 3) Bottom row: Existing destination file
        dst_date_tag, dst_date_highlight = self._date_label_for(is_source=False)
        dst_size_text = self._destination_size_label()
        root.addWidget(
            self._build_item_row(
                path=conflict.destination,
                role_tag="Destino",
                date_text=dst_date_tag,
                date_highlight=dst_date_highlight,
                size_text=dst_size_text,
                is_dir=conflict.is_dir,
                palette=p,
            )
        )

        # 4) "Más opciones, aplicables a todos los archivos" section + 2x3 grid
        more_wrap = QWidget()
        more_layout = QVBoxLayout(more_wrap)
        more_layout.setContentsMargins(18, 8, 18, 4)
        more_layout.setSpacing(10)

        more_lbl = QLabel(
            "Más opciones, aplicables a todos los elementos"
            if conflict.is_dir
            else "Más opciones, aplicables a todos los archivos"
        )
        more_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 9pt; font-weight: 600;")
        more_layout.addWidget(more_lbl)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)

        is_move = conflict.action is ActionType.MOVE
        rename_incoming_lbl = (
            "Renombrar todos los elementos movidos"
            if is_move
            else "Renombrar todos los archivos copiados"
        )
        rename_incoming_tip = (
            "Conserva todos los elementos existentes en destino y guarda cada elemento movido como «nombre (1).ext»."
            if is_move
            else "Conserva todos los archivos existentes en destino y guarda cada copia como «nombre (1).ext»."
        )
        incoming_verb = "mueve" if is_move else "copia"

        batch_specs: list[tuple[int, int, str, ConflictAction, str, bool]] = [
            (
                0,
                0,
                "Sobrescribir todos los más antiguos",
                ConflictAction.OVERWRITE_OLDER,
                "Sobrescribe únicamente si el archivo de origen es más reciente que el de destino; omite el resto.",
                not conflict.is_same_file,
            ),
            (
                0,
                1,
                rename_incoming_lbl,
                ConflictAction.RENAME,
                rename_incoming_tip,
                True,
            ),
            (
                1,
                0,
                "Reemplazar todos los más pequeños",
                ConflictAction.REPLACE_SMALLER,
                "Sobrescribe únicamente cuando el archivo de destino es más pequeño que el de origen; omite el resto.",
                not conflict.is_same_file,
            ),
            (
                1,
                1,
                "Renombrar todos los archivos de destino",
                ConflictAction.RENAME_TARGET,
                f"Renombra cada elemento existente en destino a «nombre (1).ext» y {incoming_verb} el nuevo con el nombre original.",
                not conflict.is_same_file,
            ),
            (
                2,
                0,
                "Reemplazar si el tamaño es diferente",
                ConflictAction.REPLACE_SIZE_DIFF,
                "Sobrescribe únicamente cuando el tamaño en bytes difiere entre origen y destino; omite los iguales.",
                not conflict.is_same_file,
            ),
            (
                2,
                1,
                "Renombrar todos los destinos más antiguos",
                ConflictAction.RENAME_OLDER_TARGET,
                "Si el archivo en destino es más antiguo, lo renombra a «nombre (1).ext» y guarda el nuevo con el nombre original.",
                not conflict.is_same_file,
            ),
        ]

        btn_bg = "#2B3240" if self._is_dark else p["surface_alt"]
        btn_hover = "#364154" if self._is_dark else p["accent_soft"]
        btn_border = "#3C4658" if self._is_dark else p["border"]
        batch_qss = (
            f"QPushButton {{ background-color: {btn_bg}; color: {p['fg']}; "
            f"border: 1px solid {btn_border}; border-radius: 6px; "
            "padding: 9px 12px; font-size: 9pt; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {btn_hover}; border-color: {p['accent']}; }}"
            f"QPushButton:disabled {{ color: {p['muted']}; background-color: {p['surface']}; }}"
        )

        for row, col, text, action, tip, enabled in batch_specs:
            btn = QPushButton(text)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tip)
            btn.setEnabled(enabled)
            btn.setMinimumHeight(38)
            btn.setStyleSheet(batch_qss)
            btn.clicked.connect(
                lambda _checked=False, act=action: self._choose(act, apply_to_all=True)
            )
            grid.addWidget(btn, row, col)

        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        more_layout.addLayout(grid)

        # Compact footer with remaining conflict counter & Cancel button
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 6, 0, 0)
        op_noun = "el movimiento" if is_move else "la copia"
        rem = conflict.remaining_conflicts
        if rem > 0:
            rem_phrase = "Queda 1 conflicto más" if rem == 1 else f"Quedan {rem} conflictos más"
            status_txt = f"{rem_phrase} en este lote · Pulsa Esc para cancelar"
        else:
            status_txt = f"Pulsa Esc o Cancelar para detener {op_noun}"
        status_lbl = QLabel(status_txt)
        status_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 8pt;")
        footer.addWidget(status_lbl, 1)

        cancel_btn = QPushButton("Cancelar movimiento" if is_move else "Cancelar copia")
        cancel_btn.setObjectName("SecondaryBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setToolTip(f"Detener toda la operación de {'movimiento' if is_move else 'copia'} sin modificar archivos")
        cancel_btn.clicked.connect(lambda: self._choose(ConflictAction.CANCEL, apply_to_all=False))
        footer.addWidget(cancel_btn, 0)
        more_layout.addLayout(footer)

        root.addWidget(more_wrap)

    def _date_label_for(self, *, is_source: bool) -> tuple[str, bool]:
        """Return (Spanish relative date text, should_highlight) for source or destination."""
        c = self._conflict
        ts = c.source_mtime if is_source else c.destination_mtime
        date_str = format_spanish_date(ts)
        if c.is_source_newer:
            return (
                (f"Más reciente: {date_str}", True)
                if is_source
                else (f"Más antiguo: {date_str}", False)
            )
        if c.is_destination_newer:
            return (
                (f"Más antiguo: {date_str}", False)
                if is_source
                else (f"Más reciente: {date_str}", True)
            )
        return (f"Misma fecha: {date_str}", False)

    def _destination_size_label(self) -> str:
        c = self._conflict
        if c.is_dir:
            return "Carpeta existente"
        if c.is_same_size:
            return "Mismo tamaño"
        base = format_size_kb(c.destination_size)
        if c.is_destination_smaller:
            return f"{base} · Más pequeño"
        return f"{base} · Más grande"

    def _build_item_row(
        self,
        *,
        path: Path,
        role_tag: str,
        date_text: str,
        date_highlight: bool,
        size_text: str,
        is_dir: bool,
        palette: dict[str, str],
    ) -> QFrame:
        row_frame = QFrame()
        row_frame.setStyleSheet("QFrame { background-color: transparent; border: none; }")
        row = QHBoxLayout(row_frame)
        row.setContentsMargins(18, 14, 18, 14)
        row.setSpacing(12)

        # Left preview box (thumbnail or native Windows file icon)
        thumb = QLabel()
        thumb.setFixedSize(46, 46)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb_bg = "#202632" if self._is_dark else palette["surface_alt"]
        thumb.setStyleSheet(
            f"background-color: {thumb_bg}; border: 1px solid {palette['border']};"
            "border-radius: 6px;"
        )
        thumb.setPixmap(load_item_preview_pixmap(path, is_dir, palette, box_size=44))
        row.addWidget(thumb, 0, Qt.AlignmentFlag.AlignVCenter)

        # Center: filename + parent folder path
        info_col = QVBoxLayout()
        info_col.setSpacing(3)

        name_row = QHBoxLayout()
        name_row.setSpacing(6)
        name_lbl = QLabel(path.name)
        name_lbl.setStyleSheet(f"color: {palette['fg']}; font-size: 10.5pt; font-weight: 700;")
        name_row.addWidget(name_lbl, 0)

        role_pill = QLabel(role_tag)
        role_pill.setStyleSheet(
            f"background-color: {palette['accent_soft']}; color: {palette['accent']};"
            f"border: 1px solid {palette['accent_border']}; border-radius: 4px;"
            "padding: 1px 6px; font-size: 7.5pt; font-weight: 700;"
        )
        name_row.addWidget(role_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        name_row.addStretch(1)
        info_col.addLayout(name_row)

        parent_text = f"{path.parent}\\"
        path_lbl = ElidedPathLabel(parent_text)
        path_lbl.setStyleSheet(f"color: {palette['muted']}; font-size: 8.5pt;")
        info_col.addWidget(path_lbl)
        row.addLayout(info_col, 1)

        # Right: recency + date and size comparison
        meta_col = QVBoxLayout()
        meta_col.setSpacing(3)
        meta_col.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        date_lbl = QLabel(date_text)
        date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        date_color = palette["fg"] if date_highlight else palette["muted"]
        date_weight = "700" if date_highlight else "600"
        date_lbl.setStyleSheet(
            f"color: {date_color}; font-size: 9.2pt; font-weight: {date_weight};"
        )
        meta_col.addWidget(date_lbl)

        size_lbl = QLabel(size_text)
        size_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        size_lbl.setStyleSheet(f"color: {palette['muted']}; font-size: 8.8pt;")
        meta_col.addWidget(size_lbl)
        row.addLayout(meta_col, 0)

        return row_frame

    def _build_primary_tile_strip(self, p: dict[str, str]) -> QFrame:
        """Build the full-width 5-button icon+label action bar matching the reference design."""
        conflict = self._conflict
        strip = QFrame()
        strip_bg = "#252B37" if self._is_dark else p["surface_alt"]
        strip.setStyleSheet(
            f"QFrame {{ background-color: {strip_bg}; "
            f"border-top: 1px solid {p['border']}; border-bottom: 1px solid {p['border']}; }}"
        )
        layout = QHBoxLayout(strip)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        overwrite_tip = (
            "Reemplaza por completo la carpeta existente en el destino por la de origen"
            if conflict.is_dir
            else "Reemplaza este archivo en el destino"
        )
        overwrite_all_tip = (
            "Reemplaza todos los archivos y carpetas en conflicto de esta operación"
        )

        tile_specs: list[tuple[str, str, ConflictAction, bool, bool, bool, str]] = [
            (
                "overwrite",
                "Sobrescribir",
                ConflictAction.OVERWRITE,
                False,
                False,
                not conflict.is_same_file,
                overwrite_tip,
            ),
            (
                "overwrite_all",
                "Sobrescribir todos",
                ConflictAction.OVERWRITE,
                True,
                False,
                not conflict.is_same_file,
                overwrite_all_tip,
            ),
            (
                "skip",
                "Omitir",
                ConflictAction.SKIP,
                False,
                True,  # Highlighted safe primary tile (matching blue Skip tile)
                True,
                "Conserva el elemento existente y continúa con el siguiente",
            ),
            (
                "skip_all",
                "Omitir todos",
                ConflictAction.SKIP,
                True,
                False,
                True,
                "Omite automáticamente todos los elementos que ya existan en destino",
            ),
            (
                "keep_both",
                "Conservar ambos",
                ConflictAction.RENAME,
                False,
                False,
                True,
                "Conserva el elemento existente y renombra el entrante como «nombre (1)»",
            ),
        ]

        tile_hover = "#323B4D" if self._is_dark else p["accent_soft"]

        for icon_kind, label, action, apply_all, is_featured, enabled, tooltip in tile_specs:
            btn = QToolButton()
            btn.setText(label)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            btn.setIconSize(QSize(30, 30))
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setFixedHeight(88)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tooltip)
            btn.setEnabled(enabled)

            if is_featured:
                fg_col = "#FFFFFF"
                btn.setIcon(create_conflict_tile_icon(icon_kind, fg_col, 30))
                btn.setStyleSheet(
                    f"QToolButton {{ background-color: {p['accent']}; color: #FFFFFF; "
                    "border: none; padding: 10px 6px; font-size: 9pt; font-weight: 700; }}"
                    f"QToolButton:hover {{ background-color: {p['accent_hover']}; }}"
                    f"QToolButton:pressed {{ background-color: {p['accent_pressed']}; }}"
                )
                btn.setFocus()
            else:
                fg_col = p["fg"] if enabled else p["muted"]
                btn.setIcon(create_conflict_tile_icon(icon_kind, fg_col, 30))
                btn.setStyleSheet(
                    f"QToolButton {{ background-color: transparent; color: {fg_col}; "
                    "border: none; padding: 10px 6px; font-size: 9pt; font-weight: 600; }}"
                    f"QToolButton:hover {{ background-color: {tile_hover}; }}"
                    f"QToolButton:disabled {{ color: {p['muted']}; }}"
                )

            btn.clicked.connect(
                lambda _checked=False, act=action, all_flag=apply_all: self._choose(
                    act, apply_to_all=all_flag
                )
            )
            layout.addWidget(btn, 1)

        return strip

    def _choose(self, action: ConflictAction, *, apply_to_all: bool) -> None:
        self._decision = ConflictDecision(action=action, apply_to_all=apply_to_all)
        if action is ConflictAction.CANCEL:
            self.reject()
        else:
            self.accept()

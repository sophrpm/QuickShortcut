"""Embedded PySide6 LegalView displaying EULA, licenses, and safety warnings."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from src.config.models import AppSettings
from src.core.legal_texts import (
    LEGAL_PERMISSIONS_TEXT,
    SAFETY_WARNINGS_TEXT,
    TERMS_AND_CONDITIONS_TEXT,
)
from src.ui.theme import create_vector_icon

class LegalView(QWidget):
    """Dedicated Qt 6 view for License, Legal Permissions, and Safety Warnings."""

    def __init__(
        self,
        palette: dict[str, str],
        on_accept_terms: Callable[[str], None],
        on_back: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette
        self._on_accept_terms = on_accept_terms
        self._on_back = on_back
        self._terms_accepted = False
        self._terms_accepted_at = ""
        self._active_tab = "terms"

        self._tab_buttons: dict[str, QPushButton] = {}
        self._back_btn: QPushButton | None = None
        self._sub_lbl: QLabel | None = None
        self._warning_banner: QFrame | None = None
        self._warning_lbl: QLabel | None = None
        self._doc_edit: QTextEdit | None = None
        self._accept_btn: QPushButton | None = None
        self._accepted_badge: QLabel | None = None

        self._build_ui()
        self.switch_tab("terms")

    @property
    def active_tab(self) -> str:
        """Return currently displayed legal tab key."""
        return self._active_tab

    def load_terms_state(self, settings: AppSettings) -> None:
        """Synchronize terms acceptance status from application settings."""
        self._terms_accepted = settings.terms_accepted
        self._terms_accepted_at = settings.terms_accepted_at
        self._refresh_accept_bar()

    def apply_palette(self, palette: dict[str, str]) -> None:
        """Update icons and labels when theme changes."""
        self._palette = palette
        if self._back_btn is not None:
            self._back_btn.setIcon(create_vector_icon("back", palette["fg"], 18))
        if self._sub_lbl is not None:
            self._sub_lbl.setStyleSheet(f"color: {palette['muted']}; font-size: 9pt;")
        if self._warning_lbl is not None:
            self._warning_lbl.setStyleSheet(
                f"color: {palette['info_fg']}; font-size: 9pt; font-weight: 600;"
            )
        if self._accepted_badge is not None:
            self._accepted_badge.setStyleSheet(
                f"background-color: {palette['accent_soft']}; color: {palette['accent']};"
                f"border: 1px solid {palette['accent_border']}; border-radius: 14px;"
                "padding: 6px 14px; font-weight: 600; font-size: 9pt;"
            )

    def _build_ui(self) -> None:
        p = self._palette
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        # Header
        header_row = QHBoxLayout()
        header_row.setSpacing(12)

        back_btn = QPushButton()
        back_btn.setObjectName("IconBtn")
        back_btn.setFixedSize(38, 38)
        back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        back_btn.setIcon(create_vector_icon("back", p["fg"], 18))
        back_btn.setIconSize(QSize(18, 18))
        back_btn.setToolTip("Volver al panel principal")
        back_btn.clicked.connect(self._on_back)
        self._back_btn = back_btn
        header_row.addWidget(back_btn)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel("Legal y Términos")
        title_lbl.setStyleSheet("font-size: 16pt; font-weight: 600;")
        sub_lbl = QLabel("Consulta la licencia MIT, permisos del sistema y advertencias de uso.")
        sub_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 9pt;")
        self._sub_lbl = sub_lbl
        title_col.addWidget(title_lbl)
        title_col.addWidget(sub_lbl)
        header_row.addLayout(title_col, 1)

        return_btn = QPushButton("Volver al Dashboard")
        return_btn.setObjectName("SecondaryBtn")
        return_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return_btn.clicked.connect(self._on_back)
        header_row.addWidget(return_btn)
        layout.addLayout(header_row)

        # Legal Sub-Tabs
        tab_row = QHBoxLayout()
        tab_row.setSpacing(8)
        for key, label in (
            ("terms", "Términos y Condiciones"),
            ("legal", "Permisos Legales"),
            ("warnings", "Advertencias"),
        ):
            btn = QPushButton(label)
            btn.setObjectName("TabPill")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=key: self.switch_tab(k))
            tab_row.addWidget(btn)
            self._tab_buttons[key] = btn
        tab_row.addStretch()
        layout.addLayout(tab_row)

        # Document Card
        card = QFrame()
        card.setObjectName("SurfaceCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 18, 20, 18)
        card_layout.setSpacing(12)

        warning_banner = QFrame()
        warning_banner.setObjectName("InfoBanner")
        wb_layout = QHBoxLayout(warning_banner)
        wb_layout.setContentsMargins(14, 10, 14, 10)
        warning_lbl = QLabel(
            "Aviso importante: revisa estas advertencias antes de usar comandos de energía o cierre de ventanas."
        )
        warning_lbl.setWordWrap(True)
        warning_lbl.setStyleSheet(f"color: {p['info_fg']}; font-size: 9pt; font-weight: 600;")
        wb_layout.addWidget(warning_lbl)
        warning_banner.setVisible(False)
        self._warning_banner = warning_banner
        self._warning_lbl = warning_lbl
        card_layout.addWidget(warning_banner)

        doc_edit = QTextEdit()
        doc_edit.setReadOnly(True)
        self._doc_edit = doc_edit
        card_layout.addWidget(doc_edit, 1)

        # Terms Acceptance Footer
        accept_row = QHBoxLayout()
        accept_btn = QPushButton("Aceptar Términos y Condiciones")
        accept_btn.setObjectName("PrimaryBtn")
        accept_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        accept_btn.clicked.connect(self._accept_now)
        self._accept_btn = accept_btn
        accept_row.addWidget(accept_btn)

        accepted_badge = QLabel()
        accepted_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        accepted_badge.setStyleSheet(
            f"background-color: {p['accent_soft']}; color: {p['accent']};"
            f"border: 1px solid {p['accent_border']}; border-radius: 14px;"
            "padding: 6px 14px; font-weight: 600; font-size: 9pt;"
        )
        self._accepted_badge = accepted_badge
        accept_row.addWidget(accepted_badge)
        accept_row.addStretch()
        card_layout.addLayout(accept_row)

        layout.addWidget(card, 1)

    def switch_tab(self, tab_key: str) -> None:
        """Switch active legal document tab."""
        self._active_tab = tab_key
        for key, btn in self._tab_buttons.items():
            btn.setProperty("active", "true" if key == tab_key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        if self._warning_banner is not None:
            self._warning_banner.setVisible(tab_key == "warnings")

        if self._doc_edit is not None:
            if tab_key == "terms":
                self._doc_edit.setPlainText(TERMS_AND_CONDITIONS_TEXT)
            elif tab_key == "legal":
                self._doc_edit.setPlainText(LEGAL_PERMISSIONS_TEXT)
            else:
                self._doc_edit.setPlainText(SAFETY_WARNINGS_TEXT)

        self._refresh_accept_bar()

    def _refresh_accept_bar(self) -> None:
        if self._accept_btn is None or self._accepted_badge is None:
            return
        show_terms = self._active_tab == "terms"
        if not show_terms:
            self._accept_btn.setVisible(False)
            self._accepted_badge.setVisible(False)
            return

        if self._terms_accepted:
            stamp = self._terms_accepted_at[:10] if self._terms_accepted_at else "registrada"
            self._accepted_badge.setText(f"✓  Términos aceptados ({stamp})")
            self._accepted_badge.setVisible(True)
            self._accept_btn.setVisible(False)
        else:
            self._accept_btn.setVisible(True)
            self._accepted_badge.setVisible(False)

    def _accept_now(self) -> None:
        stamp = datetime.now(timezone.utc).isoformat()
        self._terms_accepted = True
        self._terms_accepted_at = stamp
        self._on_accept_terms(stamp)
        self._refresh_accept_bar()

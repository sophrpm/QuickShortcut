"""PySide6 in-place SettingsView (preferences only) and LegalView (terms, licenses, warnings)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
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
from src.ui.widgets import AnimatedToggleSwitch, create_vector_icon


class SettingsView(QWidget):
    """Embedded Qt 6 Settings panel with non-duplicated startup, safety, explorer, and backup options."""

    def __init__(
        self,
        palette: dict[str, str],
        on_save_settings: Callable[[AppSettings], tuple[bool, str]],
        on_export_config: Callable[[str], tuple[bool, str]],
        on_import_config: Callable[[str], tuple[bool, str]],
        on_open_logs_folder: Callable[[], None],
        on_back: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette
        self._on_save_settings = on_save_settings
        self._on_export_config = on_export_config
        self._on_import_config = on_import_config
        self._on_open_logs_folder = on_open_logs_folder
        self._on_back = on_back

        self._draft = AppSettings()
        self._switches: list[AnimatedToggleSwitch] = []
        self._back_btn: QPushButton | None = None
        self._startup_switch: AnimatedToggleSwitch | None = None
        self._confirm_power_switch: AnimatedToggleSwitch | None = None
        self._universal_explorer_switch: AnimatedToggleSwitch | None = None
        self._subtitle_labels: list[QLabel] = []
        self._dividers: list[QFrame] = []

        self._build_ui()

    @property
    def draft_settings(self) -> AppSettings:
        """Return the current unsaved settings draft."""
        return self._draft

    def load_settings(self, settings: AppSettings, startup_active: bool) -> None:
        """Populate controls from persisted settings and live Windows startup state."""
        self._draft = AppSettings(
            theme=settings.theme,
            run_on_startup=startup_active,
            confirm_all_actions=settings.confirm_all_actions,
            confirm_power_actions=settings.confirm_power_actions,
            universal_explorer_support=settings.universal_explorer_support,
            always_run_as_admin=settings.always_run_as_admin,
            terms_accepted=settings.terms_accepted,
            terms_accepted_at=settings.terms_accepted_at,
        )
        if self._startup_switch is not None:
            self._startup_switch.set_checked_silent(self._draft.run_on_startup)
        if self._confirm_power_switch is not None:
            self._confirm_power_switch.set_checked_silent(self._draft.confirm_power_actions)
        if self._universal_explorer_switch is not None:
            self._universal_explorer_switch.set_checked_silent(
                self._draft.universal_explorer_support
            )

    def apply_palette(self, palette: dict[str, str]) -> None:
        """Update icons, switch track colors, and dividers when Light/Dark mode changes."""
        self._palette = palette
        if self._back_btn is not None:
            self._back_btn.setIcon(create_vector_icon("back", palette["fg"], 18))
        for sw in self._switches:
            sw.set_colors(palette["switch_on"], palette["switch_off"], palette["switch_thumb"])
        for lbl in self._subtitle_labels:
            lbl.setStyleSheet(f"color: {palette['muted']}; font-size: 9pt; padding-bottom: 2px;")
        for div in self._dividers:
            div.setStyleSheet(f"background-color: {palette['border']};")

    def _build_ui(self) -> None:
        p = self._palette
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(16)

        # --- Header ---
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
        title_lbl = QLabel("Configuración")
        title_lbl.setStyleSheet("font-size: 19pt; font-weight: 700;")
        sub_lbl = QLabel(
            "Inicio automático con Windows, seguridad, exploradores y respaldos locales."
        )
        sub_lbl.setWordWrap(True)
        sub_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        sub_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 9pt; padding-bottom: 2px;")
        self._subtitle_labels.append(sub_lbl)
        title_col.addWidget(title_lbl)
        title_col.addWidget(sub_lbl)
        header_row.addLayout(title_col, 1)

        cancel_btn = QPushButton("Cancelar")
        cancel_btn.setObjectName("SecondaryBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self._on_back)
        header_row.addWidget(cancel_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        save_btn = QPushButton("Guardar y volver")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._save_and_return)
        header_row.addWidget(save_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        root_layout.addLayout(header_row)

        # --- Scrollable Settings Surface Card ---
        card = QFrame()
        card.setObjectName("SurfaceCard")
        card_outer = QVBoxLayout(card)
        card_outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        body_widget = QWidget()
        body_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        body = QVBoxLayout(body_widget)
        body.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        body.setContentsMargins(24, 22, 24, 22)
        body.setSpacing(16)

        # Run on Startup Toggle
        self._startup_switch = self._add_toggle_row(
            body,
            title="Iniciar automáticamente con Windows (Run on Startup)",
            subtitle="Registra QuickShortcut para iniciarse automáticamente en la bandeja del sistema al encender tu PC.",
            on_change=self._set_startup_draft,
        )

        self._add_divider(body)

        # Power Commands Confirmation Toggle
        self._confirm_power_switch = self._add_toggle_row(
            body,
            title="Confirmar siempre comandos de energía (Recomendado)",
            subtitle="Solicita confirmación obligatoria antes de Apagar, Reiniciar o Suspender el equipo.",
            on_change=self._set_confirm_power_draft,
        )

        self._add_divider(body)

        # Universal File Explorer Compatibility Toggle
        self._universal_explorer_switch = self._add_toggle_row(
            body,
            title="Compatibilidad con cualquier explorador de archivos (Everything, Files, Total Commander, etc.)",
            subtitle=(
                "Permite mover y copiar archivos seleccionados en Everything (lectura directa sin portapapeles) "
                "y en cualquier otro explorador de archivos de Windows restaurando automáticamente el portapapeles."
            ),
            on_change=self._set_universal_explorer_draft,
        )

        self._add_divider(body)

        # Backup & Diagnostics Section
        backup_section = QWidget()
        backup_section.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        backup_layout = QVBoxLayout(backup_section)
        backup_layout.setContentsMargins(0, 0, 0, 0)
        backup_layout.setSpacing(8)

        backup_title = QLabel("Respaldo y diagnóstico")
        backup_title.setWordWrap(True)
        backup_title.setStyleSheet("font-size: 11pt; font-weight: 700;")
        backup_sub = QLabel(
            "Exporta o importa tus atajos en JSON para migrar de equipo, o abre la carpeta local de logs rotativos."
        )
        backup_sub.setWordWrap(True)
        backup_sub.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        backup_sub.setStyleSheet(f"color: {p['muted']}; font-size: 9pt; padding-bottom: 2px;")
        self._subtitle_labels.append(backup_sub)
        backup_layout.addWidget(backup_title)
        backup_layout.addWidget(backup_sub)

        tools_row = QHBoxLayout()
        tools_row.setSpacing(10)

        export_btn = QPushButton("Exportar perfil (.json)")
        export_btn.setObjectName("SecondaryBtn")
        export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        export_btn.clicked.connect(self._handle_export)
        tools_row.addWidget(export_btn)

        import_btn = QPushButton("Importar perfil (.json)")
        import_btn.setObjectName("SecondaryBtn")
        import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        import_btn.clicked.connect(self._handle_import)
        tools_row.addWidget(import_btn)

        logs_btn = QPushButton("Abrir carpeta de logs")
        logs_btn.setObjectName("SecondaryBtn")
        logs_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        logs_btn.clicked.connect(self._on_open_logs_folder)
        tools_row.addWidget(logs_btn)

        tools_row.addStretch()
        backup_layout.addLayout(tools_row)
        body.addWidget(backup_section)
        body.addStretch(1)

        scroll.setWidget(body_widget)
        card_outer.addWidget(scroll)
        root_layout.addWidget(card, 1)

    def _add_toggle_row(
        self,
        parent_layout: QVBoxLayout,
        title: str,
        subtitle: str,
        on_change: Callable[[bool], None],
    ) -> AnimatedToggleSwitch:
        p = self._palette
        row_widget = QWidget()
        row_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(16)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(4)
        t_lbl = QLabel(title)
        t_lbl.setWordWrap(True)
        t_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        t_lbl.setStyleSheet("font-size: 10pt; font-weight: 600;")
        s_lbl = QLabel(subtitle)
        s_lbl.setWordWrap(True)
        s_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        s_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 9pt; padding-bottom: 2px;")
        self._subtitle_labels.append(s_lbl)
        text_col.addWidget(t_lbl)
        text_col.addWidget(s_lbl)
        row.addLayout(text_col, 1)

        sw = AnimatedToggleSwitch(
            checked=False,
            on_color=p["switch_on"],
            off_color=p["switch_off"],
            thumb_color=p["switch_thumb"],
            width=46,
            height=24,
        )
        sw.toggled_value.connect(on_change)
        self._switches.append(sw)
        row.addWidget(sw, 0, Qt.AlignmentFlag.AlignVCenter)
        parent_layout.addWidget(row_widget)
        return sw

    def _add_divider(self, parent_layout: QVBoxLayout) -> None:
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background-color: {self._palette['border']};")
        self._dividers.append(line)
        parent_layout.addWidget(line)

    def _set_startup_draft(self, value: bool) -> None:
        self._draft.run_on_startup = value

    def _set_confirm_power_draft(self, value: bool) -> None:
        self._draft.confirm_power_actions = value

    def _set_universal_explorer_draft(self, value: bool) -> None:
        self._draft.universal_explorer_support = value

    def _handle_export(self) -> None:
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar configuración de QuickShortcut",
            "quickshortcut_backup.json",
            "Archivo JSON (*.json)",
        )
        if not file_path:
            return
        ok, msg = self._on_export_config(file_path)
        if ok:
            QMessageBox.information(self, "Perfil exportado", msg)
        else:
            QMessageBox.warning(self, "Error al exportar", msg)

    def _handle_import(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Importar configuración de QuickShortcut",
            "",
            "Archivo JSON (*.json)",
        )
        if not file_path:
            return
        ok, msg = self._on_import_config(file_path)
        if ok:
            QMessageBox.information(self, "Perfil importado", msg)
        else:
            QMessageBox.warning(self, "Error al importar", msg)

    def _save_and_return(self) -> None:
        ok, message = self._on_save_settings(self._draft)
        if not ok and message:
            QMessageBox.warning(self, "Aviso de configuración", message)
        self._on_back()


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
        title_lbl.setStyleSheet("font-size: 19pt; font-weight: 700;")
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

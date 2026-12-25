"""Embedded PySide6 SettingsView for startup, confirmation, explorer, Syncer, and backups."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.config.models import AppSettings
from src.ui.components import (
    AnimatedToggleSwitch,
    pick_open_file_dialog,
    pick_save_file_dialog,
    show_info_message,
    show_warning_message,
)
from src.ui.theme import create_vector_icon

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
        self._start_in_tray_switch: AnimatedToggleSwitch | None = None
        self._confirm_power_switch: AnimatedToggleSwitch | None = None
        self._universal_explorer_switch: AnimatedToggleSwitch | None = None
        self._sync_recycle_switch: AnimatedToggleSwitch | None = None
        self._sync_checksum_switch: AnimatedToggleSwitch | None = None
        self._sync_parallel_spin: QSpinBox | None = None
        self._sync_exclusions_edit: QLineEdit | None = None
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
            start_in_tray=settings.start_in_tray,
            confirm_all_actions=settings.confirm_all_actions,
            confirm_power_actions=settings.confirm_power_actions,
            universal_explorer_support=settings.universal_explorer_support,
            always_run_as_admin=settings.always_run_as_admin,
            sync_send_to_recycle_bin=settings.sync_send_to_recycle_bin,
            sync_verify_checksum=settings.sync_verify_checksum,
            sync_parallel_ops=settings.sync_parallel_ops,
            sync_default_exclusions=settings.sync_default_exclusions,
            terms_accepted=settings.terms_accepted,
            terms_accepted_at=settings.terms_accepted_at,
        )
        if self._startup_switch is not None:
            self._startup_switch.set_checked_silent(self._draft.run_on_startup)
        if self._start_in_tray_switch is not None:
            self._start_in_tray_switch.set_checked_silent(self._draft.start_in_tray)
        if self._confirm_power_switch is not None:
            self._confirm_power_switch.set_checked_silent(self._draft.confirm_power_actions)
        if self._universal_explorer_switch is not None:
            self._universal_explorer_switch.set_checked_silent(
                self._draft.universal_explorer_support
            )
        if self._sync_recycle_switch is not None:
            self._sync_recycle_switch.set_checked_silent(self._draft.sync_send_to_recycle_bin)
        if self._sync_checksum_switch is not None:
            self._sync_checksum_switch.set_checked_silent(self._draft.sync_verify_checksum)
        if self._sync_parallel_spin is not None:
            self._sync_parallel_spin.blockSignals(True)
            self._sync_parallel_spin.setValue(max(1, min(16, self._draft.sync_parallel_ops)))
            self._sync_parallel_spin.blockSignals(False)
        if self._sync_exclusions_edit is not None:
            self._sync_exclusions_edit.blockSignals(True)
            self._sync_exclusions_edit.setText(self._draft.sync_default_exclusions)
            self._sync_exclusions_edit.blockSignals(False)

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
        title_lbl.setStyleSheet("font-size: 16pt; font-weight: 600;")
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
            subtitle="Registra QuickShortcut para iniciarse automáticamente al encender tu PC.",
            on_change=self._set_startup_draft,
        )

        # Start Minimized in System Tray Toggle
        self._start_in_tray_switch = self._add_toggle_row(
            body,
            title="Iniciar en la bandeja del sistema (minimizado)",
            subtitle="Al abrir QuickShortcut, inicia en segundo plano directamente en la bandeja del sistema sin mostrar la ventana principal.",
            on_change=self._set_start_in_tray_draft,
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

        # Syncer Preferences Section
        sync_hdr = QLabel("Preferencias de Syncer (sincronización de carpetas)")
        sync_hdr.setWordWrap(True)
        sync_hdr.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        sync_hdr.setStyleSheet("font-size: 11pt; font-weight: 700;")
        body.addWidget(sync_hdr)

        self._sync_recycle_switch = self._add_toggle_row(
            body,
            title="Enviar archivos eliminados en Syncer a la Papelera de reciclaje (Recomendado)",
            subtitle=(
                "Cuando una sincronización elimina o sobrescribe archivos del destino, los mueve a la Papelera "
                "en lugar de borrarlos permanentemente (puedes elegir Versionado dentro de Syncer)."
            ),
            on_change=self._set_sync_recycle_draft,
        )

        self._sync_checksum_switch = self._add_toggle_row(
            body,
            title="Comparar por contenido (SHA-256) por defecto en Syncer",
            subtitle=(
                "Verifica el contenido exacto de cada archivo al abrir Syncer (más lento pero exacto). "
                "Desactivado usa comparación ultrarrápida Win32 por fecha y tamaño."
            ),
            on_change=self._set_sync_checksum_draft,
        )

        # Parallel operations spinbox row
        par_widget = QWidget()
        par_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        par_row = QHBoxLayout(par_widget)
        par_row.setContentsMargins(0, 2, 0, 2)
        par_row.setSpacing(16)

        par_text = QVBoxLayout()
        par_text.setContentsMargins(0, 0, 0, 0)
        par_text.setSpacing(4)
        par_title = QLabel("Operaciones paralelas de Syncer (hilos simultáneos)")
        par_title.setWordWrap(True)
        par_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        par_title.setStyleSheet("font-size: 10pt; font-weight: 600;")
        par_sub = QLabel(
            "Número de archivos copiados o movidos en paralelo por defecto (1 a 16). "
            "Aumenta la velocidad en SSD/NVMe y transferencias entre discos."
        )
        par_sub.setWordWrap(True)
        par_sub.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        par_sub.setStyleSheet(f"color: {p['muted']}; font-size: 9pt; padding-bottom: 2px;")
        self._subtitle_labels.append(par_sub)
        par_text.addWidget(par_title)
        par_text.addWidget(par_sub)
        par_row.addLayout(par_text, 1)

        self._sync_parallel_spin = QSpinBox()
        self._sync_parallel_spin.setRange(1, 16)
        self._sync_parallel_spin.setValue(8)
        self._sync_parallel_spin.setFixedWidth(74)
        self._sync_parallel_spin.valueChanged.connect(self._set_sync_parallel_draft)
        par_row.addWidget(self._sync_parallel_spin, 0, Qt.AlignmentFlag.AlignVCenter)
        body.addWidget(par_widget)

        excl_widget = QWidget()
        excl_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        excl_layout = QVBoxLayout(excl_widget)
        excl_layout.setContentsMargins(0, 2, 0, 2)
        excl_layout.setSpacing(6)
        excl_title = QLabel("Exclusiones globales de Syncer (separadas por ;)")
        excl_title.setWordWrap(True)
        excl_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        excl_title.setStyleSheet("font-size: 10pt; font-weight: 600;")
        excl_sub = QLabel(
            "Patrones omitidos inicialmente al abrir Syncer (soporta sintaxis FreeFileSync: \\carpeta\\, *:, |)."
        )
        excl_sub.setWordWrap(True)
        excl_sub.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        excl_sub.setStyleSheet(f"color: {p['muted']}; font-size: 9pt; padding-bottom: 2px;")
        self._subtitle_labels.append(excl_sub)
        self._sync_exclusions_edit = QLineEdit()
        self._sync_exclusions_edit.setPlaceholderText(
            "Ej. *.tmp; *.bak; Thumbs.db; desktop.ini; .git; __pycache__"
        )
        self._sync_exclusions_edit.textChanged.connect(self._set_sync_exclusions_draft)
        excl_layout.addWidget(excl_title)
        excl_layout.addWidget(excl_sub)
        excl_layout.addWidget(self._sync_exclusions_edit)
        body.addWidget(excl_widget)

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

    def _set_start_in_tray_draft(self, value: bool) -> None:
        self._draft.start_in_tray = value

    def _set_confirm_power_draft(self, value: bool) -> None:
        self._draft.confirm_power_actions = value

    def _set_universal_explorer_draft(self, value: bool) -> None:
        self._draft.universal_explorer_support = value

    def _set_sync_recycle_draft(self, value: bool) -> None:
        self._draft.sync_send_to_recycle_bin = value

    def _set_sync_checksum_draft(self, value: bool) -> None:
        self._draft.sync_verify_checksum = value

    def _set_sync_parallel_draft(self, value: int) -> None:
        self._draft.sync_parallel_ops = max(1, min(16, int(value)))

    def _set_sync_exclusions_draft(self, value: str) -> None:
        self._draft.sync_default_exclusions = value.strip()

    def _handle_export(self) -> None:
        file_path = pick_save_file_dialog(
            self,
            "Exportar configuración de QuickShortcut",
            "quickshortcut_backup.json",
            "Archivo JSON (*.json);;Todos los archivos (*.*)",
            palette=self._palette,
        )
        if not file_path:
            return
        ok, msg = self._on_export_config(file_path)
        if ok:
            show_info_message(self, "Perfil exportado", msg)
        else:
            show_warning_message(self, "Error al exportar", msg)

    def _handle_import(self) -> None:
        file_path = pick_open_file_dialog(
            self,
            "Importar configuración de QuickShortcut",
            "",
            "Archivo JSON (*.json);;Todos los archivos (*.*)",
            palette=self._palette,
        )
        if not file_path:
            return
        ok, msg = self._on_import_config(file_path)
        if ok:
            show_info_message(self, "Perfil importado", msg)
        else:
            show_warning_message(self, "Error al importar", msg)

    def _save_and_return(self) -> None:
        ok, message = self._on_save_settings(self._draft)
        if not ok and message:
            show_warning_message(self, "Aviso de configuración", message)
        self._on_back()


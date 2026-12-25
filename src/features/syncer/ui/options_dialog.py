"""Unified Syncer Configuration dialog (Comparison F6, Sync/Versioning F8, RealTime, Manual F1)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from src.features.syncer.models import (
    CompareMode,
    CustomSyncRules,
    DeletionMode,
    SymlinkMode,
    SyncAction,
    SyncMode,
    SyncOptions,
    VersioningNaming,
)
from src.features.syncer.ui.manual_html import _build_manual_html
from src.ui.components import (
    install_center_on_show,
    pick_directory_dialog,
    show_warning_message,
)
from src.ui.theme import apply_windows_titlebar_theme, build_stylesheet

class _SyncOptionsDialog(QDialog):
    """Unified Syncer Settings modal with internal submenus: Compare, Sync, Real-Time, and Manual."""

    TAB_COMPARE = 0
    TAB_SYNC = 1
    TAB_REALTIME = 2
    TAB_MANUAL = 3

    def __init__(
        self,
        options: SyncOptions,
        palette: dict[str, str],
        is_dark: bool,
        initial_tab: int = 0,
        realtime_idle_sec: int = 5,
        realtime_auto_sync: bool = False,
        realtime_active: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette
        self._result = SyncOptions.from_dict(options.to_dict())
        self._rt_idle_sec = max(1, min(120, int(realtime_idle_sec)))
        self._rt_auto_sync = bool(realtime_auto_sync)

        self.setWindowTitle("Configuración de Syncer")
        self.setModal(True)
        self.resize(820, 560)
        self.setMinimumSize(700, 480)
        p = palette
        nav_qss = f"""
        QListWidget#SyncCfgNav {{
            background-color: {p['sidebar']};
            border: 1px solid {p['border']};
            border-radius: 10px;
            padding: 6px;
            outline: none;
            font-size: 9.5pt;
            font-weight: 600;
        }}
        QListWidget#SyncCfgNav::item {{
            padding: 10px 12px;
            border-radius: 8px;
            margin-bottom: 4px;
            color: {p['fg']};
        }}
        QListWidget#SyncCfgNav::item:selected {{
            background-color: {p['accent']};
            color: #FFFFFF;
        }}
        QListWidget#SyncCfgNav::item:hover:!selected {{
            background-color: {p['hover']};
        }}
        QTextBrowser#SyncManualView {{
            background-color: {p['surface']};
            color: {p['fg']};
            border: 1px solid {p['border']};
            border-radius: 10px;
            padding: 10px 14px;
        }}
        """
        self.setStyleSheet(build_stylesheet(p) + nav_qss)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 14)
        outer.setSpacing(12)

        body_row = QHBoxLayout()
        body_row.setSpacing(14)

        # --- Left Submenu Navigation ---
        self._nav = QListWidget()
        self._nav.setObjectName("SyncCfgNav")
        self._nav.setFixedWidth(200)
        for label in (
            "🔍  Comparación (F6)",
            "🔄  Sincronización (F8)",
            "⚡  Tiempo real",
            "📖  Manual",
        ):
            self._nav.addItem(QListWidgetItem(label))
        body_row.addWidget(self._nav)

        # --- Right Stacked Pages ---
        self._stack = QStackedWidget()

        # Page 0: Comparison (F6)
        cmp_card = QFrame()
        cmp_card.setObjectName("SurfaceCard")
        cl = QVBoxLayout(cmp_card)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(10)

        cmp_hdr = QLabel("Configuración de Comparación (F6)")
        cmp_hdr.setStyleSheet("font-size: 12pt; font-weight: 700;")
        cl.addWidget(cmp_hdr)

        cl.addWidget(QLabel("Variante de comparación:"))
        self._cmp_combo = QComboBox()
        for m in (CompareMode.TIME_AND_SIZE, CompareMode.CONTENT, CompareMode.SIZE_ONLY):
            self._cmp_combo.addItem(m.display_label, m.value)
            if m is self._result.compare_mode:
                self._cmp_combo.setCurrentIndex(self._cmp_combo.count() - 1)
        cl.addWidget(self._cmp_combo)

        tol_row = QHBoxLayout()
        tol_lbl = QLabel("Tolerancia de fecha (segundos):")
        tol_row.addWidget(tol_lbl)
        self._tol_spin = QDoubleSpinBox()
        self._tol_spin.setRange(0.0, 10.0)
        self._tol_spin.setSingleStep(0.5)
        self._tol_spin.setDecimals(1)
        self._tol_spin.setValue(self._result.file_time_tolerance_sec)
        self._tol_spin.setFixedWidth(84)
        self._tol_spin.setToolTip(
            "2.0 s recomendado para compatibilidad con USB FAT32; usa 0.0 s para detección exacta sub-segundo en NTFS"
        )
        tol_row.addWidget(self._tol_spin)
        tol_hint = QLabel("2.0 s (FAT32/USB) · 0.0 s (exacto NTFS)")
        tol_hint.setStyleSheet(f"color: {p['muted']}; font-size: 8.5pt;")
        tol_row.addWidget(tol_hint, 1)
        cl.addLayout(tol_row)

        cl.addWidget(QLabel("Enlaces simbólicos / Junctions:"))
        self._sym_combo = QComboBox()
        for sm in (SymlinkMode.EXCLUDE, SymlinkMode.FOLLOW, SymlinkMode.AS_LINK):
            self._sym_combo.addItem(sm.display_label, sm.value)
            if sm is self._result.symlink_mode:
                self._sym_combo.setCurrentIndex(self._sym_combo.count() - 1)
        cl.addWidget(self._sym_combo)

        shift_row = QHBoxLayout()
        shift_row.addWidget(QLabel("Ignorar desfase horario [hh:mm] (DST / FAT32):"))
        self._shift_edit = QLineEdit(self._result.ignore_time_shifts)
        self._shift_edit.setPlaceholderText("Ej. 1  o  1, 2, 4:30")
        shift_row.addWidget(self._shift_edit, 1)
        cl.addLayout(shift_row)

        perf_row = QHBoxLayout()
        perf_row.addWidget(QLabel("Operaciones paralelas de archivos (hilos):"))
        self._parallel_spin = QSpinBox()
        self._parallel_spin.setRange(1, 16)
        self._parallel_spin.setValue(self._result.parallel_ops)
        self._parallel_spin.setFixedWidth(72)
        perf_row.addWidget(self._parallel_spin)
        perf_row.addStretch()
        cl.addLayout(perf_row)

        self._failsafe_chk = QCheckBox(
            "Copia segura atómica (escribe en temporal oculto y reemplaza al finalizar)"
        )
        self._failsafe_chk.setChecked(self._result.fail_safe_copy)
        cl.addWidget(self._failsafe_chk)

        self._verify_chk = QCheckBox(
            "Verificar integridad tras copiar (SHA-256 post-copia; más lento)"
        )
        self._verify_chk.setChecked(self._result.verify_copied_files)
        cl.addWidget(self._verify_chk)
        cl.addStretch()
        self._stack.addWidget(cmp_card)

        # Page 1: Synchronization & Versioning (F8)
        sync_card = QFrame()
        sync_card.setObjectName("SurfaceCard")
        sl = QVBoxLayout(sync_card)
        sl.setContentsMargins(18, 16, 18, 16)
        sl.setSpacing(10)

        sync_hdr = QLabel("Sincronización y Versionado (F8)")
        sync_hdr.setStyleSheet("font-size: 12pt; font-weight: 700;")
        sl.addWidget(sync_hdr)

        sl.addWidget(QLabel("Variante de sincronización:"))
        self._sync_combo = QComboBox()
        for m in (
            SyncMode.MIRROR,
            SyncMode.UPDATE,
            SyncMode.TWO_WAY,
            SyncMode.MOVE_LEFT_TO_RIGHT,
            SyncMode.CUSTOM,
        ):
            self._sync_combo.addItem(m.display_label, m.value)
            if m is self._result.sync_mode:
                self._sync_combo.setCurrentIndex(self._sync_combo.count() - 1)
        self._sync_combo.currentIndexChanged.connect(self._refresh_visibility)
        sl.addWidget(self._sync_combo)

        self._db_chk = QCheckBox(
            "Usar base de datos de estado en Bidireccional (propaga eliminaciones y detecta conflictos)"
        )
        self._db_chk.setChecked(self._result.use_sync_database)
        sl.addWidget(self._db_chk)

        self._custom_box = QFrame()
        self._custom_box.setObjectName("PathBox")
        cg = QGridLayout(self._custom_box)
        cg.setContentsMargins(10, 8, 10, 8)
        cg.setSpacing(6)
        self._rule_combos: dict[str, QComboBox] = {}
        rule_specs = [
            (
                "left_only",
                "Solo en Ruta A:",
                [SyncAction.COPY_RIGHT, SyncAction.MOVE_RIGHT, SyncAction.DELETE_LEFT, SyncAction.SKIP],
                self._result.custom_rules.left_only,
            ),
            (
                "left_newer",
                "Ruta A más reciente:",
                [SyncAction.UPDATE_RIGHT, SyncAction.UPDATE_LEFT, SyncAction.SKIP],
                self._result.custom_rules.left_newer,
            ),
            (
                "right_newer",
                "Ruta B más reciente:",
                [SyncAction.UPDATE_LEFT, SyncAction.UPDATE_RIGHT, SyncAction.SKIP],
                self._result.custom_rules.right_newer,
            ),
            (
                "right_only",
                "Solo en Ruta B:",
                [SyncAction.DELETE_RIGHT, SyncAction.COPY_LEFT, SyncAction.SKIP],
                self._result.custom_rules.right_only,
            ),
        ]
        for row_i, (key, lbl, choices, current) in enumerate(rule_specs):
            cg.addWidget(QLabel(lbl), row_i, 0)
            cb = QComboBox()
            for act in choices:
                cb.addItem(act.symbol, act.value)
                if act is current:
                    cb.setCurrentIndex(cb.count() - 1)
            self._rule_combos[key] = cb
            cg.addWidget(cb, row_i, 1)
        sl.addWidget(self._custom_box)

        sl.addWidget(QLabel("Manejo de archivos eliminados o sobrescritos:"))
        self._del_combo = QComboBox()
        for dm in (DeletionMode.RECYCLE_BIN, DeletionMode.PERMANENT, DeletionMode.VERSIONING):
            self._del_combo.addItem(dm.display_label, dm.value)
            if dm is self._result.deletion_mode:
                self._del_combo.setCurrentIndex(self._del_combo.count() - 1)
        self._del_combo.currentIndexChanged.connect(self._refresh_visibility)
        sl.addWidget(self._del_combo)

        self._ver_box = QFrame()
        self._ver_box.setObjectName("PathBox")
        vl = QVBoxLayout(self._ver_box)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(6)
        v_row = QHBoxLayout()
        self._ver_dir_edit = QLineEdit(self._result.versioning_folder)
        self._ver_dir_edit.setPlaceholderText(r"Carpeta de revisiones (ej. D:\Revisiones\%Date%)")
        v_row.addWidget(self._ver_dir_edit, 1)
        v_browse = QPushButton("Examinar")
        v_browse.setObjectName("SecondaryBtn")
        v_browse.clicked.connect(self._browse_versioning)
        v_row.addWidget(v_browse)
        vl.addLayout(v_row)

        self._ver_naming_combo = QComboBox()
        for vn in (
            VersioningNaming.TIMESTAMP_FILE,
            VersioningNaming.TIMESTAMP_FOLDER,
            VersioningNaming.REPLACE,
        ):
            self._ver_naming_combo.addItem(vn.display_label, vn.value)
            if vn is self._result.versioning_naming:
                self._ver_naming_combo.setCurrentIndex(self._ver_naming_combo.count() - 1)
        vl.addWidget(self._ver_naming_combo)
        sl.addWidget(self._ver_box)

        modes_note = QLabel(
            "• Modos que usan «🗑 A borrar»: Espejo A → B, Bidireccional A ⇄ B (con base de datos) y Personalizado (si asignas borrar).\n"
            "• Modos que usan «⚠ Conflictos»: Bidireccional A ⇄ B, Personalizado (misma fecha/distinto tamaño) y cualquier modo si choca un archivo contra una carpeta."
        )
        modes_note.setWordWrap(True)
        modes_note.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        modes_note.setStyleSheet(
            f"background-color: {p['surface_alt']}; color: {p['muted']}; "
            f"border: 1px solid {p['border']}; border-radius: 8px; padding: 8px 10px; font-size: 8.5pt;"
        )
        sl.addWidget(modes_note)
        sl.addStretch()
        self._stack.addWidget(sync_card)

        # Page 2: Real-Time Monitoring
        rt_card = QFrame()
        rt_card.setObjectName("SurfaceCard")
        rl = QVBoxLayout(rt_card)
        rl.setContentsMargins(18, 16, 18, 16)
        rl.setSpacing(12)

        rt_hdr = QLabel("⚡ Monitoreo en Tiempo Real (Win32 ReadDirectoryChangesW)")
        rt_hdr.setStyleSheet("font-size: 12pt; font-weight: 700;")
        rl.addWidget(rt_hdr)

        rt_info = QLabel(
            "Cuando activas el botón '⚡ Tiempo real' en la barra superior, Syncer escucha "
            "notificaciones nativas del sistema operativo (sin consumir CPU escaneando en bucle). "
            "Al detectar creaciones, ediciones o borrados, espera el tiempo de inactividad configurado "
            "para asegurar que los archivos terminaron de guardarse y luego re-compara o sincroniza "
            "automáticamente. El monitor se pausa durante la transferencia para evitar bucles."
        )
        rt_info.setWordWrap(True)
        rt_info.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        rt_info.setStyleSheet(f"color: {p['muted']}; font-size: 9pt;")
        rl.addWidget(rt_info)

        idle_row = QHBoxLayout()
        idle_row.addWidget(QLabel("Tiempo de espera tras detectar cambios (segundos):"))
        self._rt_idle_spin = QSpinBox()
        self._rt_idle_spin.setRange(1, 120)
        self._rt_idle_spin.setValue(self._rt_idle_sec)
        self._rt_idle_spin.setFixedWidth(74)
        idle_row.addWidget(self._rt_idle_spin)
        idle_row.addStretch()
        rl.addLayout(idle_row)

        self._rt_auto_chk = QCheckBox(
            "Auto-sincronizar automáticamente al finalizar la espera (sin pedir confirmación)"
        )
        self._rt_auto_chk.setChecked(self._rt_auto_sync)
        rl.addWidget(self._rt_auto_chk)

        state_lbl = QLabel(
            "Estado actual: ⚡ Activo" if realtime_active else "Estado actual: Inactivo (actívalo desde la barra superior)"
        )
        state_lbl.setStyleSheet(
            f"color: {p['status_active'] if realtime_active else p['muted']}; font-weight: 600;"
        )
        rl.addWidget(state_lbl)
        rl.addStretch()
        self._stack.addWidget(rt_card)

        # Page 3: Built-in Explicit Manual
        manual_card = QFrame()
        manual_card.setObjectName("SurfaceCard")
        ml = QVBoxLayout(manual_card)
        ml.setContentsMargins(14, 14, 14, 14)
        ml.setSpacing(8)
        self._manual_view = QTextBrowser()
        self._manual_view.setObjectName("SyncManualView")
        self._manual_view.setOpenExternalLinks(False)
        self._manual_view.setHtml(_build_manual_html(p))
        ml.addWidget(self._manual_view, 1)
        self._stack.addWidget(manual_card)

        body_row.addWidget(self._stack, 1)
        outer.addLayout(body_row, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancelar")
        cancel_btn.setObjectName("SecondaryBtn")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        ok_btn = QPushButton("Aplicar")
        ok_btn.setObjectName("PrimaryBtn")
        ok_btn.setDefault(True)
        ok_btn.clicked.connect(self._save_and_accept)
        btn_row.addWidget(ok_btn)
        outer.addLayout(btn_row)

        self._nav.currentRowChanged.connect(self._stack.setCurrentIndex)
        clamped_tab = max(0, min(self._nav.count() - 1, initial_tab))
        self._nav.setCurrentRow(clamped_tab)
        self._refresh_visibility()
        apply_windows_titlebar_theme(self, is_dark)
        install_center_on_show(self)

    @property
    def result_options(self) -> SyncOptions:
        return self._result

    @property
    def result_realtime_idle_sec(self) -> int:
        return self._rt_idle_sec

    @property
    def result_realtime_auto_sync(self) -> bool:
        return self._rt_auto_sync

    def _refresh_visibility(self) -> None:
        self._custom_box.setVisible(self._sync_combo.currentData() == SyncMode.CUSTOM.value)
        self._db_chk.setVisible(self._sync_combo.currentData() == SyncMode.TWO_WAY.value)
        self._ver_box.setVisible(self._del_combo.currentData() == DeletionMode.VERSIONING.value)

    def _browse_versioning(self) -> None:
        picked = pick_directory_dialog(
            self,
            "Seleccionar carpeta de versionado",
            self._ver_dir_edit.text().strip() or str(Path.home()),
        )
        if picked:
            self._ver_dir_edit.setText(str(Path(picked)))

    def _save_and_accept(self) -> None:
        del_mode = DeletionMode(str(self._del_combo.currentData()))
        ver_dir = self._ver_dir_edit.text().strip()
        if del_mode is DeletionMode.VERSIONING and not ver_dir:
            self._nav.setCurrentRow(self.TAB_SYNC)
            show_warning_message(
                self,
                "Carpeta de versionado requerida",
                "Selecciona una carpeta donde guardar las versiones anteriores.",
            )
            return
        self._rt_idle_sec = int(self._rt_idle_spin.value())
        self._rt_auto_sync = self._rt_auto_chk.isChecked()
        self._result = SyncOptions(
            compare_mode=CompareMode(str(self._cmp_combo.currentData())),
            sync_mode=SyncMode(str(self._sync_combo.currentData())),
            symlink_mode=SymlinkMode(str(self._sym_combo.currentData())),
            ignore_time_shifts=self._shift_edit.text().strip(),
            file_time_tolerance_sec=float(self._tol_spin.value()),
            parallel_ops=int(self._parallel_spin.value()),
            verify_copied_files=self._verify_chk.isChecked(),
            fail_safe_copy=self._failsafe_chk.isChecked(),
            use_sync_database=self._db_chk.isChecked(),
            deletion_mode=del_mode,
            versioning_folder=ver_dir,
            versioning_naming=VersioningNaming(str(self._ver_naming_combo.currentData())),
            custom_rules=CustomSyncRules(
                left_only=SyncAction(str(self._rule_combos["left_only"].currentData())),
                left_newer=SyncAction(str(self._rule_combos["left_newer"].currentData())),
                right_newer=SyncAction(str(self._rule_combos["right_newer"].currentData())),
                right_only=SyncAction(str(self._rule_combos["right_only"].currentData())),
            ),
        )
        self.accept()


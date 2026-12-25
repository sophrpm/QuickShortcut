"""Main SyncerWindow orchestrating folder pairs, virtualized diff table, watcher, and sync workers."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src import __version__
from src.config.models import AppSettings
from src.features.copiar.ui import FileInUseDialog
from src.features.syncer import (
    CompareMode,
    DeletionMode,
    FolderPair,
    RealTimeDirectoryWatcher,
    SyncAction,
    SyncComparisonResult,
    SyncExecutionReport,
    SyncFilter,
    SyncItem,
    SyncMode,
    SyncOptions,
    SyncProfile,
    SyncProfileStorage,
    SyncProgress,
    compare_folder_pairs,
    delete_sync_items_now,
    execute_sync,
    replan_comparison_items,
)
from src.features.syncer.ui.options_dialog import _SyncOptionsDialog
from src.features.syncer.ui.table_model import SyncTableModel
from src.features.syncer.ui.widgets import _DragCheckTableView, _FolderPairRow
from src.shared.io_engine import FileLockAction, FileLockInfo, format_bytes, format_speed
from src.ui import resolve_asset_path
from src.ui.components import (
    ask_question_message,
    install_center_on_show,
    show_info_message,
    show_warning_message,
)
from src.ui.theme import apply_windows_titlebar_theme, build_stylesheet, create_vector_icon

class _SyncWorkerSignals(QObject):
    """Thread-safe Qt signal bridge for batched incremental compare, sync, and watcher events."""

    progress = Signal(object)
    batch_ready = Signal(object)
    compare_finished = Signal(object)
    sync_finished = Signal(object)
    file_lock_requested = Signal(object, object)
    watch_change = Signal(str)
    watch_idle_trigger = Signal(str)


class SyncerWindow(QMainWindow):
    """High-performance virtualized Syncer window opened by QuickShortcut's Syncer hotkey."""

    _CATEGORY_SPECS = (
        (
            "equal",
            "= Iguales",
            "Filtro de vista: mostrar u ocultar archivos idénticos en Ruta A y Ruta B",
        ),
        (
            "create",
            "A → B",
            "Filtro de vista: mostrar u ocultar archivos nuevos por copiar de Ruta A hacia Ruta B",
        ),
        (
            "update",
            "⇒ Act./Mover",
            "Filtro de vista: mostrar u ocultar archivos por actualizar o mover de Ruta A hacia Ruta B",
        ),
        (
            "left",
            "B → A",
            "Filtro de vista: mostrar u ocultar archivos por copiar/actualizar de Ruta B hacia Ruta A",
        ),
        (
            "delete",
            "A borrar",
            (
                "Filtro de vista: archivos marcados para eliminarse al sincronizar.\n"
                "Modos que lo usan: Espejo (A → B), Bidireccional (A ⇄ B con base de datos) "
                "y Personalizado (si configuras borrar).\n"
                "Hacer clic aquí NO borra archivos; usa la tecla Delete o clic derecho para eliminar."
            ),
        ),
        (
            "conflict",
            "Conflictos",
            (
                "Filtro de vista: conflictos que requieren tu decisión manual.\n"
                "Modos que lo usan: Bidireccional (A ⇄ B), Personalizado (misma fecha/distinto tamaño) "
                "y cualquier modo ante colisión archivo vs carpeta."
            ),
        ),
    )

    def __init__(
        self,
        palette: dict[str, str],
        is_dark: bool,
        settings: AppSettings,
        on_sync_completed: Callable[[str, bool], None] | None = None,
        profile_storage: SyncProfileStorage | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette
        self._is_dark = is_dark
        self._settings = settings
        self._on_sync_completed = on_sync_completed
        self._profile_storage = profile_storage or SyncProfileStorage()
        self._profiles: list[SyncProfile] = self._profile_storage.load()

        self._options = SyncOptions(
            compare_mode=(
                CompareMode.CONTENT if settings.sync_verify_checksum else CompareMode.TIME_AND_SIZE
            ),
            sync_mode=SyncMode.MIRROR,
            parallel_ops=settings.sync_parallel_ops,
            deletion_mode=(
                DeletionMode.RECYCLE_BIN
                if settings.sync_send_to_recycle_bin
                else DeletionMode.PERMANENT
            ),
        )
        self._realtime_idle_sec = 5
        self._realtime_auto_sync = False

        self._pair_rows: list[_FolderPairRow] = []
        self._comparison: SyncComparisonResult | None = None
        self._selected_overview_folder: str | None = None
        self._busy = False
        self._cancel_event: threading.Event | None = None
        self._watcher: RealTimeDirectoryWatcher | None = None
        self._batch_predicate: Callable[[SyncItem], bool] | None = None

        self._category_filters: dict[str, bool] = {
            key: True for key, _lbl, _tip in self._CATEGORY_SPECS
        }
        self._category_btns: dict[str, QPushButton] = {}

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self._apply_table_filter)

        self._signals = _SyncWorkerSignals()
        self._lock_prompt_mutex = threading.Lock()
        self._signals.progress.connect(self._on_worker_progress, Qt.ConnectionType.QueuedConnection)
        self._signals.batch_ready.connect(self._on_batch_ready, Qt.ConnectionType.QueuedConnection)
        self._signals.compare_finished.connect(
            self._on_compare_finished, Qt.ConnectionType.QueuedConnection
        )
        self._signals.sync_finished.connect(
            self._on_sync_finished, Qt.ConnectionType.QueuedConnection
        )
        self._signals.file_lock_requested.connect(
            self._prompt_file_lock_on_ui_thread, Qt.ConnectionType.QueuedConnection
        )
        self._signals.watch_change.connect(self._on_watch_change, Qt.ConnectionType.QueuedConnection)
        self._signals.watch_idle_trigger.connect(
            self._on_watch_idle_trigger, Qt.ConnectionType.QueuedConnection
        )

        self._model = SyncTableModel(palette, is_dark, self)
        self._model.selection_changed.connect(self._update_stats_bar)

        self.setWindowTitle(f"Syncer — QuickShortcut v{__version__}")
        self.resize(1300, 790)
        self.setMinimumSize(1020, 620)
        icon_path = resolve_asset_path("assets/icon.ico")
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self._build_ui()
        self._register_shortcuts()
        self.apply_theme(palette, is_dark)
        install_center_on_show(self, once=True)
        self._refresh_profiles_list()
        self._add_pair_row("", "")

    def update_preferences(self, settings: AppSettings) -> None:
        """Apply updated global Syncer preferences without wiping active user paths."""
        self._settings = settings
        self._options.parallel_ops = settings.sync_parallel_ops
        if self._options.deletion_mode is not DeletionMode.VERSIONING:
            self._options.deletion_mode = (
                DeletionMode.RECYCLE_BIN
                if settings.sync_send_to_recycle_bin
                else DeletionMode.PERMANENT
            )

    def apply_theme(self, palette: dict[str, str], is_dark: bool) -> None:
        """Keep Syncer synchronized with QuickShortcut's active Light/Dark blue palette."""
        self._palette = palette
        self._is_dark = is_dark
        p = palette
        view_qss = f"""
        QTableView, QTreeWidget, QListWidget {{
            background-color: {p['surface']};
            color: {p['fg']};
            border: 1px solid {p['border']};
            border-radius: 10px;
            alternate-background-color: {p['card_inactive']};
            gridline-color: {p['border']};
            selection-background-color: {p['accent_soft']};
            selection-color: {p['fg']};
            font-size: 9pt;
        }}
        QHeaderView::section {{
            background-color: {p['surface_alt']};
            color: {p['muted']};
            border: none;
            border-bottom: 1px solid {p['border']};
            padding: 6px 8px;
            font-weight: 700;
            font-size: 8.5pt;
        }}
        QProgressBar {{
            background-color: {p['surface_alt']};
            border: 1px solid {p['border']};
            border-radius: 7px;
            height: 12px;
            text-align: center;
            color: {p['fg']};
            font-size: 8pt;
        }}
        QProgressBar::chunk {{
            background-color: {p['accent']};
            border-radius: 6px;
        }}
        """
        self.setStyleSheet(build_stylesheet(p) + view_qss)
        apply_windows_titlebar_theme(self, is_dark)
        self._brand_icon.setPixmap(create_vector_icon("sync", p["accent"], 20).pixmap(20, 20))
        self._compare_btn.setIcon(create_vector_icon("search", "#FFFFFF", 16))
        self._sync_btn.setIcon(create_vector_icon("sync", "#FFFFFF", 16))
        self._config_btn.setIcon(create_vector_icon("settings", p["fg"], 16))
        self._model.set_theme(p, is_dark)

    def _register_shortcuts(self) -> None:
        QShortcut(QKeySequence("F1"), self).activated.connect(
            lambda: self._open_options_dialog(_SyncOptionsDialog.TAB_MANUAL)
        )
        QShortcut(QKeySequence("F5"), self).activated.connect(self._start_compare)
        QShortcut(QKeySequence("F6"), self).activated.connect(
            lambda: self._open_options_dialog(_SyncOptionsDialog.TAB_COMPARE)
        )
        QShortcut(QKeySequence("F7"), self).activated.connect(self._filter_toggle_btn.toggle)
        QShortcut(QKeySequence("F8"), self).activated.connect(
            lambda: self._open_options_dialog(_SyncOptionsDialog.TAB_SYNC)
        )
        QShortcut(QKeySequence("F9"), self).activated.connect(self._start_sync)
        QShortcut(QKeySequence("Alt+Right"), self).activated.connect(
            lambda: self._set_selected_direction(SyncAction.UPDATE_RIGHT)
        )
        QShortcut(QKeySequence("Alt+Left"), self).activated.connect(
            lambda: self._set_selected_direction(SyncAction.UPDATE_LEFT)
        )
        QShortcut(QKeySequence("Alt+Down"), self).activated.connect(
            lambda: self._set_selected_direction(SyncAction.SKIP)
        )
        space_sc = QShortcut(QKeySequence("Space"), self._table)
        space_sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        space_sc.activated.connect(self._toggle_selected_rows)

        del_sc = QShortcut(QKeySequence(Qt.Key.Key_Delete), self._table)
        del_sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        del_sc.activated.connect(self._on_delete_key_pressed)

    def _build_ui(self) -> None:
        p = self._palette
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        # --- Clean Unified Top Toolbar (Single Settings Button with Submenus inside) ---
        top_card = QFrame()
        top_card.setObjectName("SurfaceCard")
        top_row = QHBoxLayout(top_card)
        top_row.setContentsMargins(14, 10, 14, 10)
        top_row.setSpacing(8)

        self._brand_icon = QLabel()
        self._brand_icon.setFixedSize(22, 22)
        top_row.addWidget(self._brand_icon)

        brand_lbl = QLabel("Syncer")
        brand_lbl.setStyleSheet("font-size: 13pt; font-weight: 800;")
        top_row.addWidget(brand_lbl)
        top_row.addSpacing(6)

        self._compare_btn = QPushButton("  Comparar (F5)")
        self._compare_btn.setObjectName("PrimaryBtn")
        self._compare_btn.setFixedHeight(38)
        self._compare_btn.setMinimumWidth(145)
        self._compare_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._compare_btn.setIconSize(QSize(16, 16))
        self._compare_btn.clicked.connect(self._start_compare)
        top_row.addWidget(self._compare_btn)

        self._compare_mode_combo = QComboBox()
        self._compare_mode_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._compare_mode_combo.setToolTip("Modo de comparación rápida (F6 para ajustes avanzados)")
        for mode in (CompareMode.TIME_AND_SIZE, CompareMode.SIZE_ONLY, CompareMode.CONTENT):
            self._compare_mode_combo.addItem(mode.display_label, mode.value)
        if self._options.compare_mode is CompareMode.CONTENT:
            self._compare_mode_combo.setCurrentIndex(2)
        self._compare_mode_combo.currentIndexChanged.connect(self._on_compare_combo_changed)
        top_row.addWidget(self._compare_mode_combo)

        self._filter_toggle_btn = QPushButton("Filtros (F7) ▾")
        self._filter_toggle_btn.setObjectName("TabPill")
        self._filter_toggle_btn.setFixedHeight(38)
        self._filter_toggle_btn.setCheckable(True)
        self._filter_toggle_btn.setChecked(True)
        self._filter_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._filter_toggle_btn.toggled.connect(self._toggle_filter_bar)
        top_row.addWidget(self._filter_toggle_btn)

        top_row.addStretch(1)

        # Single unified Settings button (Comparación, Sincronización, Tiempo real y Manual)
        self._config_btn = QPushButton("  Configuración")
        self._config_btn.setObjectName("SecondaryBtn")
        self._config_btn.setFixedHeight(38)
        self._config_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._config_btn.setIconSize(QSize(16, 16))
        self._config_btn.setToolTip(
            "Configuración unificada: Comparación (F6), Sincronización (F8), Tiempo real y Manual (F1)"
        )
        self._config_btn.clicked.connect(
            lambda: self._open_options_dialog(_SyncOptionsDialog.TAB_COMPARE)
        )
        top_row.addWidget(self._config_btn)

        # RealTimeSync toggle (native Win32 ReadDirectoryChangesW)
        self._realtime_btn = QPushButton("⚡ Tiempo real")
        self._realtime_btn.setObjectName("TabPill")
        self._realtime_btn.setFixedHeight(38)
        self._realtime_btn.setCheckable(True)
        self._realtime_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._realtime_btn.toggled.connect(self._toggle_realtime_watch)
        self._refresh_realtime_tooltip()
        top_row.addWidget(self._realtime_btn)

        self._sync_mode_combo = QComboBox()
        self._sync_mode_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sync_mode_combo.setToolTip(
            "Variante de sincronización (cambia las acciones al instante en memoria)"
        )
        for mode in (
            SyncMode.MIRROR,
            SyncMode.UPDATE,
            SyncMode.TWO_WAY,
            SyncMode.MOVE_LEFT_TO_RIGHT,
            SyncMode.CUSTOM,
        ):
            self._sync_mode_combo.addItem(mode.short_label, mode.value)
        self._sync_mode_combo.currentIndexChanged.connect(self._on_sync_combo_changed)
        top_row.addWidget(self._sync_mode_combo)

        self._sync_btn = QPushButton("  Sincronizar (F9)")
        self._sync_btn.setObjectName("PrimaryBtn")
        self._sync_btn.setFixedHeight(38)
        self._sync_btn.setMinimumWidth(152)
        self._sync_btn.setEnabled(False)
        self._sync_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sync_btn.setIconSize(QSize(16, 16))
        self._sync_btn.clicked.connect(self._start_sync)
        top_row.addWidget(self._sync_btn)

        root.addWidget(top_card)

        # --- Collapsible File Filters Bar (F7) ---
        self._filter_card = QFrame()
        self._filter_card.setObjectName("SurfaceCard")
        fl_layout = QVBoxLayout(self._filter_card)
        fl_layout.setContentsMargins(14, 10, 14, 10)
        fl_layout.setSpacing(8)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        row1.addWidget(QLabel("Incluir:"))
        self._include_edit = QLineEdit("*")
        self._include_edit.setPlaceholderText("Ej. * | *.pdf | *: (solo archivos)")
        self._include_edit.setToolTip(
            "Sintaxis FreeFileSync: separa con | o ;  |  \\Carpeta\\ solo carpetas  |  *: solo archivos"
        )
        row1.addWidget(self._include_edit, 1)

        row1.addWidget(QLabel("Excluir:"))
        self._exclude_edit = QLineEdit(self._settings.sync_default_exclusions)
        self._exclude_edit.setPlaceholderText(r"Ej. *.tmp | \SubCarpeta\ | *\thumbs.db")
        row1.addWidget(self._exclude_edit, 2)
        fl_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        row2.addWidget(QLabel("Mín (KB):"))
        self._min_kb_edit = QLineEdit()
        self._min_kb_edit.setFixedWidth(74)
        self._min_kb_edit.setPlaceholderText("0")
        row2.addWidget(self._min_kb_edit)

        row2.addWidget(QLabel("Máx (KB):"))
        self._max_kb_edit = QLineEdit()
        self._max_kb_edit.setFixedWidth(74)
        self._max_kb_edit.setPlaceholderText("∞")
        row2.addWidget(self._max_kb_edit)

        row2.addWidget(QLabel("Fecha:"))
        self._age_combo = QComboBox()
        for label, days in (
            ("Cualquier fecha", None),
            ("Últimas 24 h", 1),
            ("Últimos 7 días", 7),
            ("Últimos 30 días", 30),
            ("Último año", 365),
        ):
            self._age_combo.addItem(label, days)
        row2.addWidget(self._age_combo)

        row2.addWidget(QLabel("Buscar:"))
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Filtrado instantáneo en la tabla por nombre o ruta...")
        self._search_edit.textChanged.connect(lambda _t: self._search_timer.start())
        row2.addWidget(self._search_edit, 1)

        clear_flt_btn = QPushButton("Limpiar")
        clear_flt_btn.setObjectName("SecondaryBtn")
        clear_flt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_flt_btn.clicked.connect(self._reset_filters)
        row2.addWidget(clear_flt_btn)
        fl_layout.addLayout(row2)

        root.addWidget(self._filter_card)

        # --- Main Splitter: Left (Profiles + Overview) | Right (Pairs + Virtualized QTableView) ---
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        left_split = QSplitter(Qt.Orientation.Vertical)
        left_split.setChildrenCollapsible(False)

        # Saved Profiles card (empty by default — no built-in defaults)
        prof_card = QFrame()
        prof_card.setObjectName("SurfaceCard")
        prof_layout = QVBoxLayout(prof_card)
        prof_layout.setContentsMargins(12, 10, 12, 10)
        prof_layout.setSpacing(6)

        prof_title = QLabel("Perfiles guardados (doble clic compara)")
        prof_title.setStyleSheet("font-size: 9pt; font-weight: 700;")
        prof_layout.addWidget(prof_title)

        prof_btns = QHBoxLayout()
        prof_btns.setSpacing(6)
        new_prof_btn = QPushButton("Nuevo")
        new_prof_btn.setObjectName("SecondaryBtn")
        new_prof_btn.clicked.connect(self._reset_session)
        prof_btns.addWidget(new_prof_btn)

        save_prof_btn = QPushButton("Guardar")
        save_prof_btn.setObjectName("SecondaryBtn")
        save_prof_btn.clicked.connect(self._save_profile)
        prof_btns.addWidget(save_prof_btn)

        del_prof_btn = QPushButton("Borrar")
        del_prof_btn.setObjectName("SecondaryBtn")
        del_prof_btn.clicked.connect(self._delete_profile)
        prof_btns.addWidget(del_prof_btn)
        prof_layout.addLayout(prof_btns)

        self._profiles_list = QListWidget()
        self._profiles_list.itemClicked.connect(self._load_selected_profile)
        self._profiles_list.itemDoubleClicked.connect(self._load_and_compare_profile)
        prof_layout.addWidget(self._profiles_list, 1)
        left_split.addWidget(prof_card)

        # Overview tree card
        ov_card = QFrame()
        ov_card.setObjectName("SurfaceCard")
        ov_layout = QVBoxLayout(ov_card)
        ov_layout.setContentsMargins(12, 10, 12, 10)
        ov_layout.setSpacing(6)

        ov_title = QLabel("Resumen de carpetas (Overview)")
        ov_title.setStyleSheet("font-size: 9pt; font-weight: 700;")
        ov_layout.addWidget(ov_title)

        self._overview_tree = QTreeWidget()
        self._overview_tree.setHeaderLabels(["Carpeta", "%", "Elem.", "Tamaño"])
        self._overview_tree.setRootIsDecorated(False)
        self._overview_tree.setAlternatingRowColors(True)
        self._overview_tree.setUniformRowHeights(True)
        self._overview_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._overview_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self._overview_tree.setColumnWidth(1, 42)
        self._overview_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self._overview_tree.setColumnWidth(2, 56)
        self._overview_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self._overview_tree.setColumnWidth(3, 72)
        self._overview_tree.itemClicked.connect(self._on_overview_clicked)
        ov_layout.addWidget(self._overview_tree, 1)
        left_split.addWidget(ov_card)
        left_split.setSizes([185, 375])
        splitter.addWidget(left_split)

        # Right column
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(6, 0, 0, 0)
        right_layout.setSpacing(10)

        # Folder Pairs Card
        pairs_card = QFrame()
        pairs_card.setObjectName("SurfaceCard")
        pc_layout = QVBoxLayout(pairs_card)
        pc_layout.setContentsMargins(14, 10, 14, 10)
        pc_layout.setSpacing(8)

        pairs_hdr = QHBoxLayout()
        pairs_title = QLabel("Pares de carpetas (arrastra carpetas, discos distintos, macros o [Etiqueta])")
        pairs_title.setStyleSheet("font-size: 9.2pt; font-weight: 700;")
        pairs_hdr.addWidget(pairs_title)
        pairs_hdr.addStretch()

        add_pair_btn = QPushButton("+ Agregar par")
        add_pair_btn.setObjectName("SecondaryBtn")
        add_pair_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_pair_btn.clicked.connect(lambda: self._add_pair_row("", ""))
        pairs_hdr.addWidget(add_pair_btn)
        pc_layout.addLayout(pairs_hdr)

        pairs_scroll = QScrollArea()
        pairs_scroll.setWidgetResizable(True)
        pairs_scroll.setFrameShape(QFrame.Shape.NoFrame)
        pairs_scroll.setMaximumHeight(118)
        self._pairs_host = QWidget()
        self._pairs_layout = QVBoxLayout(self._pairs_host)
        self._pairs_layout.setContentsMargins(0, 0, 0, 0)
        self._pairs_layout.setSpacing(6)
        pairs_scroll.setWidget(self._pairs_host)
        pc_layout.addWidget(pairs_scroll)
        right_layout.addWidget(pairs_card)

        # Virtualized QTableView Card
        table_card = QFrame()
        table_card.setObjectName("SurfaceCard")
        tc_layout = QVBoxLayout(table_card)
        tc_layout.setContentsMargins(12, 10, 12, 10)
        tc_layout.setSpacing(6)

        grid_hdr = QHBoxLayout()
        self._grid_summary_lbl = QLabel(
            "Elige Ruta A y Ruta B y presiona 'Comparar (F5)' · Por defecto sin marcar · Arrastra para marcar · Supr/Delete borra de A y B."
        )
        self._grid_summary_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 8.8pt;")
        grid_hdr.addWidget(self._grid_summary_lbl, 1)

        sel_all_btn = QPushButton("Marcar todos")
        sel_all_btn.setObjectName("SecondaryBtn")
        sel_all_btn.clicked.connect(lambda: self._model.set_all_visible_checked(True))
        grid_hdr.addWidget(sel_all_btn)

        sel_none_btn = QPushButton("Desmarcar")
        sel_none_btn.setObjectName("SecondaryBtn")
        sel_none_btn.clicked.connect(lambda: self._model.set_all_visible_checked(False))
        grid_hdr.addWidget(sel_none_btn)
        tc_layout.addLayout(grid_hdr)

        self._table = _DragCheckTableView()
        self._table.setModel(self._model)
        self._table.drag_mark_rows.connect(self._model.set_rows_checked)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setWordWrap(False)
        self._table.setIconSize(QSize(16, 16))
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._show_table_context_menu)
        self._table.clicked.connect(self._on_table_clicked)
        self._table.doubleClicked.connect(self._on_table_double_clicked)

        v_hdr = self._table.verticalHeader()
        v_hdr.setVisible(False)
        v_hdr.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        v_hdr.setDefaultSectionSize(26)

        h_hdr = self._table.horizontalHeader()
        h_hdr.setSectionResizeMode(SyncTableModel.COL_CHECK, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(SyncTableModel.COL_CHECK, 32)
        h_hdr.setSectionResizeMode(SyncTableModel.COL_LEFT_PATH, QHeaderView.ResizeMode.Stretch)
        h_hdr.setSectionResizeMode(SyncTableModel.COL_LEFT_SIZE, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(SyncTableModel.COL_LEFT_SIZE, 72)
        h_hdr.setSectionResizeMode(SyncTableModel.COL_LEFT_DATE, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(SyncTableModel.COL_LEFT_DATE, 106)
        h_hdr.setSectionResizeMode(SyncTableModel.COL_ACTION, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(SyncTableModel.COL_ACTION, 126)
        h_hdr.setSectionResizeMode(SyncTableModel.COL_RIGHT_PATH, QHeaderView.ResizeMode.Stretch)
        h_hdr.setSectionResizeMode(SyncTableModel.COL_RIGHT_SIZE, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(SyncTableModel.COL_RIGHT_SIZE, 72)
        h_hdr.setSectionResizeMode(SyncTableModel.COL_RIGHT_DATE, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(SyncTableModel.COL_RIGHT_DATE, 106)
        tc_layout.addWidget(self._table, 1)
        right_layout.addWidget(table_card, 1)

        # Collapsible Progress Strip
        self._progress_card = QFrame()
        self._progress_card.setObjectName("SurfaceCard")
        self._progress_card.setVisible(False)
        pr_row = QHBoxLayout(self._progress_card)
        pr_row.setContentsMargins(14, 8, 14, 8)
        pr_row.setSpacing(10)

        self._progress_lbl = QLabel("Preparando...")
        pr_row.addWidget(self._progress_lbl, 1)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setFixedWidth(240)
        pr_row.addWidget(self._progress_bar)

        self._cancel_btn = QPushButton("Cancelar")
        self._cancel_btn.setObjectName("SecondaryBtn")
        self._cancel_btn.clicked.connect(self._cancel_operation)
        pr_row.addWidget(self._cancel_btn)
        right_layout.addWidget(self._progress_card)

        splitter.addWidget(right_panel)
        splitter.setSizes([275, 985])
        root.addWidget(splitter, 1)

        # --- Bottom Status & Explicit View-Filter Bar (with live counts) ---
        bottom_card = QFrame()
        bottom_card.setObjectName("SurfaceCard")
        bot_outer = QVBoxLayout(bottom_card)
        bot_outer.setContentsMargins(14, 7, 14, 7)
        bot_outer.setSpacing(6)

        bot_top = QHBoxLayout()
        bot_top.setSpacing(6)

        vista_lbl = QLabel("Vista:")
        vista_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 8.5pt; font-weight: 700;")
        vista_lbl.setToolTip(
            "Filtros de vista: muestran u ocultan filas en la tabla sin modificar ni borrar archivos"
        )
        bot_top.addWidget(vista_lbl)

        for key, label, tip in self._CATEGORY_SPECS:
            btn = QPushButton(f"{label} (0)")
            btn.setObjectName("QuickFilterBtn")
            btn.setCheckable(True)
            btn.setChecked(True)
            btn.setProperty("active", "true")
            btn.setToolTip(tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.toggled.connect(lambda checked, k=key, b=btn: self._on_category_toggled(k, checked, b))
            bot_top.addWidget(btn)
            self._category_btns[key] = btn

        bot_top.addStretch(1)

        self._action_stats_lbl = QLabel("Por procesar: 0 elementos (0 B)")
        self._action_stats_lbl.setStyleSheet("font-size: 8.5pt; font-weight: 700;")
        bot_top.addWidget(self._action_stats_lbl)
        bot_outer.addLayout(bot_top)

        bot_sub = QHBoxLayout()
        bot_sub.setSpacing(12)
        self._left_stats_lbl = QLabel("Ruta A: 0 carpetas · 0 archivos")
        self._left_stats_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 8.3pt; font-weight: 600;")
        bot_sub.addWidget(self._left_stats_lbl)
        bot_sub.addStretch(1)
        self._right_stats_lbl = QLabel("Ruta B: 0 carpetas · 0 archivos")
        self._right_stats_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 8.3pt; font-weight: 600;")
        bot_sub.addWidget(self._right_stats_lbl)
        bot_outer.addLayout(bot_sub)

        root.addWidget(bottom_card)

    def _refresh_realtime_tooltip(self) -> None:
        mode_desc = (
            "auto-sincronizará" if self._realtime_auto_sync else "re-comparará automáticamente"
        )
        self._realtime_btn.setToolTip(
            f"Monitorea cambios con Win32 ReadDirectoryChangesW (sin sondeo CPU).\n"
            f"Tras {self._realtime_idle_sec} s sin cambios {mode_desc}.\n"
            "Ajusta estos parámetros en Configuración → Tiempo real."
        )

    def _on_compare_combo_changed(self) -> None:
        self._options.compare_mode = CompareMode(str(self._compare_mode_combo.currentData()))

    def _on_sync_combo_changed(self) -> None:
        self._options.sync_mode = SyncMode(str(self._sync_mode_combo.currentData()))
        self._replan_current_items_in_memory()

    def _replan_current_items_in_memory(self) -> None:
        """Instantly re-compute SyncItem actions in memory without re-scanning disk."""
        if self._busy or self._comparison is None or not self._model.all_items:
            return
        replan_comparison_items(self._model.all_items, self._options)
        self._apply_table_filter()

    def _open_options_dialog(self, tab_idx: int) -> None:
        prev_cmp = (
            self._options.compare_mode,
            self._options.symlink_mode,
            self._options.ignore_time_shifts,
            self._options.file_time_tolerance_sec,
        )
        dlg = _SyncOptionsDialog(
            options=self._options,
            palette=self._palette,
            is_dark=self._is_dark,
            initial_tab=tab_idx,
            realtime_idle_sec=self._realtime_idle_sec,
            realtime_auto_sync=self._realtime_auto_sync,
            realtime_active=self._watcher is not None,
            parent=self,
        )
        if dlg.exec() == int(QDialog.DialogCode.Accepted):
            self._options = dlg.result_options
            self._realtime_idle_sec = dlg.result_realtime_idle_sec
            self._realtime_auto_sync = dlg.result_realtime_auto_sync
            self._sync_combos_from_options()
            self._refresh_realtime_tooltip()
            # Restart active watcher with updated idle delay if running
            if self._watcher is not None:
                self._stop_realtime_watch()
                self._realtime_btn.setChecked(True)
            new_cmp = (
                self._options.compare_mode,
                self._options.symlink_mode,
                self._options.ignore_time_shifts,
                self._options.file_time_tolerance_sec,
            )
            if self._comparison is not None:
                if new_cmp == prev_cmp:
                    self._replan_current_items_in_memory()
                else:
                    self._replan_current_items_in_memory()

    def _sync_combos_from_options(self) -> None:
        self._compare_mode_combo.blockSignals(True)
        for i in range(self._compare_mode_combo.count()):
            if self._compare_mode_combo.itemData(i) == self._options.compare_mode.value:
                self._compare_mode_combo.setCurrentIndex(i)
                break
        self._compare_mode_combo.blockSignals(False)

        self._sync_mode_combo.blockSignals(True)
        for i in range(self._sync_mode_combo.count()):
            if self._sync_mode_combo.itemData(i) == self._options.sync_mode.value:
                self._sync_mode_combo.setCurrentIndex(i)
                break
        self._sync_mode_combo.blockSignals(False)

    def _toggle_filter_bar(self, checked: bool) -> None:
        self._filter_card.setVisible(checked)
        self._filter_toggle_btn.setText("Filtros (F7) ▾" if checked else "Filtros (F7) ▸")
        self._filter_toggle_btn.setProperty("active", "true" if checked else "false")
        self._filter_toggle_btn.style().unpolish(self._filter_toggle_btn)
        self._filter_toggle_btn.style().polish(self._filter_toggle_btn)

    def _add_pair_row(self, left: str = "", right: str = "") -> None:
        row = _FolderPairRow(left=left, right=right, removable=len(self._pair_rows) > 0)
        row.remove_requested.connect(self._remove_pair_row)
        self._pair_rows.append(row)
        self._pairs_layout.addWidget(row)
        self._refresh_pair_removability()

    def _remove_pair_row(self, row: _FolderPairRow) -> None:
        if len(self._pair_rows) <= 1:
            return
        self._pair_rows.remove(row)
        self._pairs_layout.removeWidget(row)
        row.deleteLater()
        self._refresh_pair_removability()

    def _refresh_pair_removability(self) -> None:
        can_remove = len(self._pair_rows) > 1
        for row in self._pair_rows:
            row.set_removable(can_remove)

    def _current_filter(self) -> SyncFilter:
        def _parse_int(txt: str) -> int | None:
            cleaned = txt.strip()
            if not cleaned:
                return None
            try:
                val = int(cleaned)
                return val if val >= 0 else None
            except ValueError:
                return None

        return SyncFilter(
            include_patterns=self._include_edit.text().strip() or "*",
            exclude_patterns=self._exclude_edit.text().strip(),
            min_size_kb=_parse_int(self._min_kb_edit.text()),
            max_size_kb=_parse_int(self._max_kb_edit.text()),
            modified_within_days=self._age_combo.currentData(),
        )

    def _reset_filters(self) -> None:
        self._include_edit.setText("*")
        self._exclude_edit.setText(self._settings.sync_default_exclusions)
        self._min_kb_edit.clear()
        self._max_kb_edit.clear()
        self._age_combo.setCurrentIndex(0)
        self._search_edit.clear()

    def _reset_session(self) -> None:
        if self._busy:
            return
        self._stop_realtime_watch()
        while len(self._pair_rows) > 1:
            self._remove_pair_row(self._pair_rows[-1])
        self._pair_rows[0].left_edit.clear()
        self._pair_rows[0].right_edit.clear()
        self._comparison = None
        self._selected_overview_folder = None
        self._overview_tree.clear()
        self._model.clear()
        self._sync_btn.setEnabled(False)
        self._reset_filters()
        self._profiles_list.clearSelection()
        self._update_stats_bar()

    def _refresh_profiles_list(self) -> None:
        self._profiles_list.clear()
        for prof in self._profiles:
            item = QListWidgetItem(prof.name)
            item.setData(Qt.ItemDataRole.UserRole, prof.name)
            self._profiles_list.addItem(item)

    def _save_profile(self) -> None:
        current_item = self._profiles_list.currentItem()
        default_name = (
            str(current_item.data(Qt.ItemDataRole.UserRole)) if current_item is not None else ""
        )
        dlg = QInputDialog(self)
        dlg.setWindowTitle("Guardar perfil de Syncer")
        dlg.setLabelText("Nombre del perfil:")
        dlg.setTextValue(default_name)
        dlg.setOkButtonText("Guardar")
        dlg.setCancelButtonText("Cancelar")
        dlg.setStyleSheet(build_stylesheet(self._palette))
        apply_windows_titlebar_theme(dlg, self._is_dark)
        install_center_on_show(dlg)
        ok = dlg.exec() == int(QDialog.DialogCode.Accepted)
        name = dlg.textValue().strip()
        if not ok or not name:
            return
        profile = SyncProfile(
            name=name,
            pairs=[r.to_folder_pair() for r in self._pair_rows],
            options=SyncOptions.from_dict(self._options.to_dict()),
            sync_filter=self._current_filter(),
        )
        self._profiles = [p for p in self._profiles if p.name.lower() != name.lower()]
        self._profiles.append(profile)
        self._profile_storage.save(self._profiles)
        self._refresh_profiles_list()

    def _delete_profile(self) -> None:
        current_item = self._profiles_list.currentItem()
        if current_item is None:
            return
        name = str(current_item.data(Qt.ItemDataRole.UserRole))
        self._profiles = [p for p in self._profiles if p.name != name]
        self._profile_storage.save(self._profiles)
        self._refresh_profiles_list()

    def _load_selected_profile(self, item: QListWidgetItem) -> None:
        if self._busy:
            return
        name = str(item.data(Qt.ItemDataRole.UserRole))
        prof = next((p for p in self._profiles if p.name == name), None)
        if prof is None:
            return
        while len(self._pair_rows) > 0:
            row = self._pair_rows.pop()
            self._pairs_layout.removeWidget(row)
            row.deleteLater()
        if prof.pairs:
            for pair in prof.pairs:
                self._add_pair_row(pair.left, pair.right)
        else:
            self._add_pair_row("", "")

        self._options = SyncOptions.from_dict(prof.options.to_dict())
        self._sync_combos_from_options()
        self._include_edit.setText(prof.sync_filter.include_patterns)
        self._exclude_edit.setText(prof.sync_filter.exclude_patterns)
        self._min_kb_edit.setText(
            str(prof.sync_filter.min_size_kb) if prof.sync_filter.min_size_kb is not None else ""
        )
        self._max_kb_edit.setText(
            str(prof.sync_filter.max_size_kb) if prof.sync_filter.max_size_kb is not None else ""
        )
        for idx in range(self._age_combo.count()):
            if self._age_combo.itemData(idx) == prof.sync_filter.modified_within_days:
                self._age_combo.setCurrentIndex(idx)
                break

    def _load_and_compare_profile(self, item: QListWidgetItem) -> None:
        self._load_selected_profile(item)
        self._start_compare()

    # --- Real-Time Monitoring (Win32 ReadDirectoryChangesW) ---

    def _toggle_realtime_watch(self, enabled: bool) -> None:
        if not enabled:
            self._stop_realtime_watch()
            return
        dirs: list[str] = []
        for row in self._pair_rows:
            left_res, right_res = row.to_folder_pair().resolved()
            if left_res and Path(left_res).is_dir():
                dirs.append(left_res)
            if right_res and Path(right_res).is_dir():
                dirs.append(right_res)
        unique_dirs = list(dict.fromkeys(dirs))
        if not unique_dirs:
            show_warning_message(
                self,
                "Sin carpetas válidas",
                "Selecciona al menos una carpeta existente antes de activar Tiempo real.",
            )
            self._realtime_btn.blockSignals(True)
            self._realtime_btn.setChecked(False)
            self._realtime_btn.blockSignals(False)
            return

        watcher = RealTimeDirectoryWatcher(
            directories=unique_dirs,
            idle_seconds=float(self._realtime_idle_sec),
            on_idle_trigger=self._signals.watch_idle_trigger.emit,
            on_change_detected=self._signals.watch_change.emit,
        )
        if not watcher.start():
            self._realtime_btn.blockSignals(True)
            self._realtime_btn.setChecked(False)
            self._realtime_btn.blockSignals(False)
            return
        self._watcher = watcher
        self._realtime_btn.setProperty("active", "true")
        self._realtime_btn.style().unpolish(self._realtime_btn)
        self._realtime_btn.style().polish(self._realtime_btn)
        auto_txt = " · Auto-sincronizar activo" if self._realtime_auto_sync else " · Solo comparar"
        self._grid_summary_lbl.setText(
            f"⚡ Monitoreo en tiempo real activo ({len(unique_dirs)} carpetas · espera {self._realtime_idle_sec} s{auto_txt})."
        )

    def _stop_realtime_watch(self) -> None:
        if self._watcher is not None:
            self._watcher.stop()
            self._watcher = None
        self._realtime_btn.blockSignals(True)
        self._realtime_btn.setChecked(False)
        self._realtime_btn.blockSignals(False)
        self._realtime_btn.setProperty("active", "false")
        self._realtime_btn.style().unpolish(self._realtime_btn)
        self._realtime_btn.style().polish(self._realtime_btn)

    def _on_watch_change(self, directory: str) -> None:
        self._grid_summary_lbl.setText(
            f"⚡ Cambio detectado en '{Path(directory).name}' — esperando {self._realtime_idle_sec} s de inactividad..."
        )

    def _on_watch_idle_trigger(self, _directory: str) -> None:
        if self._busy:
            return
        self._start_compare(auto_sync_after=self._realtime_auto_sync)

    # --- Filtering Predicate ---

    @staticmethod
    def _action_category(action: SyncAction) -> str:
        if action is SyncAction.EQUAL:
            return "equal"
        if action is SyncAction.COPY_RIGHT:
            return "create"
        if action in (SyncAction.UPDATE_RIGHT, SyncAction.MOVE_RIGHT):
            return "update"
        if action in (SyncAction.COPY_LEFT, SyncAction.UPDATE_LEFT):
            return "left"
        if action in (SyncAction.DELETE_RIGHT, SyncAction.DELETE_LEFT):
            return "delete"
        if action is SyncAction.CONFLICT:
            return "conflict"
        return "equal"

    def _make_row_predicate(self) -> Callable[[SyncItem], bool]:
        ov_folder = self._selected_overview_folder
        query = self._search_edit.text().strip().lower()
        cat_flags = dict(self._category_filters)
        action_cat = self._action_category

        def _pred(item: SyncItem) -> bool:
            if ov_folder is not None and item.top_folder != ov_folder:
                return False
            if not cat_flags.get(action_cat(item.action), True):
                return False
            if query and query not in item.rel_lower:
                return False
            return True

        return _pred

    def _apply_table_filter(self) -> None:
        self._batch_predicate = self._make_row_predicate()
        self._model.apply_filter(self._batch_predicate)
        self._update_stats_bar()

    # --- Compare & Synchronize Workers ---

    def _set_busy(self, busy: bool, label: str = "") -> None:
        self._busy = busy
        self._compare_btn.setEnabled(not busy)
        self._sync_btn.setEnabled((not busy) and self._has_actionable_checked())
        self._progress_card.setVisible(busy)
        if busy:
            self._progress_lbl.setText(label)
            self._progress_bar.setRange(0, 0)

    def _cancel_operation(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            self._progress_lbl.setText("Cancelando operación...")

    def _start_compare(self, *, auto_sync_after: bool = False) -> None:
        if self._busy:
            return
        pairs = [row.to_folder_pair() for row in self._pair_rows]
        if not any(p.left and p.right for p in pairs):
            show_warning_message(
                self,
                "Faltan carpetas",
                "Selecciona al menos una Ruta A y una Ruta B antes de comparar.",
            )
            return

        self._auto_sync_pending = auto_sync_after
        self._selected_overview_folder = None
        self._comparison = None
        self._overview_tree.clear()
        self._model.clear()
        self._batch_predicate = self._make_row_predicate()
        self._cancel_event = threading.Event()
        self._set_busy(True, "Escaneando con Win32 FindFirstFileExW...")

        opts = SyncOptions.from_dict(self._options.to_dict())
        flt = self._current_filter()

        def _worker() -> None:
            res = compare_folder_pairs(
                pairs=pairs,
                sync_filter=flt,
                options=opts,
                progress_callback=self._signals.progress.emit,
                batch_callback=self._signals.batch_ready.emit,
                cancel_event=self._cancel_event,
            )
            self._signals.compare_finished.emit(res)

        threading.Thread(target=_worker, name="SyncerCompareWorker", daemon=True).start()

    def _on_batch_ready(self, batch: list[SyncItem]) -> None:
        """Stream scanned batches incrementally into the virtualized QTableView."""
        pred = self._batch_predicate or self._make_row_predicate()
        self._model.append_batch(batch, pred)

    def _on_worker_progress(self, prog: SyncProgress) -> None:
        if prog.total_items > 0 or prog.total_bytes > 0:
            self._progress_bar.setRange(0, 100)
            self._progress_bar.setValue(int(round(prog.percent)))
        else:
            self._progress_bar.setRange(0, 0)
        prefix = "Comparando" if prog.phase == "comparing" else "Sincronizando"
        speed_txt = f" · {format_speed(prog.speed_bps)}" if prog.speed_bps > 0 else ""
        detail = f" · {prog.current_path}" if prog.current_path else ""
        self._progress_lbl.setText(
            f"{prefix} ({prog.items_done:,}/{prog.total_items or '?'}){speed_txt}{detail}"
        )

    def _on_compare_finished(self, result: SyncComparisonResult) -> None:
        self._comparison = result
        self._set_busy(False)
        if len(self._model.all_items) != len(result.items):
            self._model.set_all_items(result.items, self._make_row_predicate())
        self._populate_overview()
        self._update_stats_bar()

        if result.errors:
            show_warning_message(
                self,
                "Avisos durante la comparación",
                "\n".join(result.errors[:10]),
            )

        if getattr(self, "_auto_sync_pending", False):
            self._auto_sync_pending = False
            if not result.cancelled:
                for it in result.items:
                    if it.action.is_actionable:
                        it.included = True
                if self._has_actionable_checked():
                    self._run_sync_items(result.items, skip_confirm=True)

    def _prompt_file_lock_on_ui_thread(
        self,
        lock_info: FileLockInfo,
        payload: dict[str, object],
    ) -> None:
        event: threading.Event = payload["event"]  # type: ignore[assignment]
        try:
            dlg = FileInUseDialog(
                lock_info=lock_info,
                palette=self._palette,
                is_dark=self._is_dark,
                parent=self if self.isVisible() else None,
            )
            dlg.exec()
            payload["decision"] = dlg.decision
        finally:
            event.set()

    def _request_file_lock_decision_sync(self, lock_info: FileLockInfo) -> FileLockAction:
        with self._lock_prompt_mutex:
            done_event = threading.Event()
            payload: dict[str, object] = {
                "event": done_event,
                "decision": FileLockAction.CANCEL,
            }
            self._signals.file_lock_requested.emit(lock_info, payload)
            done_event.wait()
            decision = payload.get("decision")
            return decision if isinstance(decision, FileLockAction) else FileLockAction.CANCEL

    def _start_sync(self) -> None:
        if self._busy or self._comparison is None:
            return
        self._run_sync_items(self._comparison.items, skip_confirm=False)

    def _run_sync_items(self, target_items: list[SyncItem], *, skip_confirm: bool) -> None:
        active = [it for it in target_items if it.included and it.action.is_actionable]
        if not active:
            if not skip_confirm:
                show_info_message(
                    self,
                    "Syncer",
                    "No hay elementos marcados con acciones pendientes para sincronizar.",
                )
            return

        if not skip_confirm:
            deletes = sum(
                1 for it in active if it.action in (SyncAction.DELETE_RIGHT, SyncAction.DELETE_LEFT)
            )
            moves = sum(1 for it in active if it.action is SyncAction.MOVE_RIGHT)
            copies = len(active) - deletes - moves
            total_b = sum(it.transfer_bytes for it in active)
            del_desc = self._options.deletion_mode.display_label
            summary = (
                f"Se aplicarán {len(active):,} cambio(s) ({format_bytes(total_b)}) "
                f"con {self._options.parallel_ops} hilo(s):\n"
                f"• Copiar / Actualizar: {copies:,}\n"
                f"• Mover: {moves:,}\n"
                f"• Eliminar: {deletes:,} ({del_desc})\n\n"
                "¿Deseas iniciar la sincronización?"
            )
            if not ask_question_message(
                self,
                "Confirmar sincronización — Syncer",
                summary,
                default_yes=True,
            ):
                return

        if self._watcher is not None:
            self._watcher.set_paused(True)

        opts = SyncOptions.from_dict(self._options.to_dict())
        items_snapshot = list(target_items)
        self._cancel_event = threading.Event()
        self._set_busy(True, "Sincronizando archivos en paralelo...")

        def _worker() -> None:
            rep = execute_sync(
                items_snapshot,
                options=opts,
                progress_callback=self._signals.progress.emit,
                cancel_event=self._cancel_event,
                lock_resolver=self._request_file_lock_decision_sync,
            )
            self._signals.sync_finished.emit(rep)

        threading.Thread(target=_worker, name="SyncerExecWorker", daemon=True).start()

    def _on_sync_finished(self, report: SyncExecutionReport) -> None:
        self._set_busy(False)
        if self._watcher is not None:
            self._watcher.set_paused(False)

        avg_speed = (
            f" ({format_speed(report.bytes_transferred / report.elapsed_seconds)})"
            if report.elapsed_seconds > 0 and report.bytes_transferred > 0
            else ""
        )
        msg = (
            f"{report.format_summary()}\n"
            f"Datos transferidos: {format_bytes(report.bytes_transferred)} "
            f"en {report.elapsed_seconds:.1f} s{avg_speed}."
        )
        if report.errors:
            msg += "\n\nErrores:\n" + "\n".join(report.errors[:8])
            show_warning_message(self, "Sincronización finalizada con avisos", msg)
        elif not self._realtime_auto_sync:
            show_info_message(self, "Sincronización completada", msg)

        if self._on_sync_completed is not None:
            self._on_sync_completed(
                report.format_summary(), not report.errors and not report.cancelled
            )

        if not report.cancelled:
            self._start_compare(auto_sync_after=False)

    # --- Overview & Table Interactions ---

    def _populate_overview(self) -> None:
        self._overview_tree.clear()
        if self._comparison is None:
            return
        total_files = sum(e.item_count for e in self._comparison.overview)
        total_bytes = sum(e.total_bytes for e in self._comparison.overview)
        all_item = QTreeWidgetItem(
            ["Todas las carpetas", "100%", f"{total_files:,}", format_bytes(total_bytes)]
        )
        all_item.setToolTip(0, "Mostrar archivos de todas las carpetas")
        all_item.setData(0, Qt.ItemDataRole.UserRole, None)
        self._overview_tree.addTopLevelItem(all_item)

        for entry in self._comparison.overview:
            tw_item = QTreeWidgetItem(
                [
                    entry.folder_name,
                    f"{entry.percent:.0f}%",
                    f"{entry.item_count:,}",
                    format_bytes(entry.total_bytes),
                ]
            )
            tw_item.setToolTip(0, f"{entry.folder_name} ({entry.item_count:,} elementos · {format_bytes(entry.total_bytes)})")
            tw_item.setData(0, Qt.ItemDataRole.UserRole, entry.folder_name)
            self._overview_tree.addTopLevelItem(tw_item)
        self._overview_tree.setCurrentItem(all_item)

    def _on_overview_clicked(self, item: QTreeWidgetItem) -> None:
        self._selected_overview_folder = item.data(0, Qt.ItemDataRole.UserRole)
        self._apply_table_filter()

    def _on_category_toggled(self, key: str, checked: bool, btn: QPushButton) -> None:
        self._category_filters[key] = checked
        btn.setProperty("active", "true" if checked else "false")
        btn.style().unpolish(btn)
        btn.style().polish(btn)
        self._apply_table_filter()

    def _selected_rows(self) -> list[int]:
        sel = self._table.selectionModel()
        if sel is None:
            return []
        return sorted({idx.row() for idx in sel.selectedRows()})

    def _on_table_clicked(self, index: QModelIndex) -> None:
        if not index.isValid() or index.column() != SyncTableModel.COL_ACTION:
            return
        item = self._model.item_at_row(index.row())
        if item is None:
            return
        if item.action is SyncAction.CONFLICT:
            item.action = SyncAction.UPDATE_RIGHT
            item.included = True
        elif item.action is SyncAction.UPDATE_RIGHT and item.left_exists and item.right_exists:
            item.action = SyncAction.UPDATE_LEFT
            item.included = True
        elif item.action is SyncAction.UPDATE_LEFT and item.left_exists and item.right_exists:
            item.action = SyncAction.SKIP
            item.included = False
        elif item.action is SyncAction.SKIP:
            if item.left_exists and not item.right_exists:
                item.action = SyncAction.COPY_RIGHT
            elif item.right_exists and not item.left_exists:
                item.action = SyncAction.COPY_LEFT
            elif item.left_exists and item.right_exists:
                item.action = SyncAction.UPDATE_RIGHT
            item.included = item.action.is_actionable
        elif item.action.is_actionable:
            item.action = SyncAction.SKIP
            item.included = False
        self._model.notify_rows_changed([index.row()])

    def _on_table_double_clicked(self, index: QModelIndex) -> None:
        """Double-click reveals the file in Windows Explorer."""
        item = self._model.item_at_row(index.row())
        if item is None:
            return
        path = (
            item.right_path
            if (index.column() >= SyncTableModel.COL_RIGHT_PATH and item.right_exists)
            else (item.left_path if item.left_exists else item.right_path)
        )
        if path.exists():
            subprocess.Popen(["explorer.exe", f"/select,{path}"])

    def _toggle_selected_rows(self) -> None:
        rows = self._selected_rows()
        if not rows:
            return
        for r in rows:
            it = self._model.item_at_row(r)
            if it is not None:
                it.included = not it.included
        self._model.notify_rows_changed(rows)

    def _set_selected_direction(self, action: SyncAction) -> None:
        rows = self._selected_rows()
        if not rows:
            return
        for r in rows:
            it = self._model.item_at_row(r)
            if it is None:
                continue
            if action is SyncAction.UPDATE_RIGHT and it.left_exists:
                it.action = SyncAction.UPDATE_RIGHT if it.right_exists else SyncAction.COPY_RIGHT
                it.included = True
            elif action is SyncAction.UPDATE_LEFT and it.right_exists:
                it.action = SyncAction.UPDATE_LEFT if it.left_exists else SyncAction.COPY_LEFT
                it.included = True
            elif action is SyncAction.DELETE_RIGHT and it.right_exists:
                it.action = SyncAction.DELETE_RIGHT
                it.included = True
            elif action is SyncAction.DELETE_LEFT and it.left_exists:
                it.action = SyncAction.DELETE_LEFT
                it.included = True
            elif action is SyncAction.SKIP:
                it.action = SyncAction.SKIP
                it.included = False
        self._model.notify_rows_changed(rows)

    def _on_delete_key_pressed(self) -> None:
        """Delete highlighted (or checked) files from BOTH Ruta A and Ruta B after confirmation."""
        rows = self._selected_rows()
        if not rows:
            rows = [
                r
                for r in range(self._model.rowCount())
                if (it := self._model.item_at_row(r)) is not None and it.included
            ]
        if rows:
            self._delete_selected_immediately("both", rows_override=rows)

    def _delete_selected_immediately(
        self,
        side: str,
        *,
        rows_override: list[int] | None = None,
    ) -> None:
        """Delete selected files/folders immediately from Ruta A, Ruta B, or both sides."""
        if self._busy:
            return
        rows = rows_override if rows_override is not None else self._selected_rows()
        items = [it for r in rows if (it := self._model.item_at_row(r)) is not None]
        if not items:
            return

        if side == "left":
            eligible = [it for it in items if it.left_exists]
            side_lbl = "Ruta A (izquierda)"
        elif side == "right":
            eligible = [it for it in items if it.right_exists]
            side_lbl = "Ruta B (derecha)"
        else:
            eligible = [it for it in items if it.left_exists or it.right_exists]
            side_lbl = "AMBOS directorios (Ruta A y Ruta B)"

        if not eligible:
            return

        preview_lines = [f"• {it.rel_path}" for it in eligible[:5]]
        if len(eligible) > 5:
            preview_lines.append(f"… y {len(eligible) - 5:,} más")
        preview_block = "\n".join(preview_lines)

        del_desc = self._options.deletion_mode.display_label
        if not ask_question_message(
            self,
            "Confirmar eliminación — Syncer",
            (
                f"¿Deseas eliminar {len(eligible):,} elemento(s) de {side_lbl} ahora?\n\n"
                f"{preview_block}\n\n"
                f"Método configurado: {del_desc}"
            ),
            default_yes=False,
        ):
            return

        deleted, errors = delete_sync_items_now(eligible, side, self._options)
        still_present = [it for it in eligible if it.left_exists or it.right_exists]
        if still_present:
            replan_comparison_items(still_present, self._options)

        removed_ids = {id(it) for it in eligible if not it.left_exists and not it.right_exists}
        if removed_ids:
            remaining = [it for it in self._model.all_items if id(it) not in removed_ids]
            if self._comparison is not None:
                self._comparison.items = remaining
            self._model.set_all_items(remaining, self._make_row_predicate())
        else:
            self._model.notify_rows_changed(rows)
        self._update_stats_bar()

        if errors:
            show_warning_message(
                self,
                "Avisos al eliminar",
                f"Se eliminaron {deleted} elemento(s).\n\nErrores:\n" + "\n".join(errors[:8]),
            )

    def _show_table_context_menu(self, pos: Any) -> None:
        rows = self._selected_rows()
        if not rows:
            return
        sel_items = [it for r in rows if (it := self._model.item_at_row(r)) is not None]
        has_left = any(it.left_exists for it in sel_items)
        has_right = any(it.right_exists for it in sel_items)

        menu = QMenu(self)

        act_right = QAction("A → B  Copiar / Actualizar a Ruta B (Alt+Derecha)", self)
        act_right.setEnabled(has_left)
        act_right.triggered.connect(lambda: self._set_selected_direction(SyncAction.UPDATE_RIGHT))
        menu.addAction(act_right)

        act_left = QAction("B → A  Copiar / Actualizar a Ruta A (Alt+Izquierda)", self)
        act_left.setEnabled(has_right)
        act_left.triggered.connect(lambda: self._set_selected_direction(SyncAction.UPDATE_LEFT))
        menu.addAction(act_left)

        act_skip = QAction("—  Omitir selección (Alt+Abajo)", self)
        act_skip.triggered.connect(lambda: self._set_selected_direction(SyncAction.SKIP))
        menu.addAction(act_skip)

        act_mark_del_r = QAction("🗑  Marcar para eliminar en Ruta B", self)
        act_mark_del_r.setEnabled(has_right)
        act_mark_del_r.triggered.connect(lambda: self._set_selected_direction(SyncAction.DELETE_RIGHT))
        menu.addAction(act_mark_del_r)

        act_mark_del_l = QAction("🗑  Marcar para eliminar en Ruta A", self)
        act_mark_del_l.setEnabled(has_left)
        act_mark_del_l.triggered.connect(lambda: self._set_selected_direction(SyncAction.DELETE_LEFT))
        menu.addAction(act_mark_del_l)

        menu.addSeparator()

        act_sync_sel = QAction("🔄  Sincronizar solo la selección", self)
        act_sync_sel.triggered.connect(self._sync_only_selection)
        menu.addAction(act_sync_sel)

        del_now_menu = QMenu("🗑  Eliminar del disco ahora", self)
        act_del_right = QAction("Eliminar en Ruta B (Derecha)", self)
        act_del_right.setEnabled(has_right)
        act_del_right.triggered.connect(lambda: self._delete_selected_immediately("right"))
        del_now_menu.addAction(act_del_right)

        act_del_left = QAction("Eliminar en Ruta A (Izquierda)", self)
        act_del_left.setEnabled(has_left)
        act_del_left.triggered.connect(lambda: self._delete_selected_immediately("left"))
        del_now_menu.addAction(act_del_left)

        act_del_both = QAction("Eliminar en ambos directorios — A y B (Delete)", self)
        act_del_both.setEnabled(has_left or has_right)
        act_del_both.triggered.connect(lambda: self._delete_selected_immediately("both"))
        del_now_menu.addAction(act_del_both)
        menu.addMenu(del_now_menu)

        act_excl = QAction("✕  Excluir mediante filtro", self)
        act_excl.triggered.connect(self._exclude_selected_via_filter)
        menu.addAction(act_excl)

        menu.addSeparator()

        act_reveal = QAction("📁  Mostrar en el Explorador de Windows", self)
        act_reveal.triggered.connect(lambda: self._on_table_double_clicked(self._table.currentIndex()))
        menu.addAction(act_reveal)

        act_copy_path = QAction("📋  Copiar ruta(s)", self)
        act_copy_path.triggered.connect(self._copy_selected_paths)
        menu.addAction(act_copy_path)

        menu.exec(self._table.viewport().mapToGlobal(pos))

    def _sync_only_selection(self) -> None:
        items = [
            it
            for r in self._selected_rows()
            if (it := self._model.item_at_row(r)) is not None and it.action.is_actionable
        ]
        if items:
            for it in items:
                it.included = True
            self._run_sync_items(items, skip_confirm=False)

    def _exclude_selected_via_filter(self) -> None:
        rows = self._selected_rows()
        phrases: list[str] = []
        for r in rows:
            it = self._model.item_at_row(r)
            if it is None:
                continue
            rel = it.rel_path.replace("/", "\\")
            phrases.append(f"\\{rel}\\" if it.is_dir else f"\\{rel}")
        if not phrases:
            return
        existing = self._exclude_edit.text().strip()
        joined = "; ".join(phrases)
        self._exclude_edit.setText(f"{existing}; {joined}" if existing else joined)
        self._start_compare()

    def _copy_selected_paths(self) -> None:
        paths: list[str] = []
        for r in self._selected_rows():
            it = self._model.item_at_row(r)
            if it is not None:
                paths.append(str(it.left_path if it.left_exists else it.right_path))
        if paths:
            QApplication.clipboard().setText("\n".join(paths))

    def _has_actionable_checked(self) -> bool:
        return any(it.included and it.action.is_actionable for it in self._model.all_items)

    def _update_stats_bar(self) -> None:
        counts: dict[str, int] = {key: 0 for key, _lbl, _tip in self._CATEGORY_SPECS}
        selected_count = 0
        selected_bytes = 0
        for it in self._model.all_items:
            counts[self._action_category(it.action)] += 1
            if it.included and it.action.is_actionable:
                selected_count += 1
                selected_bytes += it.transfer_bytes

        for key, label, _tip in self._CATEGORY_SPECS:
            btn = self._category_btns.get(key)
            if btn is not None:
                btn.setText(f"{label} ({counts[key]:,})")

        if self._comparison is None:
            self._left_stats_lbl.setText("Ruta A: 0 carpetas · 0 archivos")
            self._right_stats_lbl.setText("Ruta B: 0 carpetas · 0 archivos")
            self._action_stats_lbl.setText("Por procesar: 0 elementos (0 B)")
            self._sync_btn.setEnabled(False)
            return

        c = self._comparison
        self._left_stats_lbl.setText(
            f"Ruta A: {c.left_dir_count:,} carpetas · {c.left_file_count:,} archivos ({format_bytes(c.left_total_bytes)})"
        )
        self._right_stats_lbl.setText(
            f"Ruta B: {c.right_dir_count:,} carpetas · {c.right_file_count:,} archivos ({format_bytes(c.right_total_bytes)})"
        )
        self._action_stats_lbl.setText(
            f"Por procesar: {selected_count:,} elementos ({format_bytes(selected_bytes)})"
        )
        self._grid_summary_lbl.setText(
            f"Mostrando {self._model.rowCount():,} de {len(self._model.all_items):,} filas · "
            f"Comparado en {c.elapsed_seconds:.2f} s"
        )
        self._sync_btn.setEnabled((not self._busy) and selected_count > 0)

    def closeEvent(self, event: Any) -> None:
        self._stop_realtime_watch()
        if self._cancel_event is not None:
            self._cancel_event.set()
        super().closeEvent(event)

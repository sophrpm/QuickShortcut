"""PySide6 MainWindow with animated blue sidebar, grid-aligned cards, search, and quick filters."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Sequence

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QParallelAnimationGroup,
    QPropertyAnimation,
    QSize,
    Qt,
)
from PySide6.QtGui import QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src import __version__
from src.config.models import (
    ActionCategory,
    ActionType,
    ActivityEntry,
    AppSettings,
    Shortcut,
    ThemeMode,
)
from src.features.copiar.conflicts import (
    ConflictDecision,
    ConflictInfo,
    FileLockAction,
    FileLockInfo,
)
from src.features.copiar.ui import FileConflictDialog, FileInUseDialog
from src.features.syncer.ui import SyncerWindow
from src.shared.hotkeys import format_hotkey_display
from src.ui import resolve_asset_path
from src.ui.components import (
    ActionConfirmationDialog,
    AnimatedStackedWidget,
    AnimatedToggleSwitch,
    BrandOrbWidget,
    CreateFolderDialog,
    SidebarNavButton,
    ask_question_message,
    install_center_on_show,
    pick_directory_dialog,
    show_warning_message,
)
from src.ui.theme import (
    apply_windows_titlebar_theme,
    build_stylesheet,
    create_vector_icon,
    resolve_palette,
)
from src.ui.views import (
    LegalView,
    SettingsView,
    ShortcutDialog,
    TransferProgressDialog,
    build_empty_card,
    build_shortcut_card,
    populate_history_cards,
    target_exists_safely,
)
from src.utils.logger import get_logger

logger = get_logger("ui.main_window")

SIDEBAR_EXPANDED_W = 228
SIDEBAR_COLLAPSED_W = 72

_VIEW_TITLES: dict[str, str] = {
    "all": "Dashboard",
    ActionCategory.FILES.value: "Archivos",
    ActionCategory.PROGRAM.value: "Programas",
    ActionCategory.SYSTEM.value: "Sistema",
}


class MainWindow(QMainWindow):
    """Flagship PySide6 desktop shell with strictly blue Light/Dark themes and animations."""

    def __init__(
        self,
        on_add_or_update: Callable[[Shortcut], None],
        on_delete: Callable[[str], None],
        on_toggle_action: Callable[[str], None],
        on_toggle_shortcut_enabled: Callable[[str, bool], None],
        on_toggle_shortcut_confirm: Callable[[str, bool], None],
        on_toggle_global_confirm: Callable[[bool], None],
        on_toggle_pause: Callable[[], None],
        on_quick_theme_switch: Callable[[ThemeMode], None],
        on_apply_settings: Callable[[AppSettings], tuple[bool, str]],
        on_accept_terms: Callable[[str], None],
        on_export_config: Callable[[str], tuple[bool, str]],
        on_import_config: Callable[[str], tuple[bool, str]],
        on_open_folder: Callable[[str], None],
        on_test_program: Callable[[Shortcut], None],
        on_open_logs_folder: Callable[[], None],
        on_undo_last_move: Callable[[], None],
        on_clear_history: Callable[[], None],
        is_startup_enabled_provider: Callable[[], bool],
        on_minimize_to_tray: Callable[[], None],
        on_restart_as_admin: Callable[[], None] | None = None,
        is_admin_provider: Callable[[], bool] | None = None,
        on_toggle_always_admin: Callable[[bool], None] | None = None,
        on_open_syncer: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self._on_add_or_update = on_add_or_update
        self._on_delete = on_delete
        self._on_toggle_action = on_toggle_action
        self._on_toggle_shortcut_enabled = on_toggle_shortcut_enabled
        self._on_toggle_shortcut_confirm = on_toggle_shortcut_confirm
        self._on_toggle_global_confirm = on_toggle_global_confirm
        self._on_toggle_pause = on_toggle_pause
        self._on_quick_theme_switch = on_quick_theme_switch
        self._on_apply_settings = on_apply_settings
        self._on_accept_terms = on_accept_terms
        self._on_export_config = on_export_config
        self._on_import_config = on_import_config
        self._on_open_folder = on_open_folder
        self._on_test_program = on_test_program
        self._on_open_logs_folder = on_open_logs_folder
        self._on_undo_last_move = on_undo_last_move
        self._on_clear_history = on_clear_history
        self._is_startup_enabled_provider = is_startup_enabled_provider
        self._on_minimize_to_tray = on_minimize_to_tray
        self._on_restart_as_admin = on_restart_as_admin
        self._is_admin_provider = is_admin_provider
        self._on_toggle_always_admin = on_toggle_always_admin
        self._on_open_syncer = on_open_syncer
        self._syncer_window: SyncerWindow | None = None

        self._shortcuts: list[Shortcut] = []
        self._conflicts: dict[str, str] = {}
        self._history: list[ActivityEntry] = []
        self._can_undo_move = False
        self._settings = AppSettings()
        self._paused = False
        self._allow_real_close = False

        self._active_view: str = "all"
        self._last_dashboard_view: str = "all"
        self._quick_filter: str | None = None
        self._sidebar_collapsed = False
        self._banner_dismissed = False
        self._preview_theme: ThemeMode | None = None

        self._effective_theme, self._palette = resolve_palette(self._settings.theme)
        self._sidebar_anim: QParallelAnimationGroup | None = None
        self._nav_buttons: dict[str, SidebarNavButton] = {}
        self._section_headers: list[QLabel] = []

        self.setWindowTitle(f"QuickShortcut v{__version__}")
        self.resize(1260, 740)
        self.setMinimumSize(1020, 580)
        icon_path = resolve_asset_path("assets/icon.ico")
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self._build_ui()
        self._apply_theme()
        install_center_on_show(self, once=True)

    def _build_ui(self) -> None:
        """Assemble the two-pane shell: Animated Sidebar + AnimatedStackedWidget."""
        central = QWidget()
        self.setCentralWidget(central)
        shell_layout = QHBoxLayout(central)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        # --- Left Dynamic Animated Sidebar ---
        self._sidebar = QFrame()
        self._sidebar.setObjectName("Sidebar")
        self._sidebar.setMinimumWidth(SIDEBAR_EXPANDED_W)
        self._sidebar.setMaximumWidth(SIDEBAR_EXPANDED_W)
        sb_layout = QVBoxLayout(self._sidebar)
        sb_layout.setContentsMargins(12, 16, 12, 14)
        sb_layout.setSpacing(4)

        # Brand Header: Minimalist geometric mark + "QuickShortcut" / version + Collapse Toggle
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)

        self._brand_orb = BrandOrbWidget(size=30, accent_color=self._palette["accent"])
        brand_row.addWidget(self._brand_orb)

        self._brand_text_wrap = QWidget()
        bt_col = QVBoxLayout(self._brand_text_wrap)
        bt_col.setContentsMargins(0, 0, 0, 0)
        bt_col.setSpacing(0)
        self._brand_title = QLabel("QuickShortcut")
        self._brand_title.setStyleSheet("font-size: 10.5pt; font-weight: 600;")
        self._brand_sub = QLabel(f"QuickShortcut v{__version__}")
        self._brand_sub.setStyleSheet(f"font-size: 8pt; color: {self._palette['muted']};")
        bt_col.addWidget(self._brand_title)
        bt_col.addWidget(self._brand_sub)
        brand_row.addWidget(self._brand_text_wrap, 1)

        self._collapse_btn = QPushButton()
        self._collapse_btn.setObjectName("SidebarIconBtn")
        self._collapse_btn.setFixedSize(30, 30)
        self._collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._collapse_btn.setToolTip("Ocultar barra lateral")
        self._collapse_btn.clicked.connect(self._toggle_sidebar)
        brand_row.addWidget(self._collapse_btn)
        sb_layout.addLayout(brand_row)
        sb_layout.addSpacing(14)

        # Navigation groups (quiet section labels)
        gen_hdr = QLabel("Principal")
        gen_hdr.setStyleSheet(
            f"font-size: 8pt; font-weight: 600; color: {self._palette['dim_fg']}; padding-left: 10px;"
        )
        self._section_headers.append(gen_hdr)
        sb_layout.addWidget(gen_hdr)
        sb_layout.addSpacing(2)

        for key, icon_name, label in (
            ("all", "dashboard", "Dashboard"),
            (ActionCategory.FILES.value, "files", "Archivos"),
            (ActionCategory.PROGRAM.value, "program", "Programas"),
            (ActionCategory.SYSTEM.value, "system", "Sistema"),
            ("history", "history", "Historial"),
        ):
            nav_btn = SidebarNavButton(icon_name, label, self._palette)
            nav_btn.clicked.connect(lambda _c=False, k=key: self._navigate(k))
            sb_layout.addWidget(nav_btn)
            self._nav_buttons[key] = nav_btn

        sb_layout.addSpacing(12)

        other_hdr = QLabel("Aplicación")
        other_hdr.setStyleSheet(
            f"font-size: 8pt; font-weight: 600; color: {self._palette['dim_fg']}; padding-left: 10px;"
        )
        self._section_headers.append(other_hdr)
        sb_layout.addWidget(other_hdr)
        sb_layout.addSpacing(2)

        for key, icon_name, label in (
            ("settings", "settings", "Configuración"),
            ("legal", "legal", "Legal y Términos"),
        ):
            nav_btn = SidebarNavButton(icon_name, label, self._palette)
            nav_btn.clicked.connect(lambda _c=False, k=key: self._navigate(k))
            sb_layout.addWidget(nav_btn)
            self._nav_buttons[key] = nav_btn

        sb_layout.addStretch(1)

        # Bottom Admin Mode Quick-Toggle Card + Status Card (clickable to Pause/Resume)
        self._sb_divider = QFrame()
        self._sb_divider.setFixedHeight(1)
        sb_layout.addWidget(self._sb_divider)
        sb_layout.addSpacing(6)

        self._admin_card = QFrame()
        self._admin_card.setObjectName("StatusCard")
        self._admin_card.setToolTip(
            "Ejecutar siempre como Administrador (necesario para Everything con run_as_admin=1)"
        )
        self._admin_card_layout = QVBoxLayout(self._admin_card)
        self._admin_card_layout.setContentsMargins(10, 8, 10, 8)
        self._admin_card_layout.setSpacing(2)

        self._admin_top_row = QHBoxLayout()
        self._admin_top_row.setSpacing(6)
        self._admin_icon_lbl = QLabel()
        self._admin_icon_lbl.setFixedSize(15, 15)
        self._admin_top_row.addWidget(self._admin_icon_lbl)

        self._admin_title = QLabel("Siempre Admin")
        self._admin_title.setStyleSheet("font-size: 9pt; font-weight: 700;")
        self._admin_top_row.addWidget(self._admin_title, 1)

        self._always_admin_sw = AnimatedToggleSwitch(
            checked=False,
            on_color=self._palette["switch_on"],
            off_color=self._palette["switch_off"],
            thumb_color=self._palette["switch_thumb"],
            width=36,
            height=19,
            tooltip="Activa o desactiva ejecutar siempre QuickShortcut como Administrador",
        )
        if self._on_toggle_always_admin is not None:
            self._always_admin_sw.toggled_value.connect(self._on_toggle_always_admin)
        self._admin_top_row.addWidget(self._always_admin_sw)
        self._admin_card_layout.addLayout(self._admin_top_row)

        self._admin_sub = QLabel()
        self._admin_card_layout.addWidget(self._admin_sub)
        sb_layout.addWidget(self._admin_card)

        self._status_card = QFrame()
        self._status_card.setObjectName("StatusCard")
        self._status_card.setCursor(Qt.CursorShape.PointingHandCursor)
        self._status_card.setToolTip("Haz clic para pausar o reanudar los atajos globales")
        self._status_card.mouseReleaseEvent = lambda _e: self._on_toggle_pause()  # type: ignore[method-assign]
        st_layout = QVBoxLayout(self._status_card)
        st_layout.setContentsMargins(10, 8, 10, 8)
        st_layout.setSpacing(1)
        self._status_title = QLabel()
        self._status_sub = QLabel()
        st_layout.addWidget(self._status_title)
        st_layout.addWidget(self._status_sub)
        sb_layout.addWidget(self._status_card)

        shell_layout.addWidget(self._sidebar)

        # --- Right Main Content Area with AnimatedStackedWidget ---
        content_frame = QFrame()
        content_frame.setObjectName("ContentArea")
        content_layout = QVBoxLayout(content_frame)
        content_layout.setContentsMargins(26, 20, 26, 18)

        self._stack = AnimatedStackedWidget()
        self._dashboard_page = self._build_dashboard_page()
        self._history_page = self._build_history_page()
        self._settings_view = SettingsView(
            palette=self._palette,
            on_save_settings=self._handle_settings_saved,
            on_export_config=self._on_export_config,
            on_import_config=self._on_import_config,
            on_open_logs_folder=self._on_open_logs_folder,
            on_back=self._return_to_dashboard,
        )
        self._legal_view = LegalView(
            palette=self._palette,
            on_accept_terms=self._on_accept_terms,
            on_back=self._return_to_dashboard,
        )

        self._stack.addWidget(self._dashboard_page)
        self._stack.addWidget(self._history_page)
        self._stack.addWidget(self._settings_view)
        self._stack.addWidget(self._legal_view)

        content_layout.addWidget(self._stack)
        shell_layout.addWidget(content_frame, 1)

        self._update_sidebar_state()

    def _build_dashboard_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        # --- Top Bar: Title + Active Pill | Search + Theme Button + New Shortcut ---
        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        self._dash_title = QLabel("Dashboard")
        self._dash_title.setStyleSheet("font-size: 16pt; font-weight: 600;")
        top_row.addWidget(self._dash_title)

        self._active_pill = QLabel("0 atajos activos")
        self._active_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        top_row.addWidget(self._active_pill)
        top_row.addStretch(1)

        # Interactive Search Box with native placeholder + clear '×' button
        search_box = QFrame()
        search_box.setObjectName("SearchContainer")
        search_box.setFixedHeight(34)
        search_box.setMinimumWidth(260)
        sb_row = QHBoxLayout(search_box)
        sb_row.setContentsMargins(10, 0, 6, 0)
        sb_row.setSpacing(6)

        self._search_icon_lbl = QLabel()
        self._search_icon_lbl.setFixedSize(15, 15)
        sb_row.addWidget(self._search_icon_lbl)

        self._search_input = QLineEdit()
        self._search_input.setObjectName("SearchInput")
        self._search_input.setPlaceholderText("Buscar por atajo, ruta o tipo...")
        self._search_input.textChanged.connect(self._on_search_changed)
        sb_row.addWidget(self._search_input, 1)

        self._search_clear_btn = QPushButton("×")
        self._search_clear_btn.setObjectName("ClearSearchBtn")
        self._search_clear_btn.setFixedSize(22, 22)
        self._search_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._search_clear_btn.setToolTip("Limpiar búsqueda")
        self._search_clear_btn.setVisible(False)
        self._search_clear_btn.clicked.connect(self._search_input.clear)
        sb_row.addWidget(self._search_clear_btn)

        top_row.addWidget(search_box)

        # Theme Quick-Toggle Button
        self._theme_btn = QPushButton()
        self._theme_btn.setObjectName("IconBtn")
        self._theme_btn.setFixedSize(34, 34)
        self._theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_btn.setIconSize(QSize(16, 16))
        self._theme_btn.clicked.connect(self._toggle_quick_theme)
        top_row.addWidget(self._theme_btn)

        # Primary "+ Nuevo atajo" Button
        self._new_btn = QPushButton("Nuevo atajo")
        self._new_btn.setObjectName("PrimaryBtn")
        self._new_btn.setFixedHeight(34)
        self._new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_btn.setIconSize(QSize(14, 14))
        self._new_btn.clicked.connect(self._open_create_dialog)
        top_row.addWidget(self._new_btn)

        layout.addLayout(top_row)

        # --- Dismissible Terms Banner ---
        self._terms_banner = QFrame()
        self._terms_banner.setObjectName("InfoBanner")
        tb_row = QHBoxLayout(self._terms_banner)
        tb_row.setContentsMargins(14, 8, 12, 8)
        tb_row.setSpacing(10)

        self._banner_lbl = QLabel(
            "Revisa los Términos y Condiciones, permisos legales y advertencias de uso."
        )
        tb_row.addWidget(self._banner_lbl, 1)

        review_btn = QPushButton("Revisar")
        review_btn.setObjectName("SecondaryBtn")
        review_btn.setFixedHeight(28)
        review_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        review_btn.clicked.connect(lambda: self._navigate("legal"))
        tb_row.addWidget(review_btn)

        dismiss_btn = QPushButton("×")
        dismiss_btn.setObjectName("ClearSearchBtn")
        dismiss_btn.setFixedSize(26, 26)
        dismiss_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        dismiss_btn.setToolTip("Ocultar aviso en esta sesión")
        dismiss_btn.clicked.connect(self._dismiss_banner)
        tb_row.addWidget(dismiss_btn)
        layout.addWidget(self._terms_banner)

        # --- Sub-Header: Summary + Clickable Quick Filters | Undo + Global Confirmation ---
        sub_row = QHBoxLayout()
        sub_row.setSpacing(8)

        self._summary_container = QHBoxLayout()
        self._summary_container.setSpacing(8)
        sub_row.addLayout(self._summary_container)
        sub_row.addStretch(1)

        self._undo_dash_btn = QPushButton("Deshacer último movimiento")
        self._undo_dash_btn.setObjectName("SecondaryBtn")
        self._undo_dash_btn.setFixedHeight(32)
        self._undo_dash_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._undo_dash_btn.setToolTip("Restaura los archivos del último movimiento a su carpeta original")
        self._undo_dash_btn.clicked.connect(self._on_undo_last_move)
        self._undo_dash_btn.setVisible(False)
        sub_row.addWidget(self._undo_dash_btn)

        self._global_confirm_lbl = QLabel("Confirmación global")
        self._global_confirm_lbl.setStyleSheet("font-size: 9pt; font-weight: 600;")
        self._global_confirm_lbl.setToolTip(
            "Cuando está activo, todos los atajos muestran ventana de confirmación antes de ejecutarse"
        )
        sub_row.addWidget(self._global_confirm_lbl)

        self._global_confirm_sw = AnimatedToggleSwitch(
            checked=False,
            on_color=self._palette["switch_on"],
            off_color=self._palette["switch_off"],
            thumb_color=self._palette["switch_thumb"],
            width=42,
            height=22,
            tooltip="Activa o desactiva la ventana de confirmación para todos los atajos",
        )
        self._global_confirm_sw.toggled_value.connect(self._on_toggle_global_confirm)
        sub_row.addWidget(self._global_confirm_sw)

        layout.addLayout(sub_row)

        # --- Smooth Scroll Area for Grid-Aligned Shortcut Cards ---
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        self._cards_host = QWidget()
        self._cards_layout = QVBoxLayout(self._cards_host)
        self._cards_layout.setContentsMargins(2, 2, 6, 8)
        self._cards_layout.setSpacing(8)
        self._cards_layout.addStretch(1)
        scroll.setWidget(self._cards_host)

        layout.addWidget(scroll, 1)
        return page

    def _build_history_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        top_row = QHBoxLayout()
        title = QLabel("Historial de actividad")
        title.setStyleSheet("font-size: 16pt; font-weight: 600;")
        top_row.addWidget(title)
        top_row.addStretch(1)

        self._undo_hist_btn = QPushButton("Deshacer último movimiento")
        self._undo_hist_btn.setObjectName("PrimaryBtn")
        self._undo_hist_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._undo_hist_btn.clicked.connect(self._on_undo_last_move)
        self._undo_hist_btn.setVisible(False)
        top_row.addWidget(self._undo_hist_btn)

        self._clear_hist_btn = QPushButton("Limpiar historial")
        self._clear_hist_btn.setObjectName("SecondaryBtn")
        self._clear_hist_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_hist_btn.clicked.connect(self._on_clear_history)
        self._clear_hist_btn.setVisible(False)
        top_row.addWidget(self._clear_hist_btn)

        layout.addLayout(top_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        self._history_host = QWidget()
        self._history_layout = QVBoxLayout(self._history_host)
        self._history_layout.setContentsMargins(2, 2, 6, 8)
        self._history_layout.setSpacing(8)
        self._history_layout.addStretch(1)
        scroll.setWidget(self._history_host)

        layout.addWidget(scroll, 1)
        return page

    def _apply_theme(self) -> None:
        """Apply cohesive blue-only Light or Dark QSS stylesheet and Windows DWM titlebar."""
        mode = self._preview_theme if self._preview_theme is not None else self._settings.theme
        self._effective_theme, self._palette = resolve_palette(mode)
        p = self._palette
        is_dark = self._effective_theme == "dark"

        self.setStyleSheet(build_stylesheet(p))
        apply_windows_titlebar_theme(self, is_dark)

        # Refresh sidebar & icons
        self._brand_orb.set_accent(p["accent"])
        self._brand_sub.setStyleSheet(f"font-size: 8pt; color: {p['muted']};")
        for hdr in self._section_headers:
            hdr.setStyleSheet(
                f"font-size: 8pt; font-weight: 600; color: {p['dim_fg']}; padding-left: 10px;"
            )
        self._sb_divider.setStyleSheet(f"background-color: {p['border']};")
        for btn in self._nav_buttons.values():
            btn.set_palette(p)

        self._refresh_collapse_icon()
        self._search_icon_lbl.setPixmap(create_vector_icon("search", p["muted"], 14).pixmap(14, 14))
        self._theme_btn.setIcon(
            create_vector_icon("sun" if is_dark else "moon", p["fg"], 16)
        )
        self._theme_btn.setToolTip(
            "Cambiar a modo claro" if is_dark else "Cambiar a modo oscuro"
        )
        self._new_btn.setIcon(create_vector_icon("plus", "#FFFFFF", 14))
        self._undo_dash_btn.setIcon(create_vector_icon("undo", p["fg"], 14))
        self._undo_hist_btn.setIcon(create_vector_icon("undo", "#FFFFFF", 14))

        self._active_pill.setStyleSheet(
            f"background-color: {p['surface_alt']}; color: {p['muted']};"
            f"border: 1px solid {p['border']};"
            "border-radius: 5px; padding: 3px 8px; font-size: 8.5pt; font-weight: 500;"
        )
        self._banner_lbl.setStyleSheet(f"color: {p['info_fg']}; font-size: 9pt;")
        self._global_confirm_sw.set_colors(p["switch_on"], p["switch_off"], p["switch_thumb"])
        self._always_admin_sw.set_colors(p["switch_on"], p["switch_off"], p["switch_thumb"])

        self._settings_view.apply_palette(p)
        self._legal_view.apply_palette(p)
        if self._syncer_window is not None:
            self._syncer_window.apply_theme(p, is_dark)
        self._update_status_footer()
        self._render_shortcut_cards()
        self._render_history_cards()

    def _refresh_collapse_icon(self) -> None:
        icon_name = "expand" if self._sidebar_collapsed else "collapse"
        self._collapse_btn.setIcon(create_vector_icon(icon_name, self._palette["muted"], 16))
        self._collapse_btn.setToolTip(
            "Mostrar barra lateral" if self._sidebar_collapsed else "Ocultar barra lateral"
        )

    def _toggle_sidebar(self) -> None:
        """Animate sidebar smoothly between expanded (228px) and icon-rail (72px)."""
        self._sidebar_collapsed = not self._sidebar_collapsed
        target_w = SIDEBAR_COLLAPSED_W if self._sidebar_collapsed else SIDEBAR_EXPANDED_W
        start_w = self._sidebar.width()

        if self._sidebar_collapsed:
            self._brand_text_wrap.setVisible(False)
            for hdr in self._section_headers:
                hdr.setVisible(False)
            self._admin_icon_lbl.setVisible(False)
            self._admin_title.setVisible(False)
            self._admin_sub.setVisible(False)
            self._admin_card_layout.setContentsMargins(6, 8, 6, 8)
            self._status_sub.setVisible(False)
        else:
            self._brand_text_wrap.setVisible(True)
            for hdr in self._section_headers:
                hdr.setVisible(True)
            self._admin_icon_lbl.setVisible(True)
            self._admin_title.setVisible(True)
            self._admin_sub.setVisible(True)
            self._admin_card_layout.setContentsMargins(10, 8, 10, 8)
            self._status_sub.setVisible(True)

        self._refresh_collapse_icon()
        self._update_sidebar_state()
        self._update_status_footer()

        anim_min = QPropertyAnimation(self._sidebar, b"minimumWidth", self)
        anim_min.setDuration(220)
        anim_min.setStartValue(start_w)
        anim_min.setEndValue(target_w)
        anim_min.setEasingCurve(QEasingCurve.Type.InOutCubic)

        anim_max = QPropertyAnimation(self._sidebar, b"maximumWidth", self)
        anim_max.setDuration(220)
        anim_max.setStartValue(start_w)
        anim_max.setEndValue(target_w)
        anim_max.setEasingCurve(QEasingCurve.Type.InOutCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(anim_min)
        group.addAnimation(anim_max)
        self._sidebar_anim = group
        group.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)

    def _navigate(self, view_key: str) -> None:
        """Navigate cleanly between Dashboard categories, History, Settings, and Legal."""
        if view_key != "settings" and self._preview_theme is not None:
            self._preview_theme = None
            self._apply_theme()

        self._active_view = view_key
        if view_key in _VIEW_TITLES:
            self._last_dashboard_view = view_key
            self._quick_filter = None
            self._dash_title.setText(_VIEW_TITLES[view_key])
            self._render_shortcut_cards()
            self._stack.setCurrentWidgetAnimated(self._dashboard_page)
        elif view_key == "history":
            self._render_history_cards()
            self._stack.setCurrentWidgetAnimated(self._history_page)
        elif view_key == "settings":
            self._settings_view.load_settings(
                self._settings,
                startup_active=self._is_startup_enabled_provider(),
            )
            self._stack.setCurrentWidgetAnimated(self._settings_view)
        elif view_key == "legal":
            self._legal_view.load_terms_state(self._settings)
            self._stack.setCurrentWidgetAnimated(self._legal_view)

        self._update_sidebar_state()

    def _handle_theme_preview(self, mode: ThemeMode) -> None:
        self._preview_theme = mode
        self._apply_theme()

    def _handle_settings_saved(self, updated: AppSettings) -> tuple[bool, str]:
        self._preview_theme = None
        return self._on_apply_settings(updated)

    def _return_to_dashboard(self) -> None:
        self._preview_theme = None
        self._apply_theme()
        self._navigate(self._last_dashboard_view)

    def _toggle_quick_theme(self) -> None:
        next_mode = ThemeMode.LIGHT if self._effective_theme == "dark" else ThemeMode.DARK
        self._on_quick_theme_switch(next_mode)

    def _dismiss_banner(self) -> None:
        self._banner_dismissed = True
        self._terms_banner.setVisible(False)

    def _on_search_changed(self, text: str) -> None:
        self._search_clear_btn.setVisible(bool(text.strip()))
        self._render_shortcut_cards()

    def _toggle_quick_filter(self, filter_key: str) -> None:
        self._quick_filter = None if self._quick_filter == filter_key else filter_key
        self._render_shortcut_cards()

    def _reset_filters(self) -> None:
        self._quick_filter = None
        self._search_input.clear()
        self._render_shortcut_cards()

    def _view_scoped_shortcuts(self) -> list[Shortcut]:
        if self._active_view in ("all", "history", "settings", "legal"):
            return list(self._shortcuts)
        return [sc for sc in self._shortcuts if sc.action.category.value == self._active_view]

    def _filtered_shortcuts(self) -> list[Shortcut]:
        query = self._search_input.text().strip().lower()
        results: list[Shortcut] = []
        for sc in self._view_scoped_shortcuts():
            if self._quick_filter == "system_group":
                if sc.action.category is not ActionCategory.SYSTEM:
                    continue
            elif self._quick_filter is not None:
                if sc.action.value != self._quick_filter:
                    continue

            if query:
                haystack = " ".join(
                    [
                        sc.hotkey,
                        format_hotkey_display(sc.hotkey),
                        sc.action.display_label,
                        sc.action.category.display_label,
                        sc.summary_target(),
                    ]
                ).lower()
                if query not in haystack:
                    continue
            results.append(sc)
        return results

    def _clear_layout(self, layout: QVBoxLayout | QHBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _render_summary_strip(self) -> None:
        self._clear_layout(self._summary_container)
        p = self._palette
        base_items = self._view_scoped_shortcuts()
        total = len(base_items)
        enabled_count = sum(1 for s in base_items if s.enabled)

        count_lbl = QLabel(f"{enabled_count}/{total} activos")
        count_lbl.setStyleSheet(f"font-size: 8.8pt; font-weight: 600; color: {p['muted']};")
        self._summary_container.addWidget(count_lbl)

        quick_specs = [
            (ActionType.MOVE.value, "{n} Mover", sum(1 for s in base_items if s.action is ActionType.MOVE)),
            (ActionType.COPY.value, "{n} Copiar", sum(1 for s in base_items if s.action is ActionType.COPY)),
            (ActionType.CREATE_FOLDER.value, "{n} Crear dir", sum(1 for s in base_items if s.action is ActionType.CREATE_FOLDER)),
            (ActionType.SYNC_FOLDERS.value, "{n} Syncer", sum(1 for s in base_items if s.action is ActionType.SYNC_FOLDERS)),
            (ActionType.RUN_PROGRAM.value, "{n} Programa", sum(1 for s in base_items if s.action is ActionType.RUN_PROGRAM)),
            ("system_group", "{n} Sistema", sum(1 for s in base_items if s.action.category is ActionCategory.SYSTEM)),
        ]
        for key, fmt_text, count in quick_specs:
            if count <= 0:
                continue
            is_active = self._quick_filter == key
            pill = QPushButton(fmt_text.format(n=count))
            pill.setObjectName("QuickFilterBtn")
            pill.setProperty("active", "true" if is_active else "false")
            pill.setCursor(Qt.CursorShape.PointingHandCursor)
            pill.setToolTip(
                "Haz clic de nuevo para mostrar todos los atajos"
                if is_active
                else "Haz clic para filtrar rápidamente por este tipo"
            )
            pill.clicked.connect(lambda _c=False, fk=key: self._toggle_quick_filter(fk))
            self._summary_container.addWidget(pill)

        if self._conflicts:
            warn_lbl = QLabel(f"{len(self._conflicts)} conflicto(s)")
            warn_lbl.setStyleSheet(
                f"color: {p.get('warning', p['accent'])}; font-size: 8.5pt; font-weight: 600; padding-left: 6px;"
            )
            self._summary_container.addWidget(warn_lbl)

    def _render_shortcut_cards(self) -> None:
        self._clear_layout(self._cards_layout)
        self._render_summary_strip()

        enabled_all = sum(1 for s in self._shortcuts if s.enabled)
        word = "atajo activo" if enabled_all == 1 else "atajos activos"
        self._active_pill.setText(f"{enabled_all} {word}")
        self._terms_banner.setVisible(not self._settings.terms_accepted and not self._banner_dismissed)
        self._undo_dash_btn.setVisible(self._can_undo_move)
        self._global_confirm_sw.set_checked_silent(self._settings.confirm_all_actions)

        visible = self._filtered_shortcuts()
        if not visible:
            self._cards_layout.addWidget(self._build_empty_card())
            self._cards_layout.addStretch(1)
            return

        for sc in visible:
            self._cards_layout.addWidget(self._build_shortcut_card(sc))
        self._cards_layout.addStretch(1)

    def _build_shortcut_card(self, shortcut: Shortcut) -> QFrame:
        """Delegate shortcut card rendering to ``ui.views.shortcut_card``."""
        return build_shortcut_card(
            self,
            shortcut,
            palette=self._palette,
            is_dark=self._effective_theme == "dark",
            conflict_msg=self._conflicts.get(shortcut.id),
            on_toggle_enabled=self._on_toggle_shortcut_enabled,
            on_toggle_action=self._on_toggle_action,
            on_toggle_confirm=self._on_toggle_shortcut_confirm,
            on_open_folder=self._on_open_folder,
            on_open_syncer=self._on_open_syncer,
            on_test_program=self._on_test_program,
            on_edit=self._open_edit_dialog,
            on_delete=self._confirm_delete,
        )

    def _build_empty_card(self) -> QFrame:
        has_filter = bool(self._search_input.text().strip()) or self._quick_filter is not None
        return build_empty_card(
            palette=self._palette,
            has_filter=has_filter,
            on_reset_filters=self._reset_filters,
            on_create_shortcut=self._open_create_dialog,
        )

    def _render_history_cards(self) -> None:
        self._clear_layout(self._history_layout)
        self._undo_hist_btn.setVisible(self._can_undo_move)
        self._clear_hist_btn.setVisible(bool(self._history))
        populate_history_cards(self._history_layout, self._history, self._palette)

    def _update_sidebar_state(self) -> None:
        counts = {
            "all": len(self._shortcuts),
            ActionCategory.FILES.value: sum(
                1 for s in self._shortcuts if s.action.category is ActionCategory.FILES
            ),
            ActionCategory.PROGRAM.value: sum(
                1 for s in self._shortcuts if s.action.category is ActionCategory.PROGRAM
            ),
            ActionCategory.SYSTEM.value: sum(
                1 for s in self._shortcuts if s.action.category is ActionCategory.SYSTEM
            ),
            "history": len(self._history),
        }
        for key, btn in self._nav_buttons.items():
            btn.set_nav_state(
                active=self._active_view == key,
                badge_count=counts.get(key),
                collapsed=self._sidebar_collapsed,
            )

    def _update_status_footer(self) -> None:
        p = self._palette
        is_admin = self._is_admin_provider() if self._is_admin_provider is not None else False
        self._always_admin_sw.set_checked_silent(self._settings.always_run_as_admin)
        shield_color = p["status_active"] if is_admin else p["muted"]
        self._admin_icon_lbl.setPixmap(create_vector_icon("shield", shield_color, 15).pixmap(15, 15))
        self._admin_title.setStyleSheet(
            f"font-size: 8.8pt; font-weight: 600; color: {p['fg']};"
        )
        if is_admin and self._settings.always_run_as_admin:
            self._admin_sub.setText("   Ejecutando como Admin")
            self._admin_sub.setStyleSheet(
                f"font-size: 7.8pt; font-weight: 600; color: {p['status_active']};"
            )
        elif is_admin:
            self._admin_sub.setText("   Admin (solo esta sesión)")
            self._admin_sub.setStyleSheet(
                f"font-size: 7.8pt; font-weight: 500; color: {p['muted']};"
            )
        else:
            self._admin_sub.setText("   Modo estándar")
            self._admin_sub.setStyleSheet(f"font-size: 7.8pt; color: {p['muted']};")

        enabled_count = sum(1 for s in self._shortcuts if s.enabled)
        if self._sidebar_collapsed:
            dot_color = p["status_paused"] if self._paused else p["status_active"]
            self._status_title.setText("●")
            self._status_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._status_title.setStyleSheet(f"font-size: 13pt; color: {dot_color};")
            return

        self._status_title.setAlignment(Qt.AlignmentFlag.AlignLeft)
        if self._paused:
            self._status_title.setText("●  Atajos pausados")
            self._status_title.setStyleSheet(
                f"font-size: 9pt; font-weight: 700; color: {p['status_paused']};"
            )
            self._status_sub.setText("   Haz clic para reanudar")
        else:
            self._status_title.setText("●  Atajos activos")
            self._status_title.setStyleSheet(
                f"font-size: 9pt; font-weight: 700; color: {p['status_active']};"
            )
            self._status_sub.setText(f"   ({enabled_count} en ejecución)")
        self._status_sub.setStyleSheet(f"font-size: 8pt; color: {p['muted']};")

    def set_state(
        self,
        shortcuts: Sequence[Shortcut],
        settings: AppSettings | None = None,
        conflicts: dict[str, str] | None = None,
        paused: bool | None = None,
        history: Sequence[ActivityEntry] | None = None,
        can_undo_move: bool | None = None,
    ) -> None:
        """Synchronize the main window with updated shortcuts, settings, conflicts, and history."""
        self._shortcuts = list(shortcuts)
        if conflicts is not None:
            self._conflicts = dict(conflicts)
        if paused is not None:
            self._paused = paused
        if history is not None:
            self._history = list(history)
        if can_undo_move is not None:
            self._can_undo_move = can_undo_move

        theme_changed = False
        if settings is not None:
            prev_effective = self._effective_theme
            self._settings = settings
            next_effective, _ = resolve_palette(settings.theme)
            theme_changed = next_effective != prev_effective
            self._legal_view.load_terms_state(settings)
            if self._syncer_window is not None:
                self._syncer_window.update_preferences(settings)

        if theme_changed:
            self._apply_theme()
        else:
            self._render_shortcut_cards()
            self._render_history_cards()

        self._update_sidebar_state()
        self._update_status_footer()

    def show_window(self) -> None:
        """Restore and raise the main window cleanly."""
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def allow_close(self) -> None:
        """Allow actual window destruction during full app shutdown."""
        self._allow_real_close = True

    def open_settings(self) -> None:
        self.show_window()
        self._navigate("settings")

    def open_legal(self, tab: str = "terms") -> None:
        self.show_window()
        self._legal_view.switch_tab(tab)
        self._navigate("legal")

    def open_syncer(
        self,
        on_sync_completed: Callable[[str, bool], None] | None = None,
    ) -> SyncerWindow:
        """Open or bring to front the Syncer dual-pane synchronization window."""
        if self._syncer_window is None:
            self._syncer_window = SyncerWindow(
                palette=self._palette,
                is_dark=self._effective_theme == "dark",
                settings=self._settings,
                on_sync_completed=on_sync_completed,
                parent=None,
            )
        else:
            self._syncer_window.update_preferences(self._settings)
            self._syncer_window.apply_theme(self._palette, self._effective_theme == "dark")
        self._syncer_window.showNormal()
        self._syncer_window.raise_()
        self._syncer_window.activateWindow()
        return self._syncer_window

    def close_syncer(self) -> None:
        """Close the Syncer window cleanly on full application shutdown."""
        if self._syncer_window is not None:
            self._syncer_window.close()
            self._syncer_window = None

    def show_warning(self, title: str, message: str) -> None:
        show_warning_message(self if self.isVisible() else None, title, message)

    def ask_action_confirmation(
        self,
        title: str,
        action_label: str,
        detail_message: str,
    ) -> bool:
        dialog = ActionConfirmationDialog(
            title=title,
            action_label=action_label,
            detail_message=detail_message,
            palette=self._palette,
            is_dark=self._effective_theme == "dark",
            parent=self if self.isVisible() else None,
        )
        dialog.exec()
        return dialog.confirmed

    def ask_file_conflict(self, conflict: ConflictInfo) -> ConflictDecision:
        """Display the centered file-system conflict modal (Overwrite / Rename / Skip / Cancel)."""
        dialog = FileConflictDialog(
            conflict=conflict,
            palette=self._palette,
            is_dark=self._effective_theme == "dark",
            parent=self if self.isVisible() else None,
        )
        dialog.exec()
        return dialog.decision

    def ask_file_in_use(self, lock_info: FileLockInfo) -> FileLockAction:
        """Display the centered file-in-use modal with Retry and Cancel actions."""
        dialog = FileInUseDialog(
            lock_info=lock_info,
            palette=self._palette,
            is_dark=self._effective_theme == "dark",
            parent=self if self.isVisible() else None,
        )
        dialog.exec()
        return dialog.decision

    def pick_destination_folder(self, title: str, initial_dir: str = "") -> str | None:
        """Open a centered File Explorer directory picker that shows both folders and all files."""
        return pick_directory_dialog(
            parent=None,
            title=title,
            initial_dir=initial_dir,
            palette=self._palette,
            is_dark=self._effective_theme == "dark",
            topmost=True,
        )

    def prompt_create_folder(self, parent_dir: str) -> tuple[str, bool] | None:
        """Open the topmost new-folder prompt and return ``(folder_name, open_after)``."""
        dialog = CreateFolderDialog(
            parent_dir=parent_dir,
            palette=self._palette,
            is_dark=self._effective_theme == "dark",
            parent=None,
        )
        dialog.raise_()
        dialog.activateWindow()
        if dialog.exec() == int(CreateFolderDialog.DialogCode.Accepted) and dialog.folder_name:
            return dialog.folder_name, dialog.open_after_create
        return None

    def create_transfer_progress_dialog(
        self,
        action: ActionType,
        source_summary: str,
        destination: str,
        item_count: int,
        cancel_event: threading.Event,
    ) -> TransferProgressDialog:
        """Create and show a File Explorer-style live transfer progress dialog."""
        dialog = TransferProgressDialog(
            action=action,
            source_summary=source_summary,
            destination=destination,
            item_count=item_count,
            cancel_event=cancel_event,
            palette=self._palette,
            is_dark=self._effective_theme == "dark",
            parent=None,
        )
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def _open_create_dialog(self) -> None:
        dialog = ShortcutDialog(
            existing_shortcuts=self._shortcuts,
            palette=self._palette,
            is_dark=self._effective_theme == "dark",
            editing_shortcut=None,
            parent=self,
        )
        if dialog.exec() == int(ShortcutDialog.DialogCode.Accepted) and dialog.result_shortcut:
            self._on_add_or_update(dialog.result_shortcut)

    def _open_edit_dialog(self, shortcut: Shortcut) -> None:
        dialog = ShortcutDialog(
            existing_shortcuts=self._shortcuts,
            palette=self._palette,
            is_dark=self._effective_theme == "dark",
            editing_shortcut=shortcut,
            parent=self,
        )
        if dialog.exec() == int(ShortcutDialog.DialogCode.Accepted) and dialog.result_shortcut:
            self._on_add_or_update(dialog.result_shortcut)

    def _confirm_delete(self, shortcut: Shortcut) -> None:
        display = format_hotkey_display(shortcut.hotkey)
        if ask_question_message(
            self,
            "Eliminar atajo",
            f"¿Deseas eliminar el atajo {display} ({shortcut.action.display_label})?",
            default_yes=False,
        ):
            self._on_delete(shortcut.id)

    @staticmethod
    def _target_exists_safely(shortcut: Shortcut) -> bool:
        try:
            path = Path(shortcut.destination)
            if shortcut.action.supports_folder_target:
                return path.exists() and path.is_dir()
            return (not path.is_absolute()) or path.exists()
        except OSError:
            return False

    def closeEvent(self, event: QCloseEvent) -> None:
        """Minimize to System Tray when closing the window unless shutting down."""
        if self._allow_real_close:
            event.accept()
            return
        event.ignore()
        self.hide()
        self._on_minimize_to_tray()

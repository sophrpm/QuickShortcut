"""Shortcut card and empty-state card builders for the QuickShortcut dashboard."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.config.models import ActionType, Shortcut
from src.shared.hotkeys import format_hotkey_display
from src.ui.components import (
    AnimatedToggleSwitch,
    ElidedPathLabel,
    show_warning_message,
)
from src.ui.theme import create_vector_icon

ACTION_VISUALS: dict[ActionType, tuple[str, str]] = {
    ActionType.MOVE: ("Mover", "move_bg"),
    ActionType.COPY: ("Copiar", "copy_bg"),
    ActionType.CREATE_FOLDER: ("Crear dir", "folder_bg"),
    ActionType.SYNC_FOLDERS: ("Syncer", "sync_bg"),
    ActionType.RUN_PROGRAM: ("Programa", "program_bg"),
    ActionType.CLOSE_WINDOW: ("Cerrar", "window_bg"),
    ActionType.SYSTEM_RESTART: ("Reiniciar", "power_bg"),
    ActionType.SYSTEM_SHUTDOWN: ("Apagar", "power_bg"),
    ActionType.SYSTEM_SLEEP: ("Suspender", "lock_bg"),
    ActionType.SYSTEM_LOCK: ("Bloquear", "lock_bg"),
}


def target_exists_safely(shortcut: Shortcut) -> bool:
    """Safely check whether a configured folder or executable target currently exists."""
    target = shortcut.destination.strip()
    if not target:
        return False
    path = Path(target)
    if not path.is_absolute():
        return True
    try:
        return path.exists()
    except OSError:
        return False


def build_shortcut_card(
    parent: QWidget,
    shortcut: Shortcut,
    *,
    palette: dict[str, str],
    is_dark: bool,
    conflict_msg: str | None,
    on_toggle_enabled: Callable[[str, bool], None],
    on_toggle_action: Callable[[str], None],
    on_toggle_confirm: Callable[[str, bool], None],
    on_open_folder: Callable[[str], None],
    on_open_syncer: Callable[[], None] | None,
    on_test_program: Callable[[Shortcut], None],
    on_edit: Callable[[Shortcut], None],
    on_delete: Callable[[Shortcut], None],
) -> QFrame:
    """Build a strictly grid-aligned, hover-reactive PySide6 shortcut card."""
    p = palette
    is_enabled = shortcut.enabled

    card = QFrame()
    card.setObjectName("ShortcutCard")
    card.setProperty("inactive", "true" if not is_enabled else "false")
    card.setProperty("conflict", "true" if conflict_msg else "false")

    grid = QGridLayout(card)
    grid.setContentsMargins(12, 8, 12, 8)
    grid.setHorizontalSpacing(10)
    grid.setColumnMinimumWidth(0, 92)
    grid.setColumnMinimumWidth(1, 176)
    grid.setColumnMinimumWidth(2, 96)
    grid.setColumnStretch(3, 1)

    # Col 0: Active Switch + State Label
    col0 = QHBoxLayout()
    col0.setSpacing(7)
    active_sw = AnimatedToggleSwitch(
        checked=is_enabled,
        on_color=p["switch_on"],
        off_color=p["switch_off"],
        thumb_color=p["switch_thumb"],
        width=36,
        height=19,
        tooltip="Activar o pausar este atajo sin eliminarlo",
    )
    active_sw.toggled_value.connect(lambda val, sid=shortcut.id: on_toggle_enabled(sid, val))
    col0.addWidget(active_sw)

    state_lbl = QLabel("Activo" if is_enabled else "Inactivo")
    state_lbl.setStyleSheet(
        f"font-size: 8.5pt; font-weight: {'500' if is_enabled else '400'};"
        f"color: {p['fg'] if is_enabled else p['dim_fg']};"
    )
    col0.addWidget(state_lbl)
    col0.addStretch()
    grid.addLayout(col0, 0, 0, Qt.AlignmentFlag.AlignVCenter)

    # Col 1: Uniform-Width Centered Hotkey Badge
    display_hotkey = format_hotkey_display(shortcut.hotkey)
    warn_col = p.get("warning", p["accent"])
    warn_soft = p.get("warning_soft", p["accent_soft"])
    warn_border = p.get("warning_border", p["accent_border"])
    hotkey_btn = QPushButton(f"! {display_hotkey}" if conflict_msg else display_hotkey)
    hotkey_btn.setFixedHeight(30)
    hotkey_btn.setMinimumWidth(172)
    hk_bg = (
        warn_soft
        if conflict_msg
        else (p["badge_bg"] if is_enabled else p["inactive_badge_bg"])
    )
    hk_fg = (
        warn_col
        if conflict_msg
        else (p["badge_fg"] if is_enabled else p["inactive_badge_fg"])
    )
    hk_border = warn_border if conflict_msg else p["badge_border"]
    hotkey_btn.setStyleSheet(
        f"background-color: {hk_bg}; color: {hk_fg}; border: 1px solid {hk_border};"
        "border-radius: 5px; font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 8.8pt;"
        "font-weight: 600; padding: 0px 8px;"
    )
    if conflict_msg:
        hotkey_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        hotkey_btn.setToolTip(conflict_msg)
        hotkey_btn.clicked.connect(
            lambda _c=False, msg=conflict_msg: show_warning_message(
                parent, "Conflicto de atajo global", msg
            )
        )
    else:
        hotkey_btn.setToolTip("Combinación global registrada")
    grid.addWidget(hotkey_btn, 0, 1, Qt.AlignmentFlag.AlignVCenter)

    # Col 2: Restrained Action Mode Pill / Direct Mover↔Copiar Toggle
    label_text, _bg_key = ACTION_VISUALS[shortcut.action]
    if shortcut.action.is_file_action:
        pill_bg = p["accent_soft"] if is_enabled else p["inactive_badge_bg"]
        pill_fg = p["accent"] if is_enabled else p["inactive_badge_fg"]
        pill_border = p["accent_border"] if is_enabled else p["border"]
        pill_hover = p["accent"] if is_enabled else p["hover"]
        pill_hover_fg = "#FFFFFF" if is_enabled else p["fg"]
        mode_widget: QWidget = QPushButton(f"⇄ {label_text}")
        mode_widget.setFixedSize(94, 30)
        mode_widget.setCursor(Qt.CursorShape.PointingHandCursor)
        mode_widget.setToolTip("Haz clic para alternar entre Mover y Copiar")
        mode_widget.setStyleSheet(
            f"QPushButton {{ background-color: {pill_bg}; color: {pill_fg}; "
            f"border: 1px solid {pill_border}; border-radius: 5px; font-size: 8.5pt; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {pill_hover}; color: {pill_hover_fg}; border-color: {pill_hover}; }}"
        )
        mode_widget.clicked.connect(lambda _c=False, sid=shortcut.id: on_toggle_action(sid))  # type: ignore[attr-defined]
    else:
        pill_bg = p["surface_alt"] if is_enabled else p["inactive_badge_bg"]
        pill_fg = p["fg"] if is_enabled else p["inactive_badge_fg"]
        lbl = QLabel(label_text)
        lbl.setFixedSize(94, 30)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setToolTip(shortcut.action.description)
        lbl.setStyleSheet(
            f"background-color: {pill_bg}; color: {pill_fg}; border: 1px solid {p['border']};"
            "border-radius: 5px; font-size: 8.5pt; font-weight: 500;"
        )
        mode_widget = lbl
    grid.addWidget(mode_widget, 0, 2, Qt.AlignmentFlag.AlignVCenter)

    # Col 3: Flexible Recessed Path Box with ElidedPathLabel + Auto Full Tooltip
    path_box = QFrame()
    path_box.setObjectName("PathBox")
    path_box.setFixedHeight(32)
    pb_row = QHBoxLayout(path_box)
    pb_row.setContentsMargins(10, 0, 10, 0)
    pb_row.setSpacing(7)

    icon_kind = (
        "sync"
        if shortcut.action is ActionType.SYNC_FOLDERS
        else (
            "folder"
            if shortcut.action.supports_folder_target
            else ("program" if shortcut.action is ActionType.RUN_PROGRAM else "system")
        )
    )
    lead_icon = QLabel()
    lead_icon.setFixedSize(14, 14)
    lead_icon.setPixmap(
        create_vector_icon(icon_kind, p["muted"] if is_enabled else p["dim_fg"], 14).pixmap(14, 14)
    )
    pb_row.addWidget(lead_icon)

    full_text = shortcut.summary_target()
    text_color = p["fg"] if is_enabled else p["dim_fg"]
    if (
        shortcut.action.requires_target
        and not shortcut.ask_destination
        and not target_exists_safely(shortcut)
    ):
        full_text = f"{full_text} (no disponible)"
        text_color = warn_col if is_enabled else p["dim_fg"]
    elif shortcut.ask_destination:
        text_color = p["accent"] if is_enabled else p["dim_fg"]

    elided_lbl = ElidedPathLabel(full_text)
    elided_lbl.setStyleSheet(f"font-size: 9pt; color: {text_color};")
    pb_row.addWidget(elided_lbl, 1)
    grid.addWidget(path_box, 0, 3, Qt.AlignmentFlag.AlignVCenter)

    # Col 4: Confirm Switch + Semantic Action Buttons
    col4 = QHBoxLayout()
    col4.setSpacing(6)

    confirm_lbl = QLabel("Confirmar")
    confirm_lbl.setStyleSheet(
        f"font-size: 8.5pt; color: {p['muted'] if is_enabled else p['dim_fg']};"
    )
    col4.addWidget(confirm_lbl)

    confirm_sw = AnimatedToggleSwitch(
        checked=shortcut.require_confirmation,
        on_color=p["switch_on"],
        off_color=p["switch_off"],
        thumb_color=p["switch_thumb"],
        width=38,
        height=20,
        tooltip="Mostrar ventana de confirmación antes de ejecutar este atajo",
    )
    confirm_sw.toggled_value.connect(lambda val, sid=shortcut.id: on_toggle_confirm(sid, val))
    col4.addWidget(confirm_sw)
    col4.addSpacing(8)

    if shortcut.action.supports_folder_target and shortcut.destination.strip():
        open_btn = QPushButton("Abrir")
        open_btn.setObjectName("RowOpenBtn")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.setIcon(create_vector_icon("folder", p["open_fg"], 14))
        open_btn.setIconSize(QSize(14, 14))
        open_btn.setToolTip("Abrir carpeta destino en el Explorador de Windows")
        open_btn.clicked.connect(lambda _c=False, path=shortcut.destination: on_open_folder(path))
        col4.addWidget(open_btn)
    elif shortcut.action is ActionType.SYNC_FOLDERS and on_open_syncer is not None:
        sync_btn = QPushButton("Abrir")
        sync_btn.setObjectName("RowOpenBtn")
        sync_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sync_btn.setIcon(create_vector_icon("sync", p["open_fg"], 14))
        sync_btn.setIconSize(QSize(14, 14))
        sync_btn.setToolTip("Abrir Syncer ahora")
        sync_btn.clicked.connect(lambda _c=False: on_open_syncer())
        col4.addWidget(sync_btn)
    elif shortcut.action is ActionType.RUN_PROGRAM:
        run_btn = QPushButton("Ejecutar")
        run_btn.setObjectName("RowOpenBtn")
        run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        run_btn.setIcon(create_vector_icon("program", p["open_fg"], 13))
        run_btn.setIconSize(QSize(13, 13))
        run_btn.setToolTip("Probar ejecución del programa")
        run_btn.clicked.connect(lambda _c=False, sc=shortcut: on_test_program(sc))
        col4.addWidget(run_btn)

    edit_btn = QPushButton("Editar")
    edit_btn.setObjectName("RowEditBtn")
    edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    edit_btn.setIcon(create_vector_icon("edit", p["edit_fg"], 14))
    edit_btn.setIconSize(QSize(14, 14))
    edit_btn.setToolTip("Editar este atajo")
    edit_btn.clicked.connect(lambda _c=False, sc=shortcut: on_edit(sc))
    col4.addWidget(edit_btn)

    del_btn = QPushButton("Eliminar")
    del_btn.setObjectName("RowDeleteBtn")
    del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    del_btn.setIcon(create_vector_icon("trash", p["delete_fg"], 14))
    del_btn.setIconSize(QSize(14, 14))
    del_btn.setToolTip("Eliminar este atajo")
    del_btn.clicked.connect(lambda _c=False, sc=shortcut: on_delete(sc))
    col4.addWidget(del_btn)

    grid.addLayout(col4, 0, 4, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return card


def build_empty_card(
    *,
    palette: dict[str, str],
    has_filter: bool,
    on_reset_filters: Callable[[], None],
    on_create_shortcut: Callable[[], None],
) -> QFrame:
    """Build the dashboard empty-state or no-search-matches card."""
    p = palette
    card = QFrame()
    card.setObjectName("SurfaceCard")
    box = QVBoxLayout(card)
    box.setContentsMargins(28, 48, 28, 48)
    box.setAlignment(Qt.AlignmentFlag.AlignCenter)
    box.setSpacing(8)

    title = QLabel(
        "No se encontraron coincidencias"
        if has_filter
        else "Aún no tienes atajos en esta vista"
    )
    title.setStyleSheet("font-size: 13pt; font-weight: 700;")
    title.setAlignment(Qt.AlignmentFlag.AlignCenter)

    sub = QLabel(
        "Prueba con otro término de búsqueda o desactiva el filtro activo."
        if has_filter
        else "Crea un nuevo atajo para mover/copiar archivos, abrir programas o controlar Windows."
    )
    sub.setStyleSheet(f"color: {p['muted']}; font-size: 9.5pt;")
    sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

    box.addWidget(title)
    box.addWidget(sub)
    box.addSpacing(8)

    if has_filter:
        btn = QPushButton("Mostrar todos")
        btn.setObjectName("SecondaryBtn")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(on_reset_filters)
    else:
        btn = QPushButton("Nuevo atajo")
        btn.setObjectName("PrimaryBtn")
        btn.setIcon(create_vector_icon("plus", "#FFFFFF", 14))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(on_create_shortcut)
    box.addWidget(btn, 0, Qt.AlignmentFlag.AlignCenter)
    return card

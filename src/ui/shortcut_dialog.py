"""PySide6 modal dialog for creating and editing global shortcuts with ComboBox selector."""

from __future__ import annotations

import ctypes
from pathlib import Path
from typing import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.config.models import ActionType, Shortcut
from src.core.hotkey_manager import (
    DuplicateHotkeyError,
    InvalidHotkeyError,
    format_hotkey_display,
    normalize_hotkey,
    suggest_next_hotkey,
    validate_unique_hotkey,
)
from src.ui.widgets import (
    AnimatedToggleSwitch,
    apply_windows_titlebar_theme,
    build_stylesheet,
)

_VK_SHIFT = 0x10
_VK_CONTROL = 0x11
_VK_MENU = 0x12
_VK_LWIN = 0x5B
_VK_RWIN = 0x5C

_MODIFIER_QT_KEYS = {
    Qt.Key.Key_Control,
    Qt.Key.Key_Shift,
    Qt.Key.Key_Alt,
    Qt.Key.Key_AltGr,
    Qt.Key.Key_Meta,
}

_QT_SPECIAL_KEYS: dict[int, str] = {
    int(Qt.Key.Key_Space): "Space",
    int(Qt.Key.Key_Tab): "Tab",
    int(Qt.Key.Key_Return): "Enter",
    int(Qt.Key.Key_Enter): "Enter",
    int(Qt.Key.Key_Backspace): "Backspace",
    int(Qt.Key.Key_Delete): "Delete",
    int(Qt.Key.Key_Insert): "Insert",
    int(Qt.Key.Key_Home): "Home",
    int(Qt.Key.Key_End): "End",
    int(Qt.Key.Key_PageUp): "PageUp",
    int(Qt.Key.Key_PageDown): "PageDown",
    int(Qt.Key.Key_Up): "Up",
    int(Qt.Key.Key_Down): "Down",
    int(Qt.Key.Key_Left): "Left",
    int(Qt.Key.Key_Right): "Right",
}


class HotkeyCaptureEdit(QLineEdit):
    """Interactive ``QLineEdit`` capturing Windows modifier + virtual-key combinations."""

    hotkey_captured = Signal(str)
    capture_hint = Signal(str, bool)

    def __init__(self, initial_hotkey: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._current_hotkey = initial_hotkey
        self.setObjectName("HotkeyCapture")
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setText(format_hotkey_display(initial_hotkey))

    def set_hotkey(self, hotkey: str) -> None:
        self._current_hotkey = hotkey
        self.setText(format_hotkey_display(hotkey))

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        self.capture_hint.emit("Presiona ahora la combinación deseada (ej. Ctrl + Alt + 1)...", True)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        self.setText(format_hotkey_display(self._current_hotkey))
        self.capture_hint.emit(
            "Haz clic en el recuadro y presiona la combinación deseada (ej. Ctrl + Alt + 1).",
            False,
        )

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        modifiers = self._detect_modifiers(event)

        if key in _MODIFIER_QT_KEYS:
            if modifiers:
                self.setText(" + ".join(modifiers) + " + ...")
            event.accept()
            return

        if key == int(Qt.Key.Key_Escape) and not modifiers:
            self.clearFocus()
            event.accept()
            return

        main_key = self._extract_main_key(event)
        if main_key is None:
            self.capture_hint.emit("Tecla no soportada. Usa letras, números o F1-F12.", True)
            event.accept()
            return

        if not modifiers:
            self.capture_hint.emit(
                "Incluye al menos un modificador (Ctrl, Alt, Shift o Win).",
                True,
            )
            event.accept()
            return

        try:
            normalized = normalize_hotkey("+".join([*modifiers, main_key]))
        except InvalidHotkeyError as exc:
            self.capture_hint.emit(str(exc), True)
            event.accept()
            return

        self._current_hotkey = normalized
        self.setText(format_hotkey_display(normalized))
        self.hotkey_captured.emit(normalized)
        event.accept()

    @staticmethod
    def _detect_modifiers(event: QKeyEvent) -> list[str]:
        qt_mods = event.modifiers()
        user32 = ctypes.windll.user32

        ctrl_down = bool(qt_mods & Qt.KeyboardModifier.ControlModifier) or bool(
            user32.GetAsyncKeyState(_VK_CONTROL) & 0x8000
        )
        shift_down = bool(qt_mods & Qt.KeyboardModifier.ShiftModifier) or bool(
            user32.GetAsyncKeyState(_VK_SHIFT) & 0x8000
        )
        alt_down = bool(qt_mods & Qt.KeyboardModifier.AltModifier) or bool(
            user32.GetAsyncKeyState(_VK_MENU) & 0x8000
        )
        win_down = (
            bool(qt_mods & Qt.KeyboardModifier.MetaModifier)
            or bool(user32.GetAsyncKeyState(_VK_LWIN) & 0x8000)
            or bool(user32.GetAsyncKeyState(_VK_RWIN) & 0x8000)
        )

        mods: list[str] = []
        if ctrl_down:
            mods.append("Ctrl")
        if shift_down:
            mods.append("Shift")
        if alt_down:
            mods.append("Alt")
        if win_down:
            mods.append("Win")
        return mods

    @staticmethod
    def _extract_main_key(event: QKeyEvent) -> str | None:
        vk = int(event.nativeVirtualKey())
        if 0x30 <= vk <= 0x39:
            return chr(vk)
        if 0x41 <= vk <= 0x5A:
            return chr(vk)
        if 0x70 <= vk <= 0x87:
            return f"F{vk - 0x70 + 1}"

        qt_key = int(event.key())
        if qt_key in _QT_SPECIAL_KEYS:
            return _QT_SPECIAL_KEYS[qt_key]

        text = event.text().strip()
        if len(text) == 1 and text.isalnum():
            return text.upper()
        return None


class ShortcutDialog(QDialog):
    """Modal PySide6 dialog using a styled ``QComboBox`` for selecting shortcut functions."""

    def __init__(
        self,
        existing_shortcuts: Sequence[Shortcut],
        palette: dict[str, str],
        is_dark: bool = False,
        editing_shortcut: Shortcut | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._existing_shortcuts = list(existing_shortcuts)
        self._editing_shortcut = editing_shortcut
        self._palette = palette
        self._result_shortcut: Shortcut | None = None
        self._user_touched_confirm = editing_shortcut is not None

        initial_hotkey = (
            editing_shortcut.hotkey
            if editing_shortcut is not None
            else suggest_next_hotkey(s.hotkey for s in existing_shortcuts)
        )
        initial_action = (
            editing_shortcut.action if editing_shortcut is not None else ActionType.MOVE
        )
        initial_destination = (
            editing_shortcut.destination if editing_shortcut is not None else ""
        )
        initial_arguments = (
            editing_shortcut.arguments if editing_shortcut is not None else ""
        )
        initial_confirm = (
            editing_shortcut.require_confirmation
            if editing_shortcut is not None
            else initial_action.default_require_confirmation
        )
        initial_ask_dest = (
            editing_shortcut.ask_destination
            if editing_shortcut is not None
            else False
        )
        self._enabled = editing_shortcut.enabled if editing_shortcut is not None else True

        self._hotkey_raw = initial_hotkey
        self._selected_action = initial_action
        self._ask_destination = initial_ask_dest and initial_action.supports_folder_target
        self._require_confirm = initial_confirm

        self.setWindowTitle("Editar atajo" if editing_shortcut else "Nuevo atajo")
        self.setModal(True)
        self.setMinimumWidth(600)
        self.setStyleSheet(build_stylesheet(palette))

        self._build_ui(initial_destination, initial_arguments)
        self._sync_action_ui()
        self._refresh_hotkey_validation()
        apply_windows_titlebar_theme(self, is_dark)

    @property
    def result_shortcut(self) -> Shortcut | None:
        """Return the validated ``Shortcut`` if saved, or ``None`` if cancelled."""
        return self._result_shortcut

    def _build_ui(self, initial_dest: str, initial_args: str) -> None:
        p = self._palette
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 22, 24, 20)
        outer.setSpacing(14)

        heading = QLabel(
            "Editar atajo global" if self._editing_shortcut else "Crear nuevo atajo global"
        )
        heading.setStyleSheet("font-size: 15pt; font-weight: 700;")
        outer.addWidget(heading)

        # --- Card 1: Hotkey Capture ---
        hk_card = QFrame()
        hk_card.setObjectName("SurfaceCard")
        hk_layout = QVBoxLayout(hk_card)
        hk_layout.setContentsMargins(18, 14, 18, 14)
        hk_layout.setSpacing(8)

        hk_title = QLabel("Combinación de teclas")
        hk_title.setStyleSheet("font-size: 9.5pt; font-weight: 700;")
        hk_layout.addWidget(hk_title)

        cap_row = QHBoxLayout()
        cap_row.setSpacing(10)
        self._capture_edit = HotkeyCaptureEdit(self._hotkey_raw)
        self._capture_edit.hotkey_captured.connect(self._on_hotkey_captured)
        self._capture_edit.capture_hint.connect(self._on_capture_hint)
        cap_row.addWidget(self._capture_edit, 1)

        capture_btn = QPushButton("Capturar")
        capture_btn.setObjectName("SecondaryBtn")
        capture_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        capture_btn.clicked.connect(self._capture_edit.setFocus)
        cap_row.addWidget(capture_btn)
        hk_layout.addLayout(cap_row)

        self._hint_lbl = QLabel(
            "Haz clic en el recuadro y presiona la combinación deseada (ej. Ctrl + Alt + 1)."
        )
        self._hint_lbl.setWordWrap(True)
        self._hint_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 8.5pt;")
        hk_layout.addWidget(self._hint_lbl)

        self._validation_lbl = QLabel()
        self._validation_lbl.setStyleSheet("font-size: 8.8pt; font-weight: 600;")
        hk_layout.addWidget(self._validation_lbl)
        outer.addWidget(hk_card)

        # --- Card 2: Function ComboBox Selector ---
        fn_card = QFrame()
        fn_card.setObjectName("SurfaceCard")
        fn_layout = QVBoxLayout(fn_card)
        fn_layout.setContentsMargins(18, 14, 18, 14)
        fn_layout.setSpacing(8)

        fn_title = QLabel("Función del atajo")
        fn_title.setStyleSheet("font-size: 9.5pt; font-weight: 700;")
        fn_layout.addWidget(fn_title)

        self._action_combo = QComboBox()
        self._action_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        for action_type in (
            ActionType.MOVE,
            ActionType.COPY,
            ActionType.CREATE_FOLDER,
            ActionType.RUN_PROGRAM,
            ActionType.CLOSE_WINDOW,
            ActionType.SYSTEM_RESTART,
            ActionType.SYSTEM_SHUTDOWN,
            ActionType.SYSTEM_SLEEP,
            ActionType.SYSTEM_LOCK,
        ):
            self._action_combo.addItem(action_type.combo_label, action_type.value)
        idx = self._find_combo_index(self._selected_action)
        if idx >= 0:
            self._action_combo.setCurrentIndex(idx)
        self._action_combo.currentIndexChanged.connect(self._on_combo_changed)
        fn_layout.addWidget(self._action_combo)

        self._action_desc_lbl = QLabel(self._selected_action.description)
        self._action_desc_lbl.setWordWrap(True)
        self._action_desc_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 8.8pt;")
        fn_layout.addWidget(self._action_desc_lbl)
        outer.addWidget(fn_card)

        # --- Card 3: Adaptive Target Section (Stacked) ---
        target_card = QFrame()
        target_card.setObjectName("SurfaceCard")
        tc_layout = QVBoxLayout(target_card)
        tc_layout.setContentsMargins(18, 14, 18, 14)

        self._target_stack = QStackedWidget()

        # Page 0: Directory Target (Fixed Path or Open File Explorer Toggle)
        file_page = QWidget()
        fp_layout = QVBoxLayout(file_page)
        fp_layout.setContentsMargins(0, 0, 0, 0)
        fp_layout.setSpacing(8)

        self._fp_title = QLabel("Carpeta destino")
        self._fp_title.setStyleSheet("font-size: 9.5pt; font-weight: 700;")
        fp_layout.addWidget(self._fp_title)

        ask_row = QHBoxLayout()
        ask_row.setSpacing(10)
        self._ask_lbl = QLabel("Abrir Explorador para elegir carpeta destino al presionar el atajo")
        self._ask_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 8.8pt;")
        ask_row.addWidget(self._ask_lbl, 1)
        self._ask_dest_sw = AnimatedToggleSwitch(
            checked=self._ask_destination,
            on_color=p["switch_on"],
            off_color=p["switch_off"],
            thumb_color=p["switch_thumb"],
            width=42,
            height=22,
        )
        self._ask_dest_sw.toggled_value.connect(self._on_ask_dest_toggled)
        ask_row.addWidget(self._ask_dest_sw)
        fp_layout.addLayout(ask_row)

        fp_row = QHBoxLayout()
        fp_row.setSpacing(10)
        self._dir_edit = QLineEdit(
            initial_dest if self._selected_action.supports_folder_target else ""
        )
        self._dir_edit.setPlaceholderText(r"Ej. D:\Proyectos\Documentos")
        fp_row.addWidget(self._dir_edit, 1)

        browse_dir_btn = QPushButton("Examinar...")
        browse_dir_btn.setObjectName("SecondaryBtn")
        browse_dir_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_dir_btn.clicked.connect(self._browse_directory)
        fp_row.addWidget(browse_dir_btn)
        fp_layout.addLayout(fp_row)
        self._target_stack.addWidget(file_page)

        # Page 1: Program Launcher + Optional Arguments
        prog_page = QWidget()
        pp_layout = QVBoxLayout(prog_page)
        pp_layout.setContentsMargins(0, 0, 0, 0)
        pp_layout.setSpacing(8)

        pp_title = QLabel("Programa, ejecutable o script")
        pp_title.setStyleSheet("font-size: 9.5pt; font-weight: 700;")
        pp_layout.addWidget(pp_title)

        pp_row = QHBoxLayout()
        pp_row.setSpacing(10)
        self._prog_edit = QLineEdit(
            initial_dest if self._selected_action is ActionType.RUN_PROGRAM else ""
        )
        self._prog_edit.setPlaceholderText(r"Ej. C:\Program Files\App\app.exe")
        pp_row.addWidget(self._prog_edit, 1)

        browse_prog_btn = QPushButton("Examinar...")
        browse_prog_btn.setObjectName("SecondaryBtn")
        browse_prog_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_prog_btn.clicked.connect(self._browse_program)
        pp_row.addWidget(browse_prog_btn)
        pp_layout.addLayout(pp_row)

        args_lbl = QLabel("Argumentos opcionales (ej. --incognito o ruta de archivo)")
        args_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 8.5pt;")
        pp_layout.addWidget(args_lbl)

        self._args_edit = QLineEdit(initial_args)
        self._args_edit.setPlaceholderText("Opcional")
        pp_layout.addWidget(self._args_edit)
        self._target_stack.addWidget(prog_page)

        # Page 2: Global System / Window Command Info
        sys_page = QWidget()
        sp_layout = QVBoxLayout(sys_page)
        sp_layout.setContentsMargins(0, 0, 0, 0)
        info_box = QFrame()
        info_box.setObjectName("InfoBanner")
        ib_layout = QHBoxLayout(info_box)
        ib_layout.setContentsMargins(14, 12, 14, 12)
        info_lbl = QLabel(
            "ℹ  Este comando actúa globalmente en Windows y no requiere seleccionar carpeta ni programa."
        )
        info_lbl.setWordWrap(True)
        info_lbl.setStyleSheet(f"color: {p['info_fg']}; font-size: 9pt; font-weight: 600;")
        ib_layout.addWidget(info_lbl)
        sp_layout.addWidget(info_box)
        self._target_stack.addWidget(sys_page)

        tc_layout.addWidget(self._target_stack)
        outer.addWidget(target_card)

        # --- Card 4: Confirmation Window Toggle ---
        confirm_card = QFrame()
        confirm_card.setObjectName("SurfaceCard")
        cc_row = QHBoxLayout(confirm_card)
        cc_row.setContentsMargins(18, 12, 18, 12)
        cc_row.setSpacing(14)

        cc_text = QVBoxLayout()
        cc_text.setSpacing(2)
        cc_title = QLabel("Ventana de confirmación")
        cc_title.setStyleSheet("font-size: 9.5pt; font-weight: 700;")
        cc_sub = QLabel("Muestra una ventana de confirmación visual antes de ejecutar este atajo.")
        cc_sub.setStyleSheet(f"color: {p['muted']}; font-size: 8.5pt;")
        cc_text.addWidget(cc_title)
        cc_text.addWidget(cc_sub)
        cc_row.addLayout(cc_text, 1)

        self._confirm_sw = AnimatedToggleSwitch(
            checked=self._require_confirm,
            on_color=p["switch_on"],
            off_color=p["switch_off"],
            thumb_color=p["switch_thumb"],
            width=46,
            height=24,
        )
        self._confirm_sw.toggled_value.connect(self._on_confirm_toggled)
        cc_row.addWidget(self._confirm_sw)
        outer.addWidget(confirm_card)

        # --- Footer ---
        footer = QHBoxLayout()
        footer.addStretch()

        cancel_btn = QPushButton("Cancelar")
        cancel_btn.setObjectName("SecondaryBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)

        save_btn = QPushButton("Guardar atajo")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._on_save)
        footer.addWidget(save_btn)

        outer.addLayout(footer)

    def _on_hotkey_captured(self, normalized: str) -> None:
        self._hotkey_raw = normalized
        self._refresh_hotkey_validation()

    def _on_capture_hint(self, text: str, highlight: bool) -> None:
        color = self._palette["accent"] if highlight else self._palette["muted"]
        self._hint_lbl.setText(text)
        self._hint_lbl.setStyleSheet(f"color: {color}; font-size: 8.5pt;")

    def _refresh_hotkey_validation(self) -> bool:
        exclude_id = self._editing_shortcut.id if self._editing_shortcut else None
        try:
            validate_unique_hotkey(
                self._hotkey_raw,
                self._existing_shortcuts,
                exclude_id=exclude_id,
            )
        except (InvalidHotkeyError, DuplicateHotkeyError) as exc:
            self._validation_lbl.setText(f"⚠  {exc}")
            self._validation_lbl.setStyleSheet(
                f"color: {self._palette['accent']}; font-size: 8.8pt; font-weight: 700;"
            )
            return False

        self._validation_lbl.setText("✓  Combinación válida y disponible.")
        self._validation_lbl.setStyleSheet(
            f"color: {self._palette['status_active']}; font-size: 8.8pt; font-weight: 600;"
        )
        return True

    def _find_combo_index(self, action: ActionType) -> int:
        for i in range(self._action_combo.count()):
            if self._action_combo.itemData(i) == action.value:
                return i
        return 0

    def _on_combo_changed(self, _index: int) -> None:
        raw_val = self._action_combo.currentData()
        if not isinstance(raw_val, str):
            return
        try:
            action = ActionType(raw_val)
        except ValueError:
            return
        self._selected_action = action
        if not action.supports_folder_target:
            self._ask_destination = False
        if not self._user_touched_confirm:
            self._require_confirm = action.default_require_confirmation
            self._confirm_sw.set_checked_silent(self._require_confirm, animate=True)
        self._sync_action_ui()

    def _on_ask_dest_toggled(self, enabled: bool) -> None:
        self._ask_destination = enabled and self._selected_action.supports_folder_target
        self._sync_action_ui()

    def _sync_action_ui(self) -> None:
        action = self._selected_action
        if action is ActionType.CREATE_FOLDER and self._ask_destination:
            self._action_desc_lbl.setText(
                "Abre el Explorador de Windows para elegir la ubicación y luego solicita el nombre del nuevo directorio."
            )
        elif action is ActionType.CREATE_FOLDER:
            self._action_desc_lbl.setText(
                "Solicita el nombre del nuevo directorio y lo crea directamente dentro de la carpeta base configurada."
            )
        elif action.is_file_action and self._ask_destination:
            verb = "Traslada" if action is ActionType.MOVE else "Copia"
            self._action_desc_lbl.setText(
                f"{verb} los elementos seleccionados abriendo el Explorador de Windows para elegir la carpeta destino al instante."
            )
        else:
            self._action_desc_lbl.setText(action.description)

        if action.supports_folder_target:
            self._target_stack.setCurrentIndex(0)
            self._ask_dest_sw.set_checked_silent(self._ask_destination, animate=False)
            if action is ActionType.CREATE_FOLDER:
                self._ask_lbl.setText(
                    "Abrir Explorador para elegir ubicación al presionar el atajo"
                )
                if self._ask_destination:
                    self._fp_title.setText("Ruta inicial sugerida (opcional)")
                    self._dir_edit.setPlaceholderText(
                        "Opcional: carpeta donde abrirá el selector de ubicación"
                    )
                else:
                    self._fp_title.setText("Carpeta base donde crear el directorio")
                    self._dir_edit.setPlaceholderText(r"Ej. D:\Proyectos")
            else:
                self._ask_lbl.setText(
                    "Abrir Explorador para elegir carpeta destino al presionar el atajo"
                )
                if self._ask_destination:
                    self._fp_title.setText("Carpeta inicial sugerida (opcional)")
                    self._dir_edit.setPlaceholderText("Opcional: carpeta donde abrirá el selector")
                else:
                    self._fp_title.setText("Carpeta destino")
                    self._dir_edit.setPlaceholderText(r"Ej. D:\Proyectos\Documentos")
        elif action is ActionType.RUN_PROGRAM:
            self._target_stack.setCurrentIndex(1)
        else:
            self._target_stack.setCurrentIndex(2)

    def _on_confirm_toggled(self, value: bool) -> None:
        self._user_touched_confirm = True
        self._require_confirm = value

    def _browse_directory(self) -> None:
        current = self._dir_edit.text().strip()
        start_dir = current if current and Path(current).exists() else str(Path.home())
        selected = QFileDialog.getExistingDirectory(
            self,
            "Seleccionar carpeta destino",
            start_dir,
        )
        if selected:
            self._dir_edit.setText(str(Path(selected)))

    def _browse_program(self) -> None:
        current = self._prog_edit.text().strip()
        start_dir = (
            str(Path(current).parent)
            if current and Path(current).parent.exists()
            else str(Path.home())
        )
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Seleccionar programa o script",
            start_dir,
            "Programas y scripts (*.exe *.bat *.cmd *.lnk *.ps1);;Todos los archivos (*.*)",
        )
        if selected:
            self._prog_edit.setText(str(Path(selected)))

    def _on_save(self) -> None:
        exclude_id = self._editing_shortcut.id if self._editing_shortcut else None
        try:
            normalized_hotkey = validate_unique_hotkey(
                self._hotkey_raw,
                self._existing_shortcuts,
                exclude_id=exclude_id,
            )
        except (InvalidHotkeyError, DuplicateHotkeyError) as exc:
            QMessageBox.warning(self, "Atajo no válido", str(exc))
            self._capture_edit.setFocus()
            return

        action = self._selected_action
        destination_clean = ""
        arguments_clean = ""

        if action.supports_folder_target:
            raw_dest = self._dir_edit.text().strip()
            if not self._ask_destination and not raw_dest:
                QMessageBox.warning(
                    self,
                    "Carpeta requerida",
                    "Selecciona o escribe una carpeta para este atajo.",
                )
                self._dir_edit.setFocus()
                return
            if raw_dest:
                dest_path = Path(raw_dest)
                try:
                    exists_ok = dest_path.exists() and dest_path.is_dir()
                except OSError:
                    exists_ok = False
                if not exists_ok:
                    ans = QMessageBox.question(
                        self,
                        "Carpeta no encontrada",
                        (
                            f"La carpeta '{raw_dest}' no existe o la unidad no está disponible.\n\n"
                            "¿Deseas guardar el atajo de todos modos?"
                        ),
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No,
                    )
                    if ans != QMessageBox.StandardButton.Yes:
                        self._dir_edit.setFocus()
                        return
                destination_clean = str(dest_path)

        elif action is ActionType.RUN_PROGRAM:
            raw_prog = self._prog_edit.text().strip()
            if not raw_prog:
                QMessageBox.warning(
                    self,
                    "Programa requerido",
                    "Selecciona un ejecutable o script para este atajo.",
                )
                self._prog_edit.setFocus()
                return
            prog_path = Path(raw_prog)
            try:
                exists_ok = (not prog_path.is_absolute()) or prog_path.exists()
            except OSError:
                exists_ok = False
            if not exists_ok:
                ans = QMessageBox.question(
                    self,
                    "Programa no encontrado",
                    (
                        f"El programa '{raw_prog}' no existe en este momento.\n\n"
                        "¿Deseas guardar el atajo de todos modos?"
                    ),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if ans != QMessageBox.StandardButton.Yes:
                    self._prog_edit.setFocus()
                    return
            destination_clean = str(prog_path) if prog_path.is_absolute() else raw_prog
            arguments_clean = self._args_edit.text().strip()

        kwargs = {
            "hotkey": normalized_hotkey,
            "action": action,
            "destination": destination_clean,
            "arguments": arguments_clean,
            "require_confirmation": self._require_confirm,
            "enabled": self._enabled,
            "ask_destination": self._ask_destination and action.supports_folder_target,
        }
        if self._editing_shortcut is not None:
            self._result_shortcut = Shortcut(id=self._editing_shortcut.id, **kwargs)
        else:
            self._result_shortcut = Shortcut(**kwargs)

        self.accept()

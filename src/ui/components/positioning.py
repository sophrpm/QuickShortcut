"""Screen-centering utilities and centered QMessageBox helpers for QuickShortcut UI."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QMessageBox, QWidget

from src.ui.theme.palette import apply_windows_titlebar_theme


def _target_screen(widget: QWidget, *, use_cursor_screen: bool = True):
    """Resolve the best active ``QScreen`` for centering ``widget``."""
    screen = None
    if use_cursor_screen:
        try:
            screen = QGuiApplication.screenAt(QCursor.pos())
        except Exception:  # noqa: BLE001
            screen = None
    if screen is None:
        screen = widget.screen()
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    return screen


def center_on_screen(widget: QWidget, *, use_cursor_screen: bool = True) -> None:
    """Move ``widget`` to the exact center of the active monitor's available geometry."""
    screen = _target_screen(widget, use_cursor_screen=use_cursor_screen)
    if screen is None:
        return
    avail = screen.availableGeometry()
    frame = widget.frameGeometry()
    width = frame.width() if frame.width() > 0 else max(widget.width(), widget.sizeHint().width())
    height = (
        frame.height() if frame.height() > 0 else max(widget.height(), widget.sizeHint().height())
    )
    x = avail.x() + max(0, (avail.width() - width) // 2)
    y = avail.y() + max(0, (avail.height() - height) // 2)
    max_x = avail.x() + max(0, avail.width() - width)
    max_y = avail.y() + max(0, avail.height() - height)
    widget.move(QPoint(min(x, max_x), min(y, max_y)))


class _CenterOnShowFilter(QObject):
    """Event filter that centers a dialog or window whenever it is shown."""

    def __init__(
        self,
        target: QWidget,
        *,
        use_cursor_screen: bool = True,
        once: bool = False,
    ) -> None:
        super().__init__(target)
        self._target = target
        self._use_cursor_screen = use_cursor_screen
        self._once = once
        self._done = False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        target = getattr(self, "_target", None)
        if target is not None and watched is target and event.type() == QEvent.Type.Show:
            if not (self._once and self._done):
                self._done = True
                center_on_screen(target, use_cursor_screen=self._use_cursor_screen)
        return False


def install_center_on_show(
    widget: QWidget,
    *,
    use_cursor_screen: bool = True,
    once: bool = False,
) -> None:
    """Attach an event filter ensuring ``widget`` opens centered on the active screen."""
    if widget.property("_qs_center_installed"):
        return
    widget.setProperty("_qs_center_installed", True)
    filt = _CenterOnShowFilter(widget, use_cursor_screen=use_cursor_screen, once=once)
    widget._qs_center_filter = filt  # type: ignore[attr-defined]
    widget.installEventFilter(filt)
    center_on_screen(widget, use_cursor_screen=use_cursor_screen)


def _prepare_message_box(
    parent: QWidget | None,
    icon: QMessageBox.Icon,
    title: str,
    text: str,
    buttons: QMessageBox.StandardButton,
    default_button: QMessageBox.StandardButton | None = None,
) -> QMessageBox:
    box = QMessageBox(parent)
    box.setIcon(icon)
    box.setWindowTitle(title)
    box.setText(text)
    box.setStandardButtons(buttons)
    if default_button is not None:
        box.setDefaultButton(default_button)
    box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, parent is None)

    is_dark = False
    if parent is not None:
        effective = getattr(parent, "_effective_theme", None)
        if isinstance(effective, str):
            is_dark = effective == "dark"
        else:
            is_dark = bool(getattr(parent, "_is_dark", False))
        parent_qss = parent.styleSheet()
        if parent_qss:
            box.setStyleSheet(parent_qss)
    apply_windows_titlebar_theme(box, is_dark)
    install_center_on_show(box)
    return box


def show_info_message(parent: QWidget | None, title: str, text: str) -> None:
    """Display an informational ``QMessageBox`` centered on the screen."""
    box = _prepare_message_box(
        parent,
        QMessageBox.Icon.Information,
        title,
        text,
        QMessageBox.StandardButton.Ok,
        QMessageBox.StandardButton.Ok,
    )
    box.exec()


def show_warning_message(parent: QWidget | None, title: str, text: str) -> None:
    """Display a warning ``QMessageBox`` centered on the screen."""
    box = _prepare_message_box(
        parent,
        QMessageBox.Icon.Warning,
        title,
        text,
        QMessageBox.StandardButton.Ok,
        QMessageBox.StandardButton.Ok,
    )
    box.exec()


def ask_question_message(
    parent: QWidget | None,
    title: str,
    text: str,
    *,
    default_yes: bool = False,
) -> bool:
    """Display a Yes/No ``QMessageBox`` centered on the screen and return True on Yes."""
    default_btn = (
        QMessageBox.StandardButton.Yes if default_yes else QMessageBox.StandardButton.No
    )
    box = _prepare_message_box(
        parent,
        QMessageBox.Icon.Question,
        title,
        text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        default_btn,
    )
    yes_btn = box.button(QMessageBox.StandardButton.Yes)
    no_btn = box.button(QMessageBox.StandardButton.No)
    if yes_btn is not None:
        yes_btn.setText("Sí")
    if no_btn is not None:
        no_btn.setText("No")
    return box.exec() == int(QMessageBox.StandardButton.Yes)


__all__ = [
    "ask_question_message",
    "center_on_screen",
    "install_center_on_show",
    "show_info_message",
    "show_warning_message",
]

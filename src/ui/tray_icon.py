"""Native PySide6 System Tray icon, context menu, and Windows desktop notifications."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from src import __version__
from src.ui import resolve_asset_path
from src.utils.logger import get_logger

APP_NAME = "QuickShortcut"
MAX_NOTIFICATION_LENGTH = 240

logger = get_logger("ui.tray_icon")


def create_fallback_qicon(size: int = 64) -> QIcon:
    """Render a crisp Cobalt Blue folder+arrow fallback ``QIcon`` using ``QPainter``."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pad = max(2.0, size / 16.0)
    radius = max(8.0, size / 4.5)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#2563EB"))
    painter.drawRoundedRect(QRectF(pad, pad, size - pad * 2, size - pad * 2), radius, radius)

    # Folder silhouette
    painter.setBrush(QColor("#EFF6FF"))
    painter.drawRoundedRect(QRectF(size * 0.20, size * 0.22, size * 0.28, size * 0.16), 3, 3)
    painter.drawRoundedRect(QRectF(size * 0.20, size * 0.30, size * 0.60, size * 0.46), 5, 5)

    # Quick-move arrow
    pen = QPen(QColor("#2563EB"), max(2.5, size / 14.0), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    mid_y = size * 0.54
    painter.drawLine(QPointF(size * 0.33, mid_y), QPointF(size * 0.64, mid_y))
    painter.drawLine(QPointF(size * 0.54, mid_y - size * 0.10), QPointF(size * 0.66, mid_y))
    painter.drawLine(QPointF(size * 0.54, mid_y + size * 0.10), QPointF(size * 0.66, mid_y))

    painter.end()
    return QIcon(pixmap)


def load_tray_qicon() -> QIcon:
    """Load ``assets/icon.ico`` into a ``QIcon``, falling back to programmatic drawing."""
    icon_path = resolve_asset_path("assets/icon.ico")
    if icon_path.exists():
        icon = QIcon(str(icon_path))
        if not icon.isNull():
            return icon
    return create_fallback_qicon(64)


class TrayIconManager:
    """Manages the native Qt 6 Windows System Tray icon, menu, and toast messages."""

    def __init__(
        self,
        on_open: Callable[[], None],
        on_open_settings: Callable[[], None],
        on_toggle_pause: Callable[[], None],
        on_exit: Callable[[], None],
        is_paused_provider: Callable[[], bool],
        parent: QWidget | None = None,
    ) -> None:
        self._on_open = on_open
        self._on_open_settings = on_open_settings
        self._on_toggle_pause = on_toggle_pause
        self._on_exit = on_exit
        self._is_paused_provider = is_paused_provider
        self._parent = parent

        self._tray: QSystemTrayIcon | None = None
        self._menu: QMenu | None = None
        self._pause_action: QAction | None = None

    def start(self) -> None:
        """Create and display the native ``QSystemTrayIcon`` on the Qt main thread."""
        if self._tray is not None:
            return
        if not QSystemTrayIcon.isSystemTrayAvailable():
            logger.warning("System tray is not available on this desktop session.")
            return

        icon = load_tray_qicon()
        tray = QSystemTrayIcon(icon, self._parent)
        tray.setToolTip(f"{APP_NAME} v{__version__}")

        menu = QMenu()
        open_act = menu.addAction("Abrir")
        bold_font = open_act.font()
        bold_font.setBold(True)
        open_act.setFont(bold_font)
        open_act.triggered.connect(self._on_open)

        settings_act = menu.addAction("Configuración")
        settings_act.triggered.connect(self._on_open_settings)

        pause_act = menu.addAction(self._pause_label())
        pause_act.triggered.connect(self._on_toggle_pause)
        self._pause_action = pause_act

        menu.addSeparator()

        exit_act = menu.addAction("Salir")
        exit_act.triggered.connect(self._on_exit)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_activated)
        tray.show()

        self._menu = menu
        self._tray = tray
        logger.info("Native Qt QSystemTrayIcon initialized.")

    def stop(self) -> None:
        """Hide and release the system tray icon cleanly."""
        if self._tray is not None:
            self._tray.hide()
            self._tray.deleteLater()
            self._tray = None
        if self._menu is not None:
            self._menu.deleteLater()
            self._menu = None

    def refresh_menu(self) -> None:
        """Refresh the pause/resume label and tray tooltip."""
        if self._pause_action is not None:
            self._pause_action.setText(self._pause_label())
        if self._tray is not None:
            paused = self._is_paused_provider()
            self._tray.setToolTip(
                f"{APP_NAME} v{__version__} (Pausado)" if paused else f"{APP_NAME} v{__version__}"
            )

    def notify(self, title: str, message: str) -> None:
        """Show a discreet Windows balloon/toast notification from the tray icon."""
        if self._tray is None:
            logger.info("Notification (tray inactive): %s - %s", title, message)
            return

        clean = message.strip()
        if len(clean) > MAX_NOTIFICATION_LENGTH:
            clean = clean[: MAX_NOTIFICATION_LENGTH - 1].rstrip() + "…"

        try:
            self._tray.showMessage(
                title,
                clean,
                self._tray.icon(),
                3500,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to display Qt tray notification: %s", exc)

    def _pause_label(self) -> str:
        return "Reanudar atajos" if self._is_paused_provider() else "Pausar atajos"

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._on_open()

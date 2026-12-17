"""Animated reusable Qt 6 controls (brand orb, toggle switch, sidebar nav, elided label)."""

from __future__ import annotations

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QWidget,
)

from src.ui.theme.icons import create_vector_icon

class BrandOrbWidget(QWidget):
    """Smooth radial-gradient sapphire orb logo drawn with Qt Antialiasing."""

    def __init__(self, size: int = 34, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        grad = QRadialGradient(QPointF(w * 0.35, w * 0.30), w * 0.65)
        grad.setColorAt(0.0, QColor("#DBEAFE"))
        grad.setColorAt(0.35, QColor("#60A5FA"))
        grad.setColorAt(0.75, QColor("#2563EB"))
        grad.setColorAt(1.0, QColor("#1E3A8A"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(QRectF(1.5, 1.5, w - 3.0, w - 3.0))
        painter.end()


class AnimatedToggleSwitch(QAbstractButton):
    """Hardware-smooth animated pill toggle switch using ``QPropertyAnimation``."""

    toggled_value = Signal(bool)

    def __init__(
        self,
        checked: bool = False,
        on_color: str = "#2563EB",
        off_color: str = "#C2D3EA",
        thumb_color: str = "#FFFFFF",
        width: int = 42,
        height: int = 22,
        tooltip: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(width, height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if tooltip:
            self.setToolTip(tooltip)

        self._on_color = QColor(on_color)
        self._off_color = QColor(off_color)
        self._thumb_color = QColor(thumb_color)
        self._offset: float = 1.0 if checked else 0.0

        self._anim = QPropertyAnimation(self, b"thumb_offset", self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.clicked.connect(self._handle_click)

    def set_colors(self, on_color: str, off_color: str, thumb_color: str = "#FFFFFF") -> None:
        """Update switch colors cleanly when theme changes."""
        self._on_color = QColor(on_color)
        self._off_color = QColor(off_color)
        self._thumb_color = QColor(thumb_color)
        self.update()

    def set_checked_silent(self, checked: bool, animate: bool = False) -> None:
        """Update checked state without emitting ``toggled_value``."""
        self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(False)
        target = 1.0 if checked else 0.0
        if animate:
            self._animate_to(target)
        else:
            self._offset = target
            self.update()

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, val: float) -> None:
        self._offset = val
        self.update()

    thumb_offset = Property(float, _get_offset, _set_offset)

    def _handle_click(self) -> None:
        checked = self.isChecked()
        self._animate_to(1.0 if checked else 0.0)
        self.toggled_value.emit(checked)

    def _animate_to(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(target)
        self._anim.start()

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        t = max(0.0, min(1.0, self._offset))

        r = int(self._off_color.red() + (self._on_color.red() - self._off_color.red()) * t)
        g = int(self._off_color.green() + (self._on_color.green() - self._off_color.green()) * t)
        b = int(self._off_color.blue() + (self._on_color.blue() - self._off_color.blue()) * t)
        track_color = QColor(r, g, b)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_color)
        painter.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), h / 2.0, h / 2.0)

        margin = 3.0
        diam = h - margin * 2.0
        x = margin + (w - margin * 2.0 - diam) * t
        painter.setBrush(self._thumb_color)
        painter.drawEllipse(QRectF(x, margin, diam, diam))
        painter.end()


class SidebarNavButton(QPushButton):
    """Animated sidebar navigation pill with left blue accent bar, icon, label, and badge."""

    def __init__(
        self,
        icon_name: str,
        label: str,
        palette: dict[str, str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._label_text = label
        self._palette = palette
        self._active = False
        self._collapsed = False
        self._badge_count: int | None = None
        self._hovered = False

        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(label)

    def set_palette(self, palette: dict[str, str]) -> None:
        self._palette = palette
        self.update()

    def set_nav_state(
        self,
        active: bool | None = None,
        badge_count: int | None = None,
        collapsed: bool | None = None,
    ) -> None:
        if active is not None:
            self._active = active
        if badge_count is not None:
            self._badge_count = badge_count
        if collapsed is not None:
            self._collapsed = collapsed
        self.update()

    def enterEvent(self, event: object) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)  # type: ignore[arg-type]

    def leaveEvent(self, event: object) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)  # type: ignore[arg-type]

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p = self._palette
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)

        if self._active:
            painter.setBrush(QColor(p["accent_soft"]))
            painter.setPen(QPen(QColor(p["accent_border"]), 1.0))
            painter.drawRoundedRect(rect, 10.0, 10.0)
            # Crisp left accent indicator bar
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p["accent"]))
            painter.drawRoundedRect(QRectF(2.5, 8.0, 4.0, self.height() - 16.0), 2.0, 2.0)
            icon_color = p["accent"]
            text_color = p["fg"]
        elif self._hovered:
            painter.setBrush(QColor(p["hover"]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 10.0, 10.0)
            icon_color = p["accent"]
            text_color = p["fg"]
        else:
            icon_color = p["muted"]
            text_color = p["muted"]

        icon = create_vector_icon(self._icon_name, icon_color, size=18)
        if self._collapsed:
            icon_x = int((self.width() - 18) / 2)
            icon_y = int((self.height() - 18) / 2)
            icon.paint(painter, icon_x, icon_y, 18, 18)
        else:
            icon.paint(painter, 14, int((self.height() - 18) / 2), 18, 18)

            font = QFont("Segoe UI", 9)
            font.setWeight(QFont.Weight.DemiBold if self._active else QFont.Weight.Normal)
            painter.setFont(font)
            painter.setPen(QColor(text_color))

            right_reserve = 38 if (self._badge_count is not None and self._badge_count > 0) else 10
            text_rect = QRectF(40, 0, max(20, self.width() - 40 - right_reserve), self.height())
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self._label_text,
            )

            if self._badge_count is not None and self._badge_count > 0:
                badge_rect = QRectF(self.width() - 34, 10, 26, self.height() - 20)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(p["surface"] if self._active else p["surface_alt"]))
                painter.drawRoundedRect(badge_rect, 9.0, 9.0)
                b_font = QFont("Segoe UI", 8)
                b_font.setWeight(QFont.Weight.DemiBold)
                painter.setFont(b_font)
                painter.setPen(QColor(p["accent"] if self._active else p["muted"]))
                painter.drawText(
                    badge_rect,
                    Qt.AlignmentFlag.AlignCenter,
                    str(self._badge_count),
                )

        painter.end()


class ElidedPathLabel(QLabel):
    """Single-line label that elides long paths with ``...`` and auto-enables full tooltip."""

    def __init__(self, full_text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full_text = full_text
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(80)
        self._update_elided()

    def set_full_text(self, full_text: str) -> None:
        self._full_text = full_text
        self._update_elided()

    def resizeEvent(self, event: object) -> None:
        super().resizeEvent(event)  # type: ignore[arg-type]
        self._update_elided()

    def _update_elided(self) -> None:
        avail = max(40, self.width() - 4)
        metrics = QFontMetrics(self.font())
        elided = metrics.elidedText(self._full_text, Qt.TextElideMode.ElideRight, avail)
        super().setText(elided)
        if elided != self._full_text:
            self.setToolTip(self._full_text)
        else:
            self.setToolTip("")


class AnimatedStackedWidget(QStackedWidget):
    """``QStackedWidget`` providing a smooth opacity fade-in on view changes."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fade_anim: QPropertyAnimation | None = None

    def setCurrentWidgetAnimated(self, widget: QWidget) -> None:
        """Switch to ``widget`` with a fast, subtle opacity transition."""
        if self.currentWidget() is widget:
            return
        self.setCurrentWidget(widget)
        effect = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(150)
        anim.setStartValue(0.35)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(lambda: widget.setGraphicsEffect(None))
        self._fade_anim = anim
        anim.start()


def apply_subtle_shadow(widget: QWidget, palette: dict[str, str], is_dark: bool) -> None:
    """Attach a light elevation shadow to cards in Light Mode."""
    if is_dark:
        widget.setGraphicsEffect(None)
        return
    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(14)
    shadow.setOffset(0, 2)
    shadow.setColor(QColor(palette["shadow"]))
    widget.setGraphicsEffect(shadow)


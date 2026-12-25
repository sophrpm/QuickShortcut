"""Crisp HiDPI QPainter vector icons for QuickShortcut UI."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

def create_vector_icon(name: str, color: str, size: int = 18) -> QIcon:
    """Draw a crisp HiDPI vector ``QIcon`` using ``QPainter`` primitives."""
    scale = 2
    dim = size * scale
    pixmap = QPixmap(dim, dim)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    qcolor = QColor(color)
    pen = QPen(qcolor, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    s = float(size)
    cx = s / 2.0
    cy = s / 2.0

    if name == "dashboard":
        g = s * 0.17
        b = s * 0.27
        painter.drawRoundedRect(QRectF(g, g, b, b), 2, 2)
        painter.drawRoundedRect(QRectF(s - g - b, g, b, b), 2, 2)
        painter.drawRoundedRect(QRectF(g, s - g - b, b, b), 2, 2)
        painter.drawRoundedRect(QRectF(s - g - b, s - g - b, b, b), 2, 2)
    elif name == "files":
        painter.drawLine(QPointF(s * 0.2, s * 0.36), QPointF(s * 0.8, s * 0.36))
        painter.drawLine(QPointF(s * 0.64, s * 0.20), QPointF(s * 0.8, s * 0.36))
        painter.drawLine(QPointF(s * 0.64, s * 0.52), QPointF(s * 0.8, s * 0.36))
        painter.drawLine(QPointF(s * 0.8, s * 0.68), QPointF(s * 0.2, s * 0.68))
        painter.drawLine(QPointF(s * 0.36, s * 0.52), QPointF(s * 0.2, s * 0.68))
        painter.drawLine(QPointF(s * 0.36, s * 0.84), QPointF(s * 0.2, s * 0.68))
    elif name == "program":
        path = QPainterPath()
        path.moveTo(s * 0.30, s * 0.20)
        path.lineTo(s * 0.78, s * 0.50)
        path.lineTo(s * 0.30, s * 0.80)
        path.closeSubpath()
        painter.setBrush(qcolor)
        painter.drawPath(path)
    elif name == "system":
        path = QPainterPath()
        path.moveTo(s * 0.56, s * 0.14)
        path.lineTo(s * 0.26, s * 0.54)
        path.lineTo(s * 0.50, s * 0.54)
        path.lineTo(s * 0.44, s * 0.86)
        path.lineTo(s * 0.74, s * 0.46)
        path.lineTo(s * 0.50, s * 0.46)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "history":
        painter.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68))
        painter.drawLine(QPointF(cx, cy), QPointF(cx, s * 0.30))
        painter.drawLine(QPointF(cx, cy), QPointF(s * 0.66, cy + s * 0.08))
    elif name == "settings":
        for i in range(8):
            ang = i * (math.pi / 4.0)
            painter.drawLine(
                QPointF(cx + math.cos(ang) * s * 0.27, cy + math.sin(ang) * s * 0.27),
                QPointF(cx + math.cos(ang) * s * 0.40, cy + math.sin(ang) * s * 0.40),
            )
        painter.drawEllipse(QRectF(cx - s * 0.24, cy - s * 0.24, s * 0.48, s * 0.48))
        painter.setBrush(qcolor)
        painter.drawEllipse(QRectF(cx - s * 0.09, cy - s * 0.09, s * 0.18, s * 0.18))
    elif name == "legal":
        painter.drawRoundedRect(QRectF(s * 0.22, s * 0.14, s * 0.56, s * 0.72), 2.5, 2.5)
        painter.drawLine(QPointF(s * 0.34, s * 0.36), QPointF(s * 0.66, s * 0.36))
        painter.drawLine(QPointF(s * 0.34, s * 0.52), QPointF(s * 0.66, s * 0.52))
        painter.drawLine(QPointF(s * 0.34, s * 0.68), QPointF(s * 0.54, s * 0.68))
    elif name == "folder":
        path = QPainterPath()
        path.moveTo(s * 0.15, s * 0.26)
        path.lineTo(s * 0.40, s * 0.26)
        path.lineTo(s * 0.48, s * 0.36)
        path.lineTo(s * 0.85, s * 0.36)
        path.lineTo(s * 0.85, s * 0.76)
        path.lineTo(s * 0.15, s * 0.76)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "edit":
        painter.drawLine(QPointF(s * 0.22, s * 0.78), QPointF(s * 0.72, s * 0.28))
        painter.drawLine(QPointF(s * 0.62, s * 0.18), QPointF(s * 0.82, s * 0.38))
        tip = QPainterPath()
        tip.moveTo(s * 0.16, s * 0.84)
        tip.lineTo(s * 0.32, s * 0.78)
        tip.lineTo(s * 0.22, s * 0.68)
        tip.closeSubpath()
        painter.setBrush(qcolor)
        painter.drawPath(tip)
    elif name == "trash":
        painter.drawLine(QPointF(s * 0.18, s * 0.28), QPointF(s * 0.82, s * 0.28))
        painter.drawLine(QPointF(s * 0.38, s * 0.17), QPointF(s * 0.62, s * 0.17))
        body = QPainterPath()
        body.moveTo(s * 0.26, s * 0.32)
        body.lineTo(s * 0.74, s * 0.32)
        body.lineTo(s * 0.69, s * 0.82)
        body.lineTo(s * 0.31, s * 0.82)
        body.closeSubpath()
        painter.drawPath(body)
        painter.drawLine(QPointF(s * 0.43, s * 0.45), QPointF(s * 0.43, s * 0.70))
        painter.drawLine(QPointF(s * 0.57, s * 0.45), QPointF(s * 0.57, s * 0.70))
    elif name == "sun":
        painter.drawEllipse(QRectF(cx - s * 0.18, cy - s * 0.18, s * 0.36, s * 0.36))
        for i in range(8):
            ang = i * (math.pi / 4.0)
            painter.drawLine(
                QPointF(cx + math.cos(ang) * s * 0.28, cy + math.sin(ang) * s * 0.28),
                QPointF(cx + math.cos(ang) * s * 0.40, cy + math.sin(ang) * s * 0.40),
            )
    elif name == "moon":
        path = QPainterPath()
        path.addEllipse(QRectF(s * 0.20, s * 0.18, s * 0.60, s * 0.62))
        cut = QPainterPath()
        cut.addEllipse(QRectF(s * 0.38, s * 0.10, s * 0.56, s * 0.56))
        crescent = path.subtracted(cut)
        painter.setBrush(qcolor)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(crescent)
    elif name == "search":
        painter.drawEllipse(QRectF(s * 0.18, s * 0.18, s * 0.46, s * 0.46))
        painter.drawLine(QPointF(s * 0.58, s * 0.58), QPointF(s * 0.82, s * 0.82))
    elif name == "plus":
        painter.drawLine(QPointF(cx, s * 0.22), QPointF(cx, s * 0.78))
        painter.drawLine(QPointF(s * 0.22, cy), QPointF(s * 0.78, cy))
    elif name == "back":
        painter.drawLine(QPointF(s * 0.76, cy), QPointF(s * 0.24, cy))
        painter.drawLine(QPointF(s * 0.46, s * 0.26), QPointF(s * 0.24, cy))
        painter.drawLine(QPointF(s * 0.46, s * 0.74), QPointF(s * 0.24, cy))
    elif name == "collapse":
        painter.drawLine(QPointF(s * 0.52, s * 0.26), QPointF(s * 0.28, cy))
        painter.drawLine(QPointF(s * 0.28, cy), QPointF(s * 0.52, s * 0.74))
        painter.drawLine(QPointF(s * 0.74, s * 0.26), QPointF(s * 0.50, cy))
        painter.drawLine(QPointF(s * 0.50, cy), QPointF(s * 0.74, s * 0.74))
    elif name == "expand":
        painter.drawLine(QPointF(s * 0.26, s * 0.26), QPointF(s * 0.50, cy))
        painter.drawLine(QPointF(s * 0.50, cy), QPointF(s * 0.26, s * 0.74))
        painter.drawLine(QPointF(s * 0.48, s * 0.26), QPointF(s * 0.72, cy))
        painter.drawLine(QPointF(s * 0.72, cy), QPointF(s * 0.48, s * 0.74))
    elif name == "undo":
        painter.drawArc(QRectF(s * 0.24, s * 0.30, s * 0.54, s * 0.50), -40 * 16, 210 * 16)
        painter.drawLine(QPointF(s * 0.20, s * 0.42), QPointF(s * 0.34, s * 0.24))
        painter.drawLine(QPointF(s * 0.20, s * 0.42), QPointF(s * 0.38, s * 0.44))
    elif name == "shield":
        path = QPainterPath()
        path.moveTo(cx, s * 0.14)
        path.lineTo(s * 0.80, s * 0.26)
        path.lineTo(s * 0.80, s * 0.50)
        path.quadTo(s * 0.80, s * 0.74, cx, s * 0.86)
        path.quadTo(s * 0.20, s * 0.74, s * 0.20, s * 0.50)
        path.lineTo(s * 0.20, s * 0.26)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "sync":
        painter.drawArc(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64), 30 * 16, 130 * 16)
        painter.drawLine(QPointF(s * 0.76, s * 0.34), QPointF(s * 0.62, s * 0.24))
        painter.drawLine(QPointF(s * 0.76, s * 0.34), QPointF(s * 0.82, s * 0.20))
        painter.drawArc(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64), 210 * 16, 130 * 16)
        painter.drawLine(QPointF(s * 0.24, s * 0.66), QPointF(s * 0.38, s * 0.76))
        painter.drawLine(QPointF(s * 0.24, s * 0.66), QPointF(s * 0.18, s * 0.80))
    elif name == "warning":
        tri = QPainterPath()
        tri.moveTo(cx, s * 0.16)
        tri.lineTo(s * 0.86, s * 0.82)
        tri.lineTo(s * 0.14, s * 0.82)
        tri.closeSubpath()
        painter.drawPath(tri)
        painter.drawLine(QPointF(cx, s * 0.40), QPointF(cx, s * 0.60))
        painter.setBrush(qcolor)
        painter.drawEllipse(QRectF(cx - 1.1, s * 0.69, 2.2, 2.2))
    elif name == "retry":
        painter.drawArc(QRectF(s * 0.20, s * 0.20, s * 0.60, s * 0.60), 40 * 16, 280 * 16)
        painter.drawLine(QPointF(s * 0.78, s * 0.22), QPointF(s * 0.78, s * 0.42))
        painter.drawLine(QPointF(s * 0.78, s * 0.42), QPointF(s * 0.58, s * 0.42))

    painter.end()
    return QIcon(pixmap)


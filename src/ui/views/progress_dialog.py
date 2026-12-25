"""Windows File Explorer-style PySide6 transfer progress dialog with live speed graph."""

from __future__ import annotations

import threading
from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.config.models import ActionType
from src.features.copiar.models import TransferProgress, TransferReport
from src.shared.io_engine import format_bytes, format_duration, format_speed

from src.ui.components import ElidedPathLabel, install_center_on_show
from src.ui.theme import apply_windows_titlebar_theme, build_stylesheet

MAX_SPEED_SAMPLES = 48


class SpeedSparklineWidget(QWidget):
    """Real-time transfer throughput graph inspired by Windows File Explorer."""

    def __init__(self, palette: dict[str, str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._samples: deque[float] = deque(maxlen=MAX_SPEED_SAMPLES)
        self._peak_bps: float = 0.0
        self._current_bps: float = 0.0
        self.setMinimumHeight(92)
        self.setMaximumHeight(110)

    def push_sample(self, speed_bps: float) -> None:
        """Append a throughput measurement (bytes/sec) and repaint smoothly."""
        val = max(0.0, float(speed_bps))
        self._current_bps = val
        if val > self._peak_bps:
            self._peak_bps = val
        self._samples.append(val)
        self.update()

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p = self._palette

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        painter.setBrush(QColor(p["input_bg"]))
        painter.setPen(QPen(QColor(p["border"]), 1.0))
        painter.drawRoundedRect(rect, 6.0, 6.0)

        # Horizontal reference grid lines
        grid_pen = QPen(QColor(p["border"]), 1.0, Qt.PenStyle.DotLine)
        painter.setPen(grid_pen)
        pad_top = 24.0
        pad_bottom = 8.0
        pad_x = 10.0
        plot_h = max(16.0, self.height() - pad_top - pad_bottom)
        plot_w = max(20.0, self.width() - pad_x * 2.0)

        for frac in (0.33, 0.66):
            y = pad_top + plot_h * frac
            painter.drawLine(QPointF(pad_x, y), QPointF(pad_x + plot_w, y))

        # Overlay speed caption inside top-left and peak on top-right
        painter.setPen(QColor(p["accent"]))
        font = painter.font()
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(
            QRectF(12, 4, plot_w * 0.6, 18),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            f"Velocidad: {format_speed(self._current_bps)}",
        )

        if self._peak_bps > 0:
            painter.setPen(QColor(p["muted"]))
            font.setPointSize(8)
            font.setBold(False)
            painter.setFont(font)
            painter.drawText(
                QRectF(12, 4, plot_w, 18),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"Pico: {format_speed(self._peak_bps)}",
            )

        if len(self._samples) >= 2:
            scale_max = max(self._peak_bps * 1.15, 1024.0)
            count = len(self._samples)
            step_x = plot_w / max(1, MAX_SPEED_SAMPLES - 1)
            start_x = pad_x + plot_w - step_x * (count - 1)

            line_path = QPainterPath()
            fill_path = QPainterPath()

            points: list[QPointF] = []
            for idx, val in enumerate(self._samples):
                x = start_x + idx * step_x
                norm = min(1.0, max(0.0, val / scale_max))
                y = pad_top + plot_h * (1.0 - norm)
                points.append(QPointF(x, y))

            line_path.moveTo(points[0])
            fill_path.moveTo(QPointF(points[0].x(), pad_top + plot_h))
            fill_path.lineTo(points[0])

            for i in range(1, len(points)):
                prev = points[i - 1]
                curr = points[i]
                mid_x = (prev.x() + curr.x()) / 2.0
                line_path.cubicTo(QPointF(mid_x, prev.y()), QPointF(mid_x, curr.y()), curr)
                fill_path.cubicTo(QPointF(mid_x, prev.y()), QPointF(mid_x, curr.y()), curr)

            fill_path.lineTo(QPointF(points[-1].x(), pad_top + plot_h))
            fill_path.closeSubpath()

            accent_q = QColor(p["accent"])
            grad = QLinearGradient(0, pad_top, 0, pad_top + plot_h)
            top_c = QColor(accent_q)
            top_c.setAlpha(95)
            bot_c = QColor(accent_q)
            bot_c.setAlpha(8)
            grad.setColorAt(0.0, top_c)
            grad.setColorAt(1.0, bot_c)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(grad)
            painter.drawPath(fill_path)

            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(accent_q, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawPath(line_path)

        painter.end()


class TransferProgressDialog(QDialog):
    """File Explorer-inspired non-blocking transfer window showing speed, ETA, and progress."""

    def __init__(
        self,
        action: ActionType,
        source_summary: str,
        destination: str,
        item_count: int,
        cancel_event: threading.Event,
        palette: dict[str, str],
        is_dark: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._action = action
        self._cancel_event = cancel_event
        self._palette = palette
        self._finished = False

        verb_gerund = "Moviendo" if action is ActionType.MOVE else "Copiando"
        noun = "elemento" if item_count == 1 else "elementos"
        self.setWindowTitle(f"{verb_gerund} {item_count} {noun} — QuickShortcut")
        self.setModal(False)
        self.setMinimumWidth(520)
        self.setStyleSheet(
            build_stylesheet(palette)
            + f"""
            QProgressBar {{
                background-color: {palette['surface_alt']};
                border: 1px solid {palette['border']};
                border-radius: 7px;
                height: 14px;
                text-align: center;
            }}
            QProgressBar::chunk {{
                background-color: {palette['accent']};
                border-radius: 6px;
            }}
            """
        )

        self._build_ui(verb_gerund, item_count, noun, source_summary, destination)
        self.adjustSize()
        apply_windows_titlebar_theme(self, is_dark)
        install_center_on_show(self)

    def _build_ui(
        self,
        verb_gerund: str,
        item_count: int,
        noun: str,
        source_summary: str,
        destination: str,
    ) -> None:
        p = self._palette
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(12)

        # Header row: Title + Percentage
        hdr = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)

        self._title_lbl = QLabel(f"{verb_gerund} {item_count} {noun}...")
        self._title_lbl.setStyleSheet("font-size: 13pt; font-weight: 700;")
        title_col.addWidget(self._title_lbl)

        self._route_lbl = ElidedPathLabel(f"De {source_summary}  →  {destination}")
        self._route_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 8.8pt;")
        title_col.addWidget(self._route_lbl)
        hdr.addLayout(title_col, 1)

        self._percent_lbl = QLabel("0%")
        self._percent_lbl.setStyleSheet(
            f"font-size: 16pt; font-weight: 800; color: {p['accent']};"
        )
        hdr.addWidget(self._percent_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(hdr)

        # Progress bar
        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 1000)
        self._progress_bar.setValue(0)
        self._progress_bar.setTextVisible(False)
        outer.addWidget(self._progress_bar)

        # Real-time Speed Graph
        self._sparkline = SpeedSparklineWidget(p)
        outer.addWidget(self._sparkline)

        # Metrics Card
        metrics_card = QFrame()
        metrics_card.setObjectName("SurfaceCard")
        grid = QGridLayout(metrics_card)
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        def _mk_key(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setStyleSheet(f"color: {p['muted']}; font-size: 8.5pt; font-weight: 600;")
            return lbl

        def _mk_val(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setStyleSheet(f"color: {p['fg']}; font-size: 9pt; font-weight: 600;")
            return lbl

        grid.addWidget(_mk_key("Velocidad:"), 0, 0)
        self._speed_val = _mk_val("Calculando...")
        grid.addWidget(self._speed_val, 0, 1)

        grid.addWidget(_mk_key("Tiempo restante:"), 0, 2)
        self._eta_val = _mk_val("Calculando...")
        grid.addWidget(self._eta_val, 0, 3)

        grid.addWidget(_mk_key("Transferido:"), 1, 0)
        self._bytes_val = _mk_val("0 B / 0 B")
        grid.addWidget(self._bytes_val, 1, 1)

        grid.addWidget(_mk_key("Transcurrido:"), 1, 2)
        self._elapsed_val = _mk_val("0 s")
        grid.addWidget(self._elapsed_val, 1, 3)

        grid.addWidget(_mk_key("Archivo actual:"), 2, 0)
        self._file_val = ElidedPathLabel("Analizando archivos...")
        self._file_val.setStyleSheet(f"color: {p['fg']}; font-size: 8.8pt;")
        grid.addWidget(self._file_val, 2, 1, 1, 3)

        outer.addWidget(metrics_card)

        # Footer buttons
        footer = QHBoxLayout()
        self._status_lbl = QLabel("Analizando archivos de origen...")
        self._status_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 8.5pt;")
        footer.addWidget(self._status_lbl, 1)

        self._action_btn = QPushButton("Cancelar")
        self._action_btn.setObjectName("SecondaryBtn")
        self._action_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._action_btn.clicked.connect(self._on_action_btn)
        footer.addWidget(self._action_btn)
        outer.addLayout(footer)

    def update_progress(self, progress: TransferProgress) -> None:
        """Apply a live ``TransferProgress`` update on the Qt GUI thread."""
        if self._finished:
            return

        if progress.phase == "scanning":
            self._progress_bar.setRange(0, 0)  # Indeterminate pulse while scanning
            self._status_lbl.setText("Analizando estructura de archivos...")
            self._file_val.set_full_text(progress.current_file or "Escaneando...")
            return

        if self._progress_bar.maximum() == 0:
            self._progress_bar.setRange(0, 1000)

        pct = progress.percent
        self._progress_bar.setValue(int(pct * 10))
        self._percent_lbl.setText(f"{int(round(pct))}%")
        self._speed_val.setText(format_speed(progress.speed_bps))
        self._eta_val.setText(format_duration(progress.eta_seconds))
        self._elapsed_val.setText(format_duration(progress.elapsed_seconds))

        if progress.total_bytes > 0:
            self._bytes_val.setText(
                f"{format_bytes(progress.bytes_done)} / {format_bytes(progress.total_bytes)} "
                f"({progress.files_done}/{progress.total_files})"
            )
        else:
            self._bytes_val.setText(f"{progress.files_done} / {progress.total_files} archivos")

        if progress.current_file:
            self._file_val.set_full_text(progress.current_file)

        self._sparkline.push_sample(progress.speed_bps)
        self._status_lbl.setText(
            f"Archivos procesados: {progress.files_done} de {progress.total_files}"
        )

    def mark_finished(self, report: TransferReport) -> None:
        """Finalize dialog state with completion/error summary and auto-close if clean."""
        self._finished = True
        self._progress_bar.setRange(0, 1000)
        self._action_btn.setEnabled(True)
        self._action_btn.setText("Cerrar")

        _title, message = report.format_notification()
        self._elapsed_val.setText(format_duration(report.elapsed_seconds))
        self._eta_val.setText("0 s")

        if report.cancelled:
            self._title_lbl.setText("Transferencia cancelada")
            self._status_lbl.setText(message)
            QTimer.singleShot(1400, self.close)
            return

        if report.has_errors:
            self._title_lbl.setText("Transferencia finalizada con avisos")
            self._status_lbl.setText(message)
            self._status_lbl.setStyleSheet(
                f"color: {self._palette['accent']}; font-size: 8.8pt; font-weight: 600;"
            )
            return

        self._progress_bar.setValue(1000)
        self._percent_lbl.setText("100%")
        self._title_lbl.setText("Transferencia completada")
        self._status_lbl.setText(message)
        QTimer.singleShot(1100, self.close)

    def _on_action_btn(self) -> None:
        if self._finished:
            self.close()
            return
        self._cancel_event.set()
        self._action_btn.setEnabled(False)
        self._action_btn.setText("Cancelando...")
        self._status_lbl.setText("Deteniendo transferencia de forma segura...")

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._finished:
            self._cancel_event.set()
        event.accept()

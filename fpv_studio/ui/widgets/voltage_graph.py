"""Mini-graphique de décharge batterie (tension par cellule dans le temps)."""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPen
from PyQt6.QtWidgets import QWidget

from ...core.voltage_monitor import VoltageReading
from .. import theme

WINDOW_S = 300.0
V_MAX = 4.35


class VoltageGraph(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(90)
        self._points: tuple[tuple[float, float], ...] = ()
        self._threshold = 3.4

    def set_threshold(self, value: float) -> None:
        self._threshold = value
        self.update()

    def add(self, reading: VoltageReading) -> None:
        kept = tuple(p for p in self._points if reading.at - p[0] <= WINDOW_S)
        self._points = (*kept, (reading.at, reading.cell_v))
        self.update()

    def clear(self) -> None:
        self._points = ()
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor(theme.BORDER), 1))
        painter.setBrush(QColor(theme.BG))
        painter.drawRoundedRect(area, 8, 8)
        plot = area.adjusted(36, 8, -8, -16)
        v_min = min([self._threshold - 0.3, *(p[1] for p in self._points)]) if self._points else self._threshold - 0.3

        def y_of(volts: float) -> float:
            ratio = (volts - v_min) / max(V_MAX - v_min, 0.01)
            return plot.bottom() - min(max(ratio, 0.0), 1.0) * plot.height()

        painter.setFont(theme.mono_font(8))
        for volts in (V_MAX, self._threshold, v_min):
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(QRectF(area.left() + 2, y_of(volts) - 8, 32, 16), Qt.AlignmentFlag.AlignRight, f"{volts:.1f}")
        painter.setPen(QPen(QColor(theme.REC), 1, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(plot.left(), y_of(self._threshold)), QPointF(plot.right(), y_of(self._threshold)))
        if len(self._points) < 2:
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(plot, Qt.AlignmentFlag.AlignCenter, "En attente de lectures OCR…")
            return
        t_end = self._points[-1][0]
        t_start = max(self._points[0][0], t_end - WINDOW_S)
        span = max(t_end - t_start, 1.0)
        path = QPainterPath()
        for index, (t, volts) in enumerate(self._points):
            point = QPointF(plot.left() + (t - t_start) / span * plot.width(), y_of(volts))
            path.moveTo(point) if index == 0 else path.lineTo(point)
        last = self._points[-1][1]
        color = theme.REC if last < self._threshold else theme.WARN if last < self._threshold + 0.2 else theme.OK
        painter.setPen(QPen(QColor(color), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

"""Frise de lecture avec poignées de découpe (Trim début / fin) et tête de lecture."""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent, QPen
from PyQt6.QtWidgets import QWidget

from ...core.ffmpeg_progress import format_duration
from .. import theme

HANDLE_GRAB_PX = 8


class Timeline(QWidget):
    seek_requested = pyqtSignal(float)
    range_changed = pyqtSignal(float, float)

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._duration = 0.0
        self._position = 0.0
        self._in = 0.0
        self._out = 0.0
        self._drag: str | None = None  # "in" | "out" | "seek"

    @property
    def trim(self) -> tuple[float, float]:
        return self._in, self._out

    def set_duration(self, duration: float) -> None:
        self._duration = max(0.0, duration)
        self._in, self._out, self._position = 0.0, self._duration, 0.0
        self.range_changed.emit(self._in, self._out)
        self.update()

    def set_position(self, seconds: float) -> None:
        self._position = seconds
        self.update()

    def set_in(self, seconds: float) -> None:
        self._in = min(max(0.0, seconds), max(0.0, self._out - 0.1))
        self.range_changed.emit(self._in, self._out)
        self.update()

    def set_out(self, seconds: float) -> None:
        self._out = max(min(self._duration, seconds), self._in + 0.1)
        self.range_changed.emit(self._in, self._out)
        self.update()

    def _track(self) -> QRectF:
        return QRectF(10, 8, self.width() - 20, 14)

    def _x_of(self, seconds: float) -> float:
        track = self._track()
        return track.left() + (seconds / self._duration if self._duration else 0.0) * track.width()

    def _t_of(self, x: float) -> float:
        track = self._track()
        ratio = (x - track.left()) / max(track.width(), 1)
        return min(max(ratio, 0.0), 1.0) * self._duration

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._duration:
            return
        x = event.position().x()
        if abs(x - self._x_of(self._in)) <= HANDLE_GRAB_PX:
            self._drag = "in"
        elif abs(x - self._x_of(self._out)) <= HANDLE_GRAB_PX:
            self._drag = "out"
        else:
            self._drag = "seek"
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag is None:
            return
        t = self._t_of(event.position().x())
        if self._drag == "in":
            self.set_in(t)
        elif self._drag == "out":
            self.set_out(t)
        else:
            self._position = t
            self.seek_requested.emit(t)
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._drag = None

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = self._track()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.PANEL))
        painter.drawRoundedRect(track, 6, 6)
        if self._duration:
            x_in, x_out = self._x_of(self._in), self._x_of(self._out)
            painter.setBrush(QColor(theme.ACCENT_SOFT))
            painter.drawRoundedRect(QRectF(x_in, track.top(), x_out - x_in, track.height()), 5, 5)
            painter.setBrush(QColor(theme.ACCENT))
            for x in (x_in, x_out):
                painter.drawRoundedRect(QRectF(x - 3, track.top() - 3, 6, track.height() + 6), 3, 3)
            x_pos = self._x_of(self._position)
            painter.setPen(QPen(QColor(theme.REC), 2))
            painter.drawLine(QPointF(x_pos, track.top() - 4), QPointF(x_pos, track.bottom() + 4))
        painter.setPen(QColor(theme.MUTED))
        painter.setFont(theme.mono_font(8))
        label_y = track.bottom() + 4
        painter.drawText(QRectF(track.left(), label_y, 200, 16), Qt.AlignmentFlag.AlignLeft,
                         f"{format_duration(self._position)} / {format_duration(self._duration)}")
        painter.drawText(QRectF(track.right() - 260, label_y, 260, 16), Qt.AlignmentFlag.AlignRight,
                         f"Découpe {format_duration(self._in)} → {format_duration(self._out)}")

"""Comparateur interactif Avant / Après avec curseur vertical glissant."""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPaintEvent, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

from .. import theme
from .video_view import ASPECT_RATIOS, fit_rect


def _qimage(frame: np.ndarray) -> QImage:
    height, width = frame.shape[:2]
    return QImage(frame.data, width, height, frame.strides[0], QImage.Format.Format_BGR888)


class CompareView(QWidget):
    """Sans image B : simple lecteur. Avec image B : partie gauche = avant, droite = après."""

    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(320, 220)
        self._a: np.ndarray | None = None
        self._b: np.ndarray | None = None
        self._compare = False
        self._split = 0.5
        self._aspect = "4:3"
        self._dragging = False

    def set_frames(self, a: np.ndarray | None, b: np.ndarray | None) -> None:
        self._a, self._b = a, b
        self.update()

    def set_compare(self, enabled: bool) -> None:
        self._compare = enabled
        self.setCursor(Qt.CursorShape.SplitHCursor if enabled else Qt.CursorShape.ArrowCursor)
        self.update()

    def set_aspect(self, aspect: str) -> None:
        self._aspect = aspect
        self.update()

    def current_frames(self) -> tuple[np.ndarray | None, np.ndarray | None]:
        return self._a, self._b

    def _target(self) -> QRectF:
        ref = self._a if self._a is not None else self._b
        aspect = ASPECT_RATIOS.get(self._aspect)
        if aspect is None and ref is not None:
            aspect = ref.shape[1] / max(1, ref.shape[0])
        return fit_rect(self.width(), self.height(), aspect or 4 / 3)

    def _update_split(self, x: float) -> None:
        rect = self._target()
        self._split = min(max((x - rect.left()) / max(rect.width(), 1), 0.0), 1.0)
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._compare and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._update_split(event.position().x())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging:
            self._update_split(event.position().x())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._dragging = False

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.VIDEO_BG))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._a is None:
            painter.setPen(QColor("#9C968C"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Sélectionnez un vol dans la galerie")
            return
        target = self._target()
        painter.drawImage(target, _qimage(self._a))
        if not (self._compare and self._b is not None):
            return
        split_x = target.left() + target.width() * self._split
        painter.save()
        painter.setClipRect(QRectF(QPointF(split_x, target.top()), target.bottomRight()))
        painter.drawImage(target, _qimage(self._b))
        painter.restore()
        painter.setPen(QPen(QColor("#FFFFFF"), 2))
        painter.drawLine(QPointF(split_x, target.top()), QPointF(split_x, target.bottom()))
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(QPointF(split_x, target.center().y()), 9, 9)
        painter.setPen(QColor(theme.TEXT))
        painter.drawText(QRectF(split_x - 9, target.center().y() - 9, 18, 18), Qt.AlignmentFlag.AlignCenter, "⇔")
        self._label(painter, QPointF(target.left() + 10, target.top() + 10), "AVANT")
        self._label(painter, QPointF(target.right() - 80, target.top() + 10), "APRÈS")

    def _label(self, painter: QPainter, at: QPointF, text: str) -> None:
        painter.setFont(theme.mono_font(9, bold=True))
        box = QRectF(at, at + QPointF(70, 22))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(20, 22, 24, 170))
        painter.drawRoundedRect(box, 6, 6)
        painter.setPen(QColor("#F3EFEA"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

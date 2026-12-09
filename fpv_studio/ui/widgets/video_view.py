"""Affichage vidéo faible latence + HUD + sélection de zones à la souris.

Le widget ne copie pas l'image : il référence le tableau NumPy de la capture
(Format_BGR888, aucune conversion de couleur) et le dessine au prochain repaint.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPaintEvent, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

from ...config import Rect
from ...core.signal_detector import SignalState
from .. import theme

ASPECT_RATIOS = {"4:3": 4 / 3, "16:9": 16 / 9}


class Mode(Enum):
    NONE = "none"
    SELECT_OCR = "ocr"
    SELECT_ZONE = "zone"
    PICK_COLOR = "color"


@dataclass(frozen=True)
class HudState:
    recording: bool = False
    rec_time: str = ""
    fps: float = 0.0
    signal: SignalState | None = None
    voltage: str = ""
    voltage_level: str = "ok"  # ok | warn | crit
    lap_current: str = ""
    lap_last: str = ""
    lap_best: str = ""


def fit_rect(width: float, height: float, aspect: float) -> QRectF:
    if width / max(height, 1) > aspect:
        target_w = height * aspect
        return QRectF((width - target_w) / 2, 0, target_w, height)
    target_h = width / aspect
    return QRectF(0, (height - target_h) / 2, width, target_h)


class VideoView(QWidget):
    rect_selected = pyqtSignal(object, object)  # Mode, Rect normalisé
    point_picked = pyqtSignal(float, float)
    double_clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(320, 240)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMouseTracking(True)
        self._frame: np.ndarray | None = None
        self._aspect = "4:3"
        self._smooth = True
        self._mode = Mode.NONE
        self._drag_start: QPointF | None = None
        self._drag_now: QPointF | None = None
        self._ocr_roi: Rect | None = None
        self._race_zone: Rect | None = None
        self._hud = HudState()
        self._placeholder = "Aucun signal — sélectionnez un périphérique vidéo"

    # -- API
    def set_frame(self, frame: np.ndarray | None) -> None:
        self._frame = frame
        self.update()

    def set_aspect(self, aspect: str) -> None:
        self._aspect = aspect
        self.update()

    def set_smooth(self, smooth: bool) -> None:
        self._smooth = smooth

    def set_overlays(self, ocr_roi: Rect | None, race_zone: Rect | None) -> None:
        self._ocr_roi, self._race_zone = ocr_roi, race_zone
        self.update()

    def set_hud(self, hud: HudState) -> None:
        self._hud = hud

    def set_placeholder(self, text: str) -> None:
        self._placeholder = text
        self.update()

    def set_mode(self, mode: Mode) -> None:
        self._mode = mode
        cursor = Qt.CursorShape.ArrowCursor if mode is Mode.NONE else Qt.CursorShape.CrossCursor
        self.setCursor(cursor)
        self.update()

    # -- géométrie
    def _target_rect(self) -> QRectF:
        if self._frame is not None and self._aspect not in ASPECT_RATIOS:
            height, width = self._frame.shape[:2]
            aspect = width / max(1, height)
        else:
            aspect = ASPECT_RATIOS.get(self._aspect, 4 / 3)
        return fit_rect(self.width(), self.height(), aspect)

    def _to_normalized(self, point: QPointF) -> tuple[float, float]:
        rect = self._target_rect()
        nx = (point.x() - rect.x()) / max(rect.width(), 1)
        ny = (point.y() - rect.y()) / max(rect.height(), 1)
        return min(max(nx, 0.0), 1.0), min(max(ny, 0.0), 1.0)

    def _from_normalized(self, rect: Rect) -> QRectF:
        target = self._target_rect()
        x, y, w, h = rect
        return QRectF(target.x() + x * target.width(), target.y() + y * target.height(),
                      w * target.width(), h * target.height())

    # -- souris
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._mode is Mode.PICK_COLOR:
            self.point_picked.emit(*self._to_normalized(event.position()))
            return
        if self._mode in (Mode.SELECT_OCR, Mode.SELECT_ZONE):
            self._drag_start = self._drag_now = event.position()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_start is not None:
            self._drag_now = event.position()
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_start is None:
            return
        x0, y0 = self._to_normalized(self._drag_start)
        x1, y1 = self._to_normalized(event.position())
        mode = self._mode
        self._drag_start = self._drag_now = None
        rect = (min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
        if rect[2] > 0.01 and rect[3] > 0.01:
            self.rect_selected.emit(mode, rect)
        self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._mode is Mode.NONE:
            self.double_clicked.emit()

    # -- rendu
    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.VIDEO_BG))
        frame = self._frame
        if frame is None:
            painter.setPen(QColor("#9C968C"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._placeholder)
            return
        height, width = frame.shape[:2]
        image = QImage(frame.data, width, height, frame.strides[0], QImage.Format.Format_BGR888)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self._smooth)
        painter.drawImage(self._target_rect(), image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._paint_overlays(painter)
        self._paint_hud(painter)

    def _paint_overlays(self, painter: QPainter) -> None:
        for rect, color, label in ((self._ocr_roi, "#F2C14E", "OCR tension"), (self._race_zone, "#6FC3DF", "Zone Race")):
            if rect is None:
                continue
            area = self._from_normalized(rect)
            painter.setPen(QPen(QColor(color), 1.5, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(area, 4, 4)
            painter.drawText(area.topLeft() + QPointF(4, -5), label)
        if self._drag_start is not None and self._drag_now is not None:
            painter.setPen(QPen(QColor(theme.ACCENT_SOFT), 2))
            painter.setBrush(QColor(168, 134, 90, 60))
            painter.drawRect(QRectF(self._drag_start, self._drag_now).normalized())
        if self._mode is not Mode.NONE:
            prompts = {Mode.SELECT_OCR: "Tracez un rectangle autour de la tension OSD",
                       Mode.SELECT_ZONE: "Tracez la zone de détection de la porte",
                       Mode.PICK_COLOR: "Cliquez sur la couleur de la porte / du cerceau"}
            self._badge(painter, QPointF(self.width() / 2, 22), prompts[self._mode], "#A8865A", center=True)

    def _badge(self, painter: QPainter, anchor: QPointF, text: str, color: str, center: bool = False,
               right: bool = False) -> None:
        painter.setFont(theme.mono_font(10, bold=True))
        metrics = painter.fontMetrics()
        width, height = metrics.horizontalAdvance(text) + 18, metrics.height() + 8
        x = anchor.x() - width / 2 if center else anchor.x() - width if right else anchor.x()
        box = QRectF(x, anchor.y(), width, height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(20, 22, 24, 170))
        painter.drawRoundedRect(box, 7, 7)
        painter.setPen(QColor(color))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_hud(self, painter: QPainter) -> None:
        hud, rect = self._hud, self._target_rect()
        left, right = rect.left() + 12, rect.right() - 12
        top, bottom = rect.top() + 12, rect.bottom() - 40
        if hud.recording:
            self._badge(painter, QPointF(left, top), f"● REC {hud.rec_time}", "#FF6B66")
        status = {SignalState.SNOW: ("NEIGE", "#F2C14E"), SignalState.NO_SIGNAL: ("PAS DE SIGNAL", "#FF6B66")}
        signal_text, signal_color = status.get(hud.signal, (f"{hud.fps:4.1f} FPS", "#E9E4DC"))
        self._badge(painter, QPointF(right, top), signal_text, signal_color, right=True)
        if hud.voltage:
            colors = {"ok": "#8FD19E", "warn": "#F2C14E", "crit": "#FF6B66"}
            self._badge(painter, QPointF(left, bottom), hud.voltage, colors.get(hud.voltage_level, "#E9E4DC"))
        if hud.lap_current:
            text = f"⏱ {hud.lap_current}"
            if hud.lap_best:
                text += f"   ★ {hud.lap_best}"
            self._badge(painter, QPointF(right, bottom), text, "#E9E4DC", right=True)

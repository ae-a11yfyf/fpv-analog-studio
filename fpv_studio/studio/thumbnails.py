"""Génération des miniatures de la galerie en arrière-plan."""

from __future__ import annotations

import logging

import cv2
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage

log = logging.getLogger(__name__)

THUMB_WIDTH = 200


def bgr_to_qimage(frame) -> QImage:
    height, width = frame.shape[:2]
    return QImage(frame.data, width, height, frame.strides[0], QImage.Format.Format_BGR888).copy()


class ThumbnailLoader(QThread):
    thumbnail_ready = pyqtSignal(str, QImage, float)  # chemin, image, durée (s)

    def __init__(self, paths: tuple[str, ...]) -> None:
        super().__init__()
        self._paths = paths
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        for path in self._paths:
            if self._cancelled:
                return
            cap = cv2.VideoCapture(path)
            try:
                fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
                frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
                cap.set(cv2.CAP_PROP_POS_FRAMES, min(frames * 0.2, fps * 3))
                ok, frame = cap.read()
            finally:
                cap.release()
            if not ok or frame is None:
                continue
            height = int(frame.shape[0] * THUMB_WIDTH / frame.shape[1])
            small = cv2.resize(frame, (THUMB_WIDTH, height), interpolation=cv2.INTER_AREA)
            self.thumbnail_ready.emit(path, bgr_to_qimage(small), frames / fps if fps else 0.0)

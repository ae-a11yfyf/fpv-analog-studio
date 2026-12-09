"""Sources d'images : carte d'acquisition UVC (OpenCV/DirectShow) ou mire de simulation."""

from __future__ import annotations

import logging
import math
import time
from typing import Protocol

import cv2
import numpy as np

from ..core.devices import TEST_PATTERN_INDEX

log = logging.getLogger(__name__)

STANDARD_SIZES = {"PAL": (720, 576), "NTSC": (720, 480)}


class FrameSource(Protocol):
    def read(self) -> tuple[bool, np.ndarray | None]: ...

    def release(self) -> None: ...

    @property
    def description(self) -> str: ...


class CameraSource:
    """Capture faible latence : backend DirectShow, tampon minimal, lecture bloquante cadencée par la carte."""

    def __init__(self, cap: cv2.VideoCapture, backend: str) -> None:
        self._cap = cap
        self._backend = backend

    @property
    def description(self) -> str:
        width = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        return f"{width}x{height} via {self._backend}"

    def read(self) -> tuple[bool, np.ndarray | None]:
        return self._cap.read()

    def release(self) -> None:
        self._cap.release()


class TestPatternSource:
    """Mire animée : horizon, OSD tension, porte rouge périodique et rafales de neige."""

    def __init__(self, standard: str, fps: float = 50.0) -> None:
        self._width, self._height = STANDARD_SIZES.get(standard, STANDARD_SIZES["PAL"])
        self._period = 1.0 / fps
        self._start = time.perf_counter()
        self._next = self._start
        self._rng = np.random.default_rng()
        ys = np.linspace(0, 1, self._height, dtype=np.float32)[:, None]
        self._sky = np.repeat(ys, self._width, axis=1)

    @property
    def description(self) -> str:
        return f"{self._width}x{self._height} simulation"

    def release(self) -> None:
        return None

    def _pace(self) -> None:
        self._next += self._period
        delay = self._next - time.perf_counter()
        if delay > 0:
            time.sleep(delay)
        else:
            self._next = time.perf_counter()

    def _scene(self, t: float) -> np.ndarray:
        horizon = 0.5 + 0.15 * math.sin(t * 0.7)
        tilt = (self._sky - horizon) * 255
        frame = np.empty((self._height, self._width, 3), dtype=np.uint8)
        frame[..., 0] = np.clip(170 - tilt * 0.6, 0, 255)  # B
        frame[..., 1] = np.clip(150 + tilt * 0.2, 0, 255)  # G
        frame[..., 2] = np.clip(120 + tilt * 0.4, 0, 255)  # R
        return frame

    def _draw_gate(self, frame: np.ndarray, t: float) -> None:
        phase = t % 8.0
        if phase > 2.0:
            return
        radius = int(20 + (phase / 2.0) ** 2 * self._height * 0.9)
        center = (self._width // 2, self._height // 2)
        cv2.circle(frame, center, radius, (40, 40, 220), thickness=max(6, radius // 5))

    def _draw_osd(self, frame: np.ndarray, t: float) -> None:
        voltage = max(13.2, 16.8 - t * 0.02)
        cv2.putText(frame, f"{voltage:.1f}V", (40, self._height - 40), cv2.FONT_HERSHEY_SIMPLEX, 1.1,
                    (0, 0, 0), 6, cv2.LINE_AA)
        cv2.putText(frame, f"{voltage:.1f}V", (40, self._height - 40), cv2.FONT_HERSHEY_SIMPLEX, 1.1,
                    (255, 255, 255), 2, cv2.LINE_AA)
        cv2.putText(frame, "SIM FPV", (self._width - 170, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                    (255, 255, 255), 2, cv2.LINE_AA)

    def read(self) -> tuple[bool, np.ndarray | None]:
        self._pace()
        t = time.perf_counter() - self._start
        if 20.0 <= t % 30.0 < 21.5:  # rafale de neige (coupure derrière un mur)
            return True, self._rng.integers(0, 256, (self._height, self._width, 3), dtype=np.uint8)
        frame = self._scene(t)
        self._draw_gate(frame, t)
        self._draw_osd(frame, t)
        shift = int(3 * math.sin(t * 3))  # léger peigne d'entrelacement
        frame[1::2] = np.roll(frame[1::2], shift, axis=1)
        return True, frame


def open_camera(index: int, standard: str) -> CameraSource | None:
    width, height = STANDARD_SIZES.get(standard, STANDARD_SIZES["PAL"])
    for backend, name in ((cv2.CAP_DSHOW, "DirectShow"), (cv2.CAP_MSMF, "Media Foundation")):
        cap = cv2.VideoCapture(index, backend)
        if not cap.isOpened():
            cap.release()
            continue
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        log.info("Périphérique %d ouvert via %s", index, name)
        return CameraSource(cap, name)
    return None


def open_source(index: int, standard: str) -> FrameSource | None:
    if index == TEST_PATTERN_INDEX:
        return TestPatternSource(standard)
    return open_camera(index, standard)

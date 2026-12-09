"""Lecteur vidéo threadé, avec lecture synchronisée d'une seconde vidéo (comparateur Avant/Après).

La vidéo B (rendu) est synchronisée sur la vidéo A (source) via : t_B = (t_A − offset) × scale
(offset = début de découpe, scale = 2 pour un ralenti 0.5x).
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np
from PyQt6.QtCore import QThread, pyqtSignal

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class TimeMapping:
    offset_s: float = 0.0
    scale: float = 1.0

    def map(self, t_a: float) -> float:
        return (t_a - self.offset_s) * self.scale


@dataclass(frozen=True)
class OpenRequest:
    path_a: str
    path_b: str | None = None
    mapping: TimeMapping = TimeMapping()


class _Reader:
    def __init__(self, path: str) -> None:
        self.cap = cv2.VideoCapture(path)
        if not self.cap.isOpened():
            raise OSError(f"Lecture impossible : {path}")
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 25.0
        frames = self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
        self.duration = frames / self.fps if self.fps else 0.0
        self.last: np.ndarray | None = None

    def position(self) -> float:
        return self.cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0

    def read(self) -> np.ndarray | None:
        ok, frame = self.cap.read()
        if ok:
            self.last = frame
        return frame if ok else None

    def seek(self, t: float) -> np.ndarray | None:
        self.cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000.0)
        return self.read()

    def advance_to(self, t: float) -> np.ndarray | None:
        """Avance séquentiellement jusqu'à l'image couvrant l'instant t (sans seek coûteux)."""
        if t < 0:
            return None
        while self.position() + 0.5 / self.fps < t:
            if not self.cap.grab():
                return self.last
        return self.read() if self.last is None or self.position() <= t + 1.0 / self.fps else self.last

    def release(self) -> None:
        self.cap.release()


class PlayerWorker(QThread):
    frame_ready = pyqtSignal()  # récupérer l'image avec take_latest() (pas d'accumulation d'images)
    opened = pyqtSignal(float, float)  # durée, fps
    playing_changed = pyqtSignal(bool)
    error = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self._commands: queue.Queue[tuple] = queue.Queue()
        self._a: _Reader | None = None
        self._b: _Reader | None = None
        self._mapping = TimeMapping()
        self._playing = False
        self._mailbox_lock = threading.Lock()
        self._latest: tuple | None = None
        self._notified = False

    def take_latest(self) -> tuple | None:
        """(image A, image B|None, temps A) le plus récent ; les images non affichées sont écrasées."""
        with self._mailbox_lock:
            self._notified = False
            return self._latest

    def _publish(self, frame_a, frame_b, t: float) -> None:
        with self._mailbox_lock:
            self._latest = (frame_a, frame_b, t)
            notify = not self._notified
            self._notified = True
        if notify:
            self.frame_ready.emit()

    # -- API thread-safe
    def open(self, request: OpenRequest) -> None:
        self._commands.put(("open", request))

    def play(self) -> None:
        self._commands.put(("play",))

    def pause(self) -> None:
        self._commands.put(("pause",))

    def toggle(self) -> None:
        self._commands.put(("toggle",))

    def seek(self, t: float) -> None:
        self._commands.put(("seek", t))

    def shutdown(self) -> None:
        self._commands.put(("quit",))
        self.wait(3000)

    # -- boucle
    def run(self) -> None:
        next_tick = time.perf_counter()
        while True:
            try:
                command = self._commands.get(timeout=0.0 if self._playing else 0.1)
                if not self._handle(command):
                    break
                next_tick = time.perf_counter()
                continue
            except queue.Empty:
                pass
            if self._playing and self._a:
                next_tick = self._play_step(next_tick)
        self._close()

    def _handle(self, command: tuple) -> bool:
        name = command[0]
        if name == "quit":
            return False
        if name == "open":
            self._open(command[1])
        elif name in ("play", "pause", "toggle") and self._a:
            playing = {"play": True, "pause": False, "toggle": not self._playing}[name]
            self._set_playing(playing)
        elif name == "seek" and self._a:
            self._seek(command[1])
        return True

    def _set_playing(self, playing: bool) -> None:
        if playing != self._playing:
            self._playing = playing
            self.playing_changed.emit(playing)

    def _open(self, request: OpenRequest) -> None:
        self._close()
        try:
            self._a = _Reader(request.path_a)
            self._b = _Reader(request.path_b) if request.path_b else None
        except OSError as exc:
            self._close()
            self.error.emit(str(exc))
            return
        self._mapping = request.mapping
        self.opened.emit(self._a.duration, self._a.fps)
        self._seek(request.mapping.offset_s if self._b else 0.0)

    def _seek(self, t: float) -> None:
        assert self._a
        frame_a = self._a.seek(t)
        if frame_a is None:
            return
        frame_b = self._b.seek(self._mapping.map(t)) if self._b and self._mapping.map(t) >= 0 else None
        self._publish(frame_a, frame_b, t)

    def _play_step(self, next_tick: float) -> float:
        assert self._a
        delay = next_tick - time.perf_counter()
        if delay > 0:
            time.sleep(min(delay, 0.01))
            return next_tick
        frame_a = self._a.read()
        if frame_a is None:
            self._set_playing(False)
            return next_tick
        t = self._a.position()
        frame_b = self._b.advance_to(self._mapping.map(t)) if self._b else None
        self._publish(frame_a, frame_b, t)
        return next_tick + 1.0 / self._a.fps

    def _close(self) -> None:
        for reader in (self._a, self._b):
            if reader:
                reader.release()
        self._a = self._b = None
        self._set_playing(False)

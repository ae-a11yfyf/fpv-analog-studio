"""Thread de capture : lecture → classification du signal → filtres → diffusion.

Règle d'or de latence : ce thread ne fait JAMAIS d'attente sur un consommateur.
Les consommateurs (affichage, DVR, OCR, Race) ne reçoivent qu'une référence vers la
dernière image (boîte aux lettres), les images en retard sont simplement écrasées.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from PyQt6.QtCore import QThread, pyqtSignal

from ..core.frame_ops import FilterConfig, FrameProcessor
from ..qt_threads import stop_or_retire
from ..core.signal_detector import SignalState, SignalTracker, classify_signal, measure_signal
from .sources import open_source

log = logging.getLogger(__name__)

STATS_PERIOD_S = 0.5
MAX_READ_FAILURES = 25


@dataclass(frozen=True)
class FramePacket:
    seq: int
    at: float
    raw: np.ndarray
    processed: np.ndarray
    state: SignalState
    noise: float


@dataclass(frozen=True)
class CaptureStats:
    fps: float
    process_ms: float
    width: int
    height: int
    state: SignalState
    noise: float
    stable_signal: bool


Consumer = Callable[[FramePacket], None]


class CaptureWorker(QThread):
    frame_ready = pyqtSignal()
    stats_ready = pyqtSignal(object)
    signal_changed = pyqtSignal(bool)
    status = pyqtSignal(str, bool)

    def __init__(self, device_index: int, standard: str, filters: FilterConfig, snow_threshold: float,
                 release_s: float) -> None:
        super().__init__()
        self._device_index = device_index
        self._standard = standard
        self._filters = filters
        self._snow_threshold = snow_threshold
        self._release_s = release_s
        self._tracker = SignalTracker(release_s=release_s)
        self._consumers: tuple[Consumer, ...] = ()
        self._running = True
        self._lock = threading.Lock()
        self._latest: FramePacket | None = None
        self._notified = False

    # -- configuration à chaud (affectations atomiques de références immuables)
    def set_filters(self, filters: FilterConfig) -> None:
        self._filters = filters

    def set_snow_threshold(self, value: float) -> None:
        self._snow_threshold = value

    def set_release_delay(self, seconds: float) -> None:
        self._release_s = seconds
        self._tracker.set_release(seconds)

    def set_consumers(self, consumers: tuple[Consumer, ...]) -> None:
        self._consumers = consumers

    def stop(self) -> None:
        self._running = False
        stop_or_retire(self)

    # -- boîte aux lettres pour l'UI
    def take_latest(self) -> FramePacket | None:
        with self._lock:
            self._notified = False
            return self._latest

    def peek_latest(self) -> FramePacket | None:
        return self._latest

    def _publish(self, packet: FramePacket) -> None:
        with self._lock:
            self._latest = packet
            must_notify = not self._notified
            self._notified = True
        if must_notify:
            self.frame_ready.emit()

    # -- boucle principale
    def run(self) -> None:
        processor = FrameProcessor()
        while self._running:
            source = open_source(self._device_index, self._standard)
            if source is None:
                self.status.emit("Périphérique indisponible — nouvel essai…", False)
                self._sleep_interruptible(1.5)
                continue
            self.status.emit(f"Connecté : {source.description}", True)
            try:
                self._capture_loop(source, processor)
            finally:
                source.release()
            if self._tracker.stable:  # flux perdu : on signale immédiatement la perte
                self._tracker = SignalTracker(release_s=self._release_s)
                self.signal_changed.emit(False)
        log.info("Thread de capture arrêté")

    def _sleep_interruptible(self, seconds: float) -> None:
        end = time.perf_counter() + seconds
        while self._running and time.perf_counter() < end:
            self.msleep(50)

    def _capture_loop(self, source, processor: FrameProcessor) -> None:
        failures, seq, frames, proc_total = 0, 0, 0, 0.0
        last_stats, last_stable = time.perf_counter(), self._tracker.stable
        while self._running:
            ok, frame = source.read()
            if not ok or frame is None:
                failures += 1
                if self._tracker.update(False, time.perf_counter()) != last_stable:
                    last_stable = self._tracker.stable  # carte débranchée : l'Auto-REC doit s'arrêter
                    self.signal_changed.emit(last_stable)
                if failures > MAX_READ_FAILURES:
                    self.status.emit("Flux interrompu — reconnexion…", False)
                    return
                self.msleep(10)
                continue
            failures = 0
            started = time.perf_counter()
            metrics = measure_signal(frame)
            state = classify_signal(metrics, self._snow_threshold)
            processed = processor.process(frame, self._filters)
            proc_total += time.perf_counter() - started
            stable = self._tracker.update(state is SignalState.VALID, started)
            if stable != last_stable:
                last_stable = stable
                self.signal_changed.emit(stable)
            seq += 1
            packet = FramePacket(seq, started, frame, processed, state, metrics.noise)
            self._dispatch(packet)
            self._publish(packet)
            frames += 1
            now = time.perf_counter()
            if now - last_stats >= STATS_PERIOD_S:
                height, width = frame.shape[:2]
                self.stats_ready.emit(CaptureStats(frames / (now - last_stats), proc_total / frames * 1000,
                                                   width, height, state, metrics.noise, stable))
                frames, proc_total, last_stats = 0, 0.0, now

    def _dispatch(self, packet: FramePacket) -> None:
        for consumer in self._consumers:
            try:
                consumer(packet)
            except Exception:  # noqa: BLE001 - un consommateur défaillant ne doit jamais couper le live
                log.exception("Consommateur d'images en erreur")

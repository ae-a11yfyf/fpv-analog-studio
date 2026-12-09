"""Workers d'analyse (OCR tension, Mode Race) : chacun dans son propre thread.

Ils reçoivent la dernière image par `offer()` (non bloquant) et sautent les images
arrivées pendant un traitement : la vidéo live n'attend jamais l'analyse.
"""

from __future__ import annotations

import logging
import threading
import time

from PyQt6.QtCore import QThread, pyqtSignal

from ..config import OcrSettings, RaceSettings
from ..core.color_tracker import ColorTarget, color_coverage, crop_normalized
from ..core.lap_timer import GateDetector, LapTimer
from ..core.signal_detector import SignalState
from ..core.voltage_monitor import VoltageMonitor, parse_voltage
from ..core.voltage_ocr import TesseractReader
from ..qt_threads import stop_or_retire
from .capture_worker import FramePacket

log = logging.getLogger(__name__)


class LatestFrameWorker(QThread):
    def __init__(self) -> None:
        super().__init__()
        self._cond = threading.Condition()
        self._packet: FramePacket | None = None
        self._running = True

    def offer(self, packet: FramePacket) -> None:
        with self._cond:
            self._packet = packet
            self._cond.notify()

    def stop(self) -> None:
        with self._cond:
            self._running = False
            self._cond.notify()
        stop_or_retire(self)

    def run(self) -> None:
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._packet is not None or not self._running, timeout=0.5)
                if not self._running:
                    return
                packet, self._packet = self._packet, None
            if packet is not None:
                try:
                    self.handle(packet)
                except Exception:  # noqa: BLE001
                    log.exception("Erreur dans %s", type(self).__name__)

    def handle(self, packet: FramePacket) -> None:
        raise NotImplementedError


class RaceWorker(LatestFrameWorker):
    coverage_changed = pyqtSignal(float)
    gate_event = pyqtSignal(object)

    def __init__(self, settings: RaceSettings) -> None:
        super().__init__()
        self._timer = LapTimer(settings.min_lap_s)
        self._apply(settings)

    def _apply(self, settings: RaceSettings) -> None:
        previous = getattr(self, "_settings", None)
        thresholds = (settings.enter_threshold, settings.exit_threshold)
        if previous is None or thresholds != (previous.enter_threshold, previous.exit_threshold):
            self._detector = GateDetector(*thresholds)  # sinon on conserve l'état « dans la porte »
        self._timer.set_min_lap(settings.min_lap_s)
        self._settings = settings
        hsv = settings.target_hsv
        self._target = None if hsv is None else ColorTarget(
            hsv[0], hsv[1], hsv[2], settings.hue_tolerance, settings.sat_min, settings.val_min)

    def update_settings(self, settings: RaceSettings) -> None:
        if settings != self._settings:
            self._apply(settings)

    def reset(self) -> None:
        self._timer = LapTimer(self._settings.min_lap_s)
        self._detector = GateDetector(self._settings.enter_threshold, self._settings.exit_threshold)

    @property
    def timer(self) -> LapTimer:
        return self._timer

    def handle(self, packet: FramePacket) -> None:
        if self._target is None or packet.state is not SignalState.VALID:
            return  # la neige ne doit jamais déclencher un faux passage
        coverage = color_coverage(packet.processed, self._target, self._settings.zone)
        self.coverage_changed.emit(coverage)
        if self._detector.update(coverage):
            self.gate_event.emit(self._timer.gate(packet.at))


class OcrWorker(LatestFrameWorker):
    reading = pyqtSignal(object)
    alert = pyqtSignal(object)
    raw_text = pyqtSignal(str)
    status = pyqtSignal(str)

    def __init__(self, settings: OcrSettings) -> None:
        super().__init__()
        self._settings = settings
        self._reader = TesseractReader(settings.tesseract_path)
        self._monitor = VoltageMonitor(settings.critical_cell_v, settings.cell_count)
        self._last_run = 0.0

    @property
    def available(self) -> bool:
        return self._reader.available

    @property
    def unavailable_reason(self) -> str:
        return self._reader.unavailable_reason

    def update_settings(self, settings: OcrSettings) -> None:
        if (settings.critical_cell_v, settings.cell_count) != (self._settings.critical_cell_v,
                                                                 self._settings.cell_count):
            self._monitor = VoltageMonitor(settings.critical_cell_v, settings.cell_count)
        self._settings = settings

    def handle(self, packet: FramePacket) -> None:
        now = time.perf_counter()
        if now - self._last_run < self._settings.interval_ms / 1000.0:
            return
        self._last_run = now
        if self._settings.roi is None:
            self.status.emit("Sélectionnez la zone de tension sur la vidéo")
            return
        if packet.state is not SignalState.VALID:
            return
        text = self._reader.read_text(crop_normalized(packet.processed, self._settings.roi))
        self.raw_text.emit(text)
        value = parse_voltage(text)
        if value is None:
            return
        reading, alert = self._monitor.update(value, packet.at)
        if reading:
            self.reading.emit(reading)
        if alert:
            self.alert.emit(alert)

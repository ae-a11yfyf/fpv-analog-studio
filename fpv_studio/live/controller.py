"""Orchestration du live : capture, DVR, Auto-REC, OCR, Mode Race et annonces vocales."""

from __future__ import annotations

import logging
import threading
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from ..config import AppSettings, DvrSettings, OcrSettings, RaceSettings
from ..core.devices import Device, enumerate_audio_devices, enumerate_video_devices
from ..core.dvr_command import RecordSpec
from ..core.ffmpeg_locator import FfmpegInfo
from ..core.frame_ops import FilterConfig
from ..core.lap_timer import GateEvent, spoken_lap_time
from ..core.tts import TtsService
from ..core.voltage_monitor import AlertEvent
from ..paths import default_videos_dir, ensure_dir
from .analysis_workers import OcrWorker, RaceWorker
from .capture_worker import CaptureWorker, FramePacket
from .recorder import Recorder, RecordingPlan
from .sources import STANDARD_SIZES

log = logging.getLogger(__name__)


class LiveController(QObject):
    frame_ready = pyqtSignal()
    stats_ready = pyqtSignal(object)
    capture_status = pyqtSignal(str, bool)
    signal_changed = pyqtSignal(bool)
    devices_listed = pyqtSignal(object, object)  # (vidéo, audio)
    recording_changed = pyqtSignal(bool)
    recording_finalized = pyqtSignal(str)
    message = pyqtSignal(str, str)  # (niveau, texte)
    voltage_reading = pyqtSignal(object)
    voltage_alert = pyqtSignal(object)
    ocr_text = pyqtSignal(str)
    race_coverage = pyqtSignal(float)
    race_event = pyqtSignal(object)

    def __init__(self, settings: AppSettings, ffmpeg: FfmpegInfo | None, tts: TtsService) -> None:
        super().__init__()
        self._settings = settings
        self._ffmpeg = ffmpeg
        self._tts = tts
        self._capture: CaptureWorker | None = None
        self._ocr: OcrWorker | None = None
        self._race: RaceWorker | None = None
        self._recorder = Recorder()
        self._recorder.recording_changed.connect(self._on_recording_changed)
        self._recorder.error.connect(lambda text: self.message.emit("error", text))
        self._recorder.finalized.connect(self.recording_finalized)

    # ------------------------------------------------------------------ accès
    @property
    def recorder(self) -> Recorder:
        return self._recorder

    @property
    def race_worker(self) -> RaceWorker | None:
        return self._race

    def take_latest(self) -> FramePacket | None:
        return self._capture.take_latest() if self._capture else None

    def peek_latest(self) -> FramePacket | None:
        return self._capture.peek_latest() if self._capture else None

    def set_ffmpeg(self, ffmpeg: FfmpegInfo | None) -> None:
        self._ffmpeg = ffmpeg

    # ------------------------------------------------------------------ périphériques
    def refresh_devices(self) -> None:
        ffmpeg_path = self._ffmpeg.ffmpeg if self._ffmpeg else None

        def work() -> None:
            video = enumerate_video_devices(ffmpeg_path)
            audio = enumerate_audio_devices(ffmpeg_path)
            self.devices_listed.emit(video, audio)

        threading.Thread(target=work, name="device-scan", daemon=True).start()

    # ------------------------------------------------------------------ capture
    def start_capture(self, device: Device) -> None:
        self.stop_capture()
        live, dvr = self._settings.live, self._settings.dvr
        worker = CaptureWorker(device.index, live.standard, FilterConfig.from_live(live),
                               dvr.snow_threshold, dvr.auto_rec_grace_s)
        worker.frame_ready.connect(self.frame_ready)
        worker.stats_ready.connect(self.stats_ready)
        worker.status.connect(self.capture_status)
        worker.signal_changed.connect(self._on_signal_changed)
        self._capture = worker
        self._sync_consumers()
        worker.start(QThread.Priority.TimeCriticalPriority)

    def stop_capture(self) -> None:
        if self._capture:
            self._capture.stop()
            self._capture = None

    def apply_settings(self, settings: AppSettings) -> None:
        self._settings = settings
        if self._capture:
            self._capture.set_filters(FilterConfig.from_live(settings.live))
            self._capture.set_snow_threshold(settings.dvr.snow_threshold)
            self._capture.set_release_delay(settings.dvr.auto_rec_grace_s)
        if self._race:
            self._race.update_settings(settings.race)
        if self._ocr:
            self._ocr.update_settings(settings.ocr)
        self._tts.set_enabled(settings.tts_enabled)

    def _sync_consumers(self) -> None:
        if not self._capture:
            return
        consumers = [self._recorder.push]
        if self._ocr:
            consumers.append(self._ocr.offer)
        if self._race:
            consumers.append(self._race.offer)
        self._capture.set_consumers(tuple(consumers))

    # ------------------------------------------------------------------ DVR
    def toggle_recording(self) -> None:
        if self._recorder.recording:
            self._recorder.stop()
        else:
            self.start_recording()

    def start_recording(self) -> bool:
        if self._recorder.recording:
            return True
        if not self._ffmpeg:
            self.message.emit("error", "FFmpeg est introuvable : impossible d'enregistrer. Voir le guide en bas.")
            return False
        try:
            self._recorder.start(self._build_plan(self._settings.dvr))
            return True
        except (RuntimeError, OSError) as exc:
            self.message.emit("error", str(exc))
            return False

    def stop_recording(self) -> None:
        self._recorder.stop()

    def _build_plan(self, dvr: DvrSettings) -> RecordingPlan:
        packet = self.peek_latest()
        if packet is not None:
            height, width = packet.raw.shape[:2]
        else:
            width, height = STANDARD_SIZES[self._settings.live.standard]
        folder = ensure_dir(dvr.output_dir or default_videos_dir())
        stamp = datetime.now().strftime("FPV_%Y-%m-%d_%H-%M-%S-%f")[:-3]  # millisecondes : jamais d'écrasement
        main = RecordSpec(
            ffmpeg=self._ffmpeg.ffmpeg if self._ffmpeg else "ffmpeg",
            output=str(Path(folder) / f"{stamp}.{dvr.container}"),
            width=width, height=height, fps=dvr.fps, container=dvr.container,
            resolution=dvr.resolution, aspect=self._settings.live.aspect,
            bitrate_kbps=dvr.bitrate_kbps, encoder=dvr.encoder,
            audio_device=dvr.audio_device if dvr.record_audio and dvr.audio_device else None,
            input_thread_queue=bool(self._ffmpeg and self._ffmpeg.supports_input_option("thread_queue_size")),
        )
        raw = None
        if dvr.dual_stream:
            raw = replace(main, output=str(Path(folder) / f"{stamp}_brut.{dvr.container}"), resolution="native")
        return RecordingPlan(main, raw, dvr.anti_snow)

    def _on_recording_changed(self, recording: bool) -> None:
        self.recording_changed.emit(recording)

    def _on_signal_changed(self, valid: bool) -> None:
        self.signal_changed.emit(valid)
        if not self._settings.dvr.auto_rec:
            return
        if valid and not self._recorder.recording:
            if self.start_recording():
                self.message.emit("info", "Auto-REC : signal vidéo détecté, enregistrement démarré")
        elif not valid and self._recorder.recording:
            self._recorder.stop()
            self.message.emit("info", "Auto-REC : signal perdu, enregistrement arrêté")

    # ------------------------------------------------------------------ OCR (Option A)
    def set_ocr_enabled(self, enabled: bool) -> bool:
        if enabled and self._ocr is None:
            worker = OcrWorker(self._settings.ocr)
            if not worker.available:
                self.message.emit("warning", f"OCR indisponible : {worker.unavailable_reason}")
                return False
            worker.reading.connect(self.voltage_reading)
            worker.alert.connect(self._on_voltage_alert)
            worker.raw_text.connect(self.ocr_text)
            worker.status.connect(lambda text: self.message.emit("info", text))
            worker.start(QThread.Priority.LowPriority)
            self._ocr = worker
        elif not enabled and self._ocr is not None:
            self._ocr.stop()
            self._ocr = None
        self._sync_consumers()
        return True

    def update_ocr(self, ocr: OcrSettings) -> None:
        if self._ocr:
            self._ocr.update_settings(ocr)

    def _on_voltage_alert(self, alert: AlertEvent) -> None:
        self.voltage_alert.emit(alert)
        if self._settings.ocr.voice_alert:
            self._tts.speak(alert.message, urgent=True)

    # ------------------------------------------------------------------ Race (Option B)
    def set_race_enabled(self, enabled: bool) -> None:
        if enabled and self._race is None:
            worker = RaceWorker(self._settings.race)
            worker.coverage_changed.connect(self.race_coverage)
            worker.gate_event.connect(self._on_gate_event)
            worker.start(QThread.Priority.LowPriority)
            self._race = worker
        elif not enabled and self._race is not None:
            self._race.stop()
            self._race = None
        self._sync_consumers()

    def update_race(self, race: RaceSettings) -> None:
        if self._race:
            self._race.update_settings(race)

    def reset_race(self) -> None:
        if self._race:
            self._race.reset()

    def _on_gate_event(self, event: GateEvent) -> None:
        self.race_event.emit(event)
        if not self._settings.race.announce:
            return
        if event.kind == "start":
            self._tts.speak("Top départ !")
        elif event.kind == "lap" and event.lap:
            best = " Meilleur tour !" if event.is_best and event.lap.number > 1 else ""
            self._tts.speak(f"Tour {event.lap.number}, {spoken_lap_time(event.lap.time_s)}.{best}")

    # ------------------------------------------------------------------ arrêt
    def shutdown(self) -> None:
        self._recorder.stop()
        for worker in (self._ocr, self._race):
            if worker:
                worker.stop()
        self._ocr = self._race = None
        self.stop_capture()
        self._recorder.wait_finalized()  # aucun FFmpeg orphelin après fermeture

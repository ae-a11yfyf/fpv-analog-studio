"""Page « Live & DVR » : vidéo + HUD à gauche, cartes de réglages à droite (Modules 1 et 2)."""

from __future__ import annotations

import time

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from ...config import AppSettings
from ...core.color_tracker import sample_hsv
from ...core.devices import Device
from ...core.ffmpeg_locator import FfmpegInfo
from ...core.lap_timer import GateEvent, format_lap_time
from ...core.ffmpeg_progress import format_duration
from ...core.voltage_monitor import AlertEvent, VoltageReading
from ...live.capture_worker import CaptureStats
from ...live.controller import LiveController
from ..settings_hub import SettingsHub
from ..widgets.video_view import HudState, Mode, VideoView
from .dvr_card import DvrBar, DvrSettingsCard
from .filters_card import FiltersCard
from .smart_cards import OcrCard, RaceCard
from .source_card import SourceCard

HUD_REFRESH_MS = 100
SIDE_PANEL_WIDTH = 405


class LivePage(QWidget):
    def __init__(self, hub: SettingsHub, controller: LiveController) -> None:
        super().__init__()
        self._hub = hub
        self._controller = controller
        self._stats: CaptureStats | None = None
        self._voltage: VoltageReading | None = None
        self._immersive = False

        root = QHBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(10)
        self.video = VideoView()
        left.addWidget(self.video, 1)
        self.dvr_bar = DvrBar()
        left.addWidget(self.dvr_bar)
        root.addLayout(left, 1)

        self.side = QScrollArea()
        self.side.setObjectName("Panel")
        self.side.setWidgetResizable(True)
        self.side.setFixedWidth(SIDE_PANEL_WIDTH)
        self.side.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        cards = QVBoxLayout(content)
        cards.setContentsMargins(0, 0, 8, 0)
        cards.setSpacing(12)
        self.source_card = SourceCard(hub)
        self.filters_card = FiltersCard(hub)
        self.dvr_card = DvrSettingsCard(hub)
        self.ocr_card = OcrCard(hub)
        self.race_card = RaceCard(hub)
        for card in (self.source_card, self.filters_card, self.dvr_card, self.ocr_card, self.race_card):
            cards.addWidget(card)
        cards.addStretch(1)
        self.side.setWidget(content)
        root.addWidget(self.side)

        self._wire()
        self._apply_view_settings(hub.settings)
        self._hud_timer = QTimer(self)
        self._hud_timer.timeout.connect(self._refresh_hud)
        self._hud_timer.start(HUD_REFRESH_MS)

    # ------------------------------------------------------------------ câblage
    def _wire(self) -> None:
        c = self._controller
        c.frame_ready.connect(self._on_frame)
        c.stats_ready.connect(self._on_stats)
        c.capture_status.connect(self.source_card.set_status)
        c.devices_listed.connect(self._on_devices)
        c.recording_changed.connect(self.dvr_bar.set_recording)
        c.voltage_reading.connect(self._on_voltage)
        c.voltage_alert.connect(self._on_alert)
        c.ocr_text.connect(self.ocr_card.on_raw_text)
        c.race_coverage.connect(self.race_card.on_coverage)
        c.race_event.connect(self._on_gate_event)

        self.source_card.refresh_button.clicked.connect(c.refresh_devices)
        self.source_card.device_selected.connect(self._on_device_selected)
        self.dvr_bar.record_clicked.connect(c.toggle_recording)
        self.ocr_card.enable_requested.connect(self._on_ocr_toggle)
        self.ocr_card.select_mode.connect(self.video.set_mode)
        self.race_card.enable_requested.connect(c.set_race_enabled)
        self.race_card.select_mode.connect(self.video.set_mode)
        self.race_card.reset_requested.connect(c.reset_race)
        self.video.rect_selected.connect(self._on_rect_selected)
        self.video.point_picked.connect(self._on_point_picked)
        self._hub.changed.connect(self._apply_view_settings)

    def set_ffmpeg(self, ffmpeg: FfmpegInfo | None) -> None:
        self.dvr_card.set_encoders(ffmpeg.video_encoders if ffmpeg else ())

    # ------------------------------------------------------------------ réactions
    def _on_devices(self, video: tuple[Device, ...], audio: tuple[Device, ...]) -> None:
        self.source_card.set_devices(video)
        self.dvr_card.set_audio_devices(audio)

    def _on_device_selected(self, device: Device) -> None:
        self.video.set_frame(None)
        self._controller.start_capture(device)

    def _on_frame(self) -> None:
        packet = self._controller.take_latest()
        if packet is not None:
            self.video.set_frame(packet.processed)

    def _on_stats(self, stats: CaptureStats) -> None:
        self._stats = stats
        self.filters_card.set_cost(stats.process_ms)
        self.dvr_card.set_noise(stats.noise)
        self.dvr_bar.set_fps(stats.fps)

    def _on_ocr_toggle(self, enabled: bool) -> None:
        if not self._controller.set_ocr_enabled(enabled):
            self.ocr_card.set_enabled_silently(False)
        elif enabled and self._hub.settings.ocr.roi is None:
            self.video.set_mode(Mode.SELECT_OCR)

    def _on_voltage(self, reading: VoltageReading) -> None:
        self._voltage = reading
        self.ocr_card.on_reading(reading)

    def _on_alert(self, alert: AlertEvent) -> None:
        self.ocr_card.on_alert(alert)

    def _on_gate_event(self, event: GateEvent) -> None:
        worker = self._controller.race_worker
        best = worker.timer.best if worker else None
        self.race_card.on_event(event, best.time_s if best else None)

    def _on_rect_selected(self, mode: Mode, rect: tuple[float, float, float, float]) -> None:
        if mode is Mode.SELECT_OCR:
            self._hub.patch("ocr", roi=rect)
        elif mode is Mode.SELECT_ZONE:
            self._hub.patch("race", zone=rect)
        self.video.set_mode(Mode.NONE)

    def _on_point_picked(self, nx: float, ny: float) -> None:
        packet = self._controller.peek_latest()
        self.video.set_mode(Mode.NONE)
        if packet is None:
            return
        hsv = sample_hsv(packet.processed, nx, ny)
        self._hub.patch("race", target_hsv=hsv)
        self.race_card.set_swatch(hsv)

    def _apply_view_settings(self, settings: AppSettings) -> None:
        self.video.set_aspect(settings.live.aspect)
        self.video.set_smooth(settings.live.smooth_scaling)
        self.video.set_overlays(settings.ocr.roi if self.ocr_card.enable_check.isChecked() else None,
                                settings.race.zone if self.race_card.enable_check.isChecked() else None)

    # ------------------------------------------------------------------ HUD (10 Hz)
    def _refresh_hud(self) -> None:
        recorder = self._controller.recorder
        self.dvr_bar.update_stats(recorder.elapsed_s, recorder.bytes_on_disk() if recorder.recording else 0,
                                  recorder.frames_written if recorder.recording else 0)
        worker = self._controller.race_worker
        lap_current = lap_best = ""
        if worker and worker.timer.running:
            elapsed = worker.timer.current_elapsed(time.perf_counter())
            self.race_card.set_current(elapsed)
            lap_current = format_lap_time(elapsed)
            best = worker.timer.best
            lap_best = format_lap_time(best.time_s) if best else ""
        voltage, level = "", "ok"
        if self._voltage and self.ocr_card.enable_check.isChecked():
            critical = self._hub.settings.ocr.critical_cell_v
            cell = self._voltage.cell_v
            voltage = f"🔋 {cell:.2f} V/cell"
            level = "crit" if cell < critical else "warn" if cell < critical + 0.2 else "ok"
        stats = self._stats
        self.video.set_hud(HudState(
            recording=recorder.recording,
            rec_time=format_duration(recorder.elapsed_s),
            fps=stats.fps if stats else 0.0,
            signal=stats.state if stats else None,
            voltage=voltage,
            voltage_level=level,
            lap_current=lap_current,
            lap_best=lap_best,
        ))
        self._apply_view_settings(self._hub.settings)

    # ------------------------------------------------------------------ plein écran
    def set_immersive(self, immersive: bool) -> None:
        self._immersive = immersive
        self.side.setVisible(not immersive)
        self.dvr_bar.setVisible(not immersive)
        margin = 0 if immersive else 14
        self.layout().setContentsMargins(margin, 0 if immersive else 12, margin, 0 if immersive else 12)

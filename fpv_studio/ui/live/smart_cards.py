"""Options intelligentes : A — télémétrie OSD par OCR, B — Mode Race / Lap Timer."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QProgressBar,
    QPushButton,
)

from ...core.lap_timer import GateEvent, format_lap_time
from ...core.voltage_monitor import AlertEvent, VoltageReading
from ..settings_hub import SettingsHub
from ..theme import compact_combo
from ..widgets.card import Card, LabeledSlider, form_row, hint
from ..widgets.video_view import Mode
from ..widgets.voltage_graph import VoltageGraph


def _hsv_to_hex(hsv: tuple[int, int, int] | None) -> str:
    if hsv is None:
        return "transparent"
    return QColor.fromHsv(min(359, hsv[0] * 2), hsv[1], hsv[2]).name()


class OcrCard(Card):
    enable_requested = pyqtSignal(bool)
    select_mode = pyqtSignal(object)  # Mode

    def __init__(self, hub: SettingsHub) -> None:
        enable = QCheckBox("Activer")
        super().__init__("Option A — Télémétrie OSD (OCR)",
                         "Lit la tension batterie de l'OSD Betaflight et alerte à voix haute.", header_widget=enable)
        self.enable_check = enable
        self._hub = hub
        ocr = hub.settings.ocr
        enable.setChecked(False)  # toujours désactivé au démarrage (latence minimale)
        enable.toggled.connect(self.enable_requested)

        top = QHBoxLayout()
        self.voltage_label = QLabel("—.— V")
        self.voltage_label.setObjectName("Metric")
        top.addWidget(self.voltage_label)
        top.addStretch(1)
        zone = QPushButton("▭  Zone de tension")
        zone.setToolTip("Tracez un rectangle autour de la tension affichée dans l'OSD")
        zone.clicked.connect(lambda: self.select_mode.emit(Mode.SELECT_OCR))
        top.addWidget(zone)
        self.add(top)

        self.graph = VoltageGraph()
        self.graph.set_threshold(ocr.critical_cell_v)
        self.add(self.graph)

        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(2.8, 4.2)
        self.threshold.setSingleStep(0.05)
        self.threshold.setDecimals(2)
        self.threshold.setSuffix(" V/cellule")
        self.threshold.setValue(ocr.critical_cell_v)
        self.threshold.valueChanged.connect(self._on_threshold)
        self.add(form_row("Seuil critique", self.threshold))

        self.cells = compact_combo(QComboBox())
        self.cells.addItem("Auto (1re lecture)", 0)
        for count in range(1, 7):
            self.cells.addItem(f"{count}S", count)
        self.cells.setCurrentIndex(max(0, self.cells.findData(ocr.cell_count)))
        self.cells.currentIndexChanged.connect(lambda _: hub.patch("ocr", cell_count=self.cells.currentData()))
        self.add(form_row("Cellules", self.cells))

        self.interval = compact_combo(QComboBox())
        for label, ms in (("2 lectures/s", 500), ("1 lecture/s", 1000), ("4 lectures/s", 250)):
            self.interval.addItem(label, ms)
        self.interval.setCurrentIndex(max(0, self.interval.findData(ocr.interval_ms)))
        self.interval.currentIndexChanged.connect(lambda _: hub.patch("ocr", interval_ms=self.interval.currentData()))
        self.add(form_row("Fréquence", self.interval))

        self.voice = QCheckBox("Alerte vocale (synthèse Windows)")
        self.voice.setChecked(ocr.voice_alert)
        self.voice.toggled.connect(lambda on: hub.patch("ocr", voice_alert=on))
        self.add(self.voice)
        self.raw_label = hint("Texte OCR : —")
        self.add(self.raw_label)

    def _on_threshold(self, value: float) -> None:
        self.graph.set_threshold(value)
        self._hub.patch("ocr", critical_cell_v=value)

    def set_enabled_silently(self, enabled: bool) -> None:
        self.enable_check.blockSignals(True)
        self.enable_check.setChecked(enabled)
        self.enable_check.blockSignals(False)

    def on_reading(self, reading: VoltageReading) -> None:
        self.voltage_label.setText(f"{reading.cell_v:.2f} V  ·  {reading.pack_v:.1f} V ({reading.cells}S)")
        self.graph.add(reading)

    def on_alert(self, alert: AlertEvent) -> None:
        self.voltage_label.setText(f"⚠ {alert.cell_v:.2f} V / cellule")

    def on_raw_text(self, text: str) -> None:
        self.raw_label.setText(f"Texte OCR : {text or '(rien lu)'}")


class RaceCard(Card):
    enable_requested = pyqtSignal(bool)
    select_mode = pyqtSignal(object)
    reset_requested = pyqtSignal()

    def __init__(self, hub: SettingsHub) -> None:
        enable = QCheckBox("Activer")
        super().__init__("Option B — Mode Race / Lap Timer",
                         "Chronomètre chaque passage de porte détecté par sa couleur.", header_widget=enable)
        self.enable_check = enable
        self._hub = hub
        race = hub.settings.race
        enable.setChecked(False)
        enable.toggled.connect(self.enable_requested)

        pick_row = QHBoxLayout()
        pick = QPushButton("🎯  Couleur cible")
        pick.setToolTip("Cliquez ensuite sur la porte / le cerceau dans la vidéo")
        pick.clicked.connect(lambda: self.select_mode.emit(Mode.PICK_COLOR))
        pick_row.addWidget(pick)
        self.swatch = QLabel()
        self.swatch.setFixedSize(26, 26)
        pick_row.addWidget(self.swatch)
        zone = QPushButton("▭  Zone")
        zone.setToolTip("Optionnel : limite la détection à une zone de l'écran")
        zone.clicked.connect(lambda: self.select_mode.emit(Mode.SELECT_ZONE))
        pick_row.addWidget(zone)
        clear = QPushButton("✕")
        clear.setToolTip("Effacer la zone (détection plein écran)")
        clear.setFixedWidth(32)
        clear.clicked.connect(lambda: hub.patch("race", zone=None))
        pick_row.addWidget(clear)
        self.add(pick_row)
        self.set_swatch(race.target_hsv)

        self.coverage = QProgressBar()
        self.coverage.setRange(0, 100)
        self.coverage.setFormat("Couverture couleur : %p %")
        self.add(self.coverage)

        self.tolerance = LabeledSlider("Tolérance de teinte", 2, 40, race.hue_tolerance, lambda v: f"±{v}")
        self.tolerance.valueChanged.connect(lambda v: hub.patch("race", hue_tolerance=v))
        self.add(self.tolerance)
        self.enter = LabeledSlider("Seuil d'approche (sensibilité)", 2, 80, int(race.enter_threshold * 100),
                                   lambda v: f"{v} %")
        self.enter.valueChanged.connect(lambda v: hub.patch("race", enter_threshold=v / 100))
        self.add(self.enter)
        self.exit = LabeledSlider("Seuil de passage", 0, 50, int(race.exit_threshold * 100), lambda v: f"{v} %")
        self.exit.valueChanged.connect(lambda v: hub.patch("race", exit_threshold=v / 100))
        self.add(self.exit)

        self.min_lap = QDoubleSpinBox()
        self.min_lap.setRange(0.5, 600)
        self.min_lap.setSuffix(" s")
        self.min_lap.setValue(race.min_lap_s)
        self.min_lap.valueChanged.connect(lambda v: hub.patch("race", min_lap_s=v))
        self.add(form_row("Tour minimum", self.min_lap))

        self.announce = QCheckBox("Annoncer les temps à voix haute")
        self.announce.setChecked(race.announce)
        self.announce.toggled.connect(lambda on: hub.patch("race", announce=on))
        self.add(self.announce)

        stats = QHBoxLayout()
        self.current_label = QLabel("0.00")
        self.current_label.setObjectName("Metric")
        self.best_label = QLabel("★ —")
        self.best_label.setObjectName("Metric")
        stats.addWidget(self.current_label)
        stats.addStretch(1)
        stats.addWidget(self.best_label)
        self.add(stats)
        self.laps = QListWidget()
        self.laps.setMaximumHeight(120)
        self.add(self.laps)
        reset = QPushButton("Réinitialiser la session")
        reset.clicked.connect(self._reset)
        self.add(reset)

    def set_swatch(self, hsv: tuple[int, int, int] | None) -> None:
        self.swatch.setStyleSheet(f"background: {_hsv_to_hex(hsv)}; border: 1px solid #E5DFD6; border-radius: 6px;")

    def set_enabled_silently(self, enabled: bool) -> None:
        self.enable_check.blockSignals(True)
        self.enable_check.setChecked(enabled)
        self.enable_check.blockSignals(False)

    def on_coverage(self, value: float) -> None:
        self.coverage.setValue(int(value * 100))

    def on_event(self, event: GateEvent, best_time: float | None) -> None:
        if event.kind == "lap" and event.lap:
            star = "  ★" if event.is_best else ""
            self.laps.insertItem(0, f"Tour {event.lap.number:>2}   {format_lap_time(event.lap.time_s)}{star}")
        if best_time is not None:
            self.best_label.setText(f"★ {format_lap_time(best_time)}")

    def set_current(self, seconds: float) -> None:
        self.current_label.setText(format_lap_time(seconds))

    def _reset(self) -> None:
        self.laps.clear()
        self.best_label.setText("★ —")
        self.current_label.setText("0.00")
        self.reset_requested.emit()

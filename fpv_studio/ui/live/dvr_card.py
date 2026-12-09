"""Module 2 — carte des paramètres DVR et barre d'enregistrement (bouton REC central)."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core.devices import Device
from ...core.ffmpeg_progress import format_duration
from ...paths import default_videos_dir
from ..settings_hub import SettingsHub
from ..theme import compact_combo
from ..widgets.card import Card, LabeledSlider, form_row, hint

ENCODER_LABELS = {
    "libx264": "CPU — x264 (universel)",
    "h264_nvenc": "GPU NVIDIA — NVENC",
    "h264_qsv": "GPU Intel — QuickSync",
    "h264_amf": "GPU AMD — AMF",
}


def _combo(items: list[tuple[str, object]], current: object) -> QComboBox:
    combo = compact_combo(QComboBox())
    for label, value in items:
        combo.addItem(label, value)
    combo.setCurrentIndex(max(0, combo.findData(current)))
    return combo


class DvrSettingsCard(Card):
    def __init__(self, hub: SettingsHub) -> None:
        super().__init__("Enregistreur DVR", "Encodage FFmpeg dans un thread séparé : 0 ms ajoutée à l'affichage.")
        self._hub = hub
        dvr = hub.settings.dvr

        folder_row = QHBoxLayout()
        self.folder_edit = QLineEdit(dvr.output_dir or str(default_videos_dir()))
        self.folder_edit.editingFinished.connect(lambda: hub.patch("dvr", output_dir=self.folder_edit.text().strip()))
        folder_row.addWidget(self.folder_edit, 1)
        browse = QPushButton("…")
        browse.setFixedWidth(36)
        browse.clicked.connect(self._browse)
        folder_row.addWidget(browse)
        holder = QWidget()
        holder.setLayout(folder_row)
        folder_row.setContentsMargins(0, 0, 0, 0)
        self.add(form_row("Dossier", holder))

        self.container = _combo([("MP4 (H.264, fragmenté)", "mp4"), ("MKV (robuste)", "mkv")], dvr.container)
        self.container.currentIndexChanged.connect(lambda _: hub.patch("dvr", container=self.container.currentData()))
        self.add(form_row("Conteneur", self.container))

        self.resolution = _combo([("Natif (720x576 / 720x480)", "native"), ("Upscale 1080p", "1080p")], dvr.resolution)
        self.resolution.currentIndexChanged.connect(
            lambda _: hub.patch("dvr", resolution=self.resolution.currentData()))
        self.add(form_row("Résolution", self.resolution))

        self.fps = _combo([("50 FPS (PAL)", 50), ("60 FPS (NTSC)", 60)], dvr.fps)
        self.fps.currentIndexChanged.connect(lambda _: hub.patch("dvr", fps=self.fps.currentData()))
        self.add(form_row("FPS cible", self.fps))

        self.encoder = compact_combo(QComboBox())
        self.encoder.currentIndexChanged.connect(self._on_encoder)
        self.add(form_row("Encodeur", self.encoder))

        self.bitrate = LabeledSlider("Débit vidéo", 2, 40, dvr.bitrate_kbps // 1000, lambda v: f"{v} Mb/s")
        self.bitrate.valueChanged.connect(lambda v: hub.patch("dvr", bitrate_kbps=v * 1000))
        self.add(self.bitrate)

        self.audio_check = QCheckBox("Enregistrer l'audio (clé USB)")
        self.audio_check.setChecked(dvr.record_audio)
        self.audio_check.toggled.connect(lambda on: hub.patch("dvr", record_audio=on))
        self.add(self.audio_check)
        self.audio_combo = compact_combo(QComboBox())
        self.audio_combo.currentTextChanged.connect(
            lambda text: hub.patch("dvr", audio_device=text) if text else None)
        self.add(form_row("   Entrée audio", self.audio_combo))

        self.dual_check = QCheckBox("Double flux (brut + traité)")
        self.dual_check.setChecked(dvr.dual_stream)
        self.dual_check.toggled.connect(lambda on: hub.patch("dvr", dual_stream=on))
        self.add(self.dual_check)

        self.add(self._separator())
        self.auto_rec = QCheckBox("Auto-REC selon le signal vidéo")
        self.auto_rec.setChecked(dvr.auto_rec)
        self.auto_rec.toggled.connect(lambda on: hub.patch("dvr", auto_rec=on))
        self.add(self.auto_rec)
        self.grace = QDoubleSpinBox()
        self.grace.setRange(0.5, 30.0)
        self.grace.setSingleStep(0.5)
        self.grace.setSuffix(" s")
        self.grace.setValue(dvr.auto_rec_grace_s)
        self.grace.valueChanged.connect(lambda v: hub.patch("dvr", auto_rec_grace_s=v))
        self.add(form_row("   Arrêt après perte de", self.grace))

        self.anti_snow = QCheckBox("Filtre anti-neige intelligent")
        self.anti_snow.setChecked(dvr.anti_snow)
        self.anti_snow.setToolTip("Remplace les images de neige (micro-coupures) par la dernière image valide")
        self.anti_snow.toggled.connect(lambda on: hub.patch("dvr", anti_snow=on))
        self.add(self.anti_snow)
        self.snow_threshold = LabeledSlider("   Seuil de neige", 5, 80, int(dvr.snow_threshold), lambda v: f"{v}")
        self.snow_threshold.valueChanged.connect(lambda v: hub.patch("dvr", snow_threshold=float(v)))
        self.add(self.snow_threshold)
        self.noise_label = hint("Bruit mesuré : —")
        self.add(self.noise_label)

    def _separator(self) -> QFrame:
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background: #E5DFD6;")
        return line

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Dossier des enregistrements", self.folder_edit.text())
        if folder:
            self.folder_edit.setText(folder)
            self._hub.patch("dvr", output_dir=folder)

    def _on_encoder(self, _index: int) -> None:
        value = self.encoder.currentData()
        if value:
            self._hub.patch("dvr", encoder=value)

    def set_encoders(self, encoders: tuple[str, ...]) -> None:
        current = self._hub.settings.dvr.encoder
        self.encoder.blockSignals(True)
        self.encoder.clear()
        for name in encoders or ("libx264",):
            if name in ENCODER_LABELS:
                self.encoder.addItem(ENCODER_LABELS[name], name)
        self.encoder.setCurrentIndex(max(0, self.encoder.findData(current)))
        self.encoder.blockSignals(False)

    def set_audio_devices(self, devices: tuple[Device, ...]) -> None:
        current = self._hub.settings.dvr.audio_device
        self.audio_combo.blockSignals(True)
        self.audio_combo.clear()
        self.audio_combo.addItems([d.name for d in devices])
        if current:
            self.audio_combo.setCurrentText(current)
        self.audio_combo.blockSignals(False)
        if devices and not current:
            self._hub.patch("dvr", audio_device=devices[0].name)

    def set_noise(self, noise: float) -> None:
        threshold = self._hub.settings.dvr.snow_threshold
        verdict = "neige" if noise >= threshold else "image valide"
        self.noise_label.setText(f"Bruit mesuré : {noise:.1f}  (seuil {threshold:.0f} → {verdict})")


class DvrBar(QFrame):
    """Barre sous la vidéo : chronomètre de vol | bouton REC/STOP | FPS réels | taille du fichier."""

    record_clicked = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Card")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 8, 18, 8)
        self.timer_label = self._metric(layout, "Chrono de vol", "00:00")
        layout.addStretch(1)
        self.fps_label = self._metric(layout, "FPS réels", "—")
        layout.addStretch(1)
        self.rec_button = QPushButton("REC")
        self.rec_button.setObjectName("RecButton")
        self.rec_button.setFixedSize(68, 68)
        self.rec_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rec_button.setToolTip("Démarrer / arrêter l'enregistrement (raccourci : R)")
        self.rec_button.clicked.connect(self.record_clicked)
        layout.addWidget(self.rec_button)
        layout.addStretch(1)
        self.size_label = self._metric(layout, "Taille fichier", "—")
        layout.addStretch(1)
        self.frames_label = self._metric(layout, "Images écrites", "—")

    def _metric(self, layout: QHBoxLayout, title: str, value: str) -> QLabel:
        box = QVBoxLayout()
        box.setSpacing(0)
        caption = QLabel(title)
        caption.setObjectName("Hint")
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        metric = QLabel(value)
        metric.setObjectName("Metric")
        metric.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(metric)
        box.addWidget(caption)
        layout.addLayout(box)
        return metric

    def set_recording(self, recording: bool) -> None:
        self.rec_button.setText("STOP" if recording else "REC")
        self.rec_button.setProperty("recording", "true" if recording else "false")
        self.rec_button.style().unpolish(self.rec_button)
        self.rec_button.style().polish(self.rec_button)

    def update_stats(self, elapsed_s: float, size_bytes: int, frames: int) -> None:
        self.timer_label.setText(format_duration(elapsed_s))
        self.size_label.setText(f"{size_bytes / 1_048_576:.1f} Mo" if size_bytes else "—")
        self.frames_label.setText(str(frames) if frames else "—")

    def set_fps(self, fps: float) -> None:
        self.fps_label.setText(f"{fps:.1f}")

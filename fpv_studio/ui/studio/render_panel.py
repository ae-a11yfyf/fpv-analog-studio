"""Options du pipeline d'amélioration (génération de frames, restauration, export) + progression."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core.ffmpeg_locator import FfmpegInfo
from ...core.ffmpeg_pipeline import RenderOptions
from ...core.ffmpeg_progress import format_duration
from ...studio.rife import RifeInstall
from ..theme import compact_combo
from ..widgets.card import Card, LabeledSlider, form_row, hint

STUDIO_ENCODERS = {
    "libx264": "x264 (CPU, meilleure qualité)",
    "h264_nvenc": "NVENC H.264 (GPU NVIDIA)",
    "hevc_nvenc": "NVENC HEVC (GPU NVIDIA)",
    "h264_qsv": "QuickSync (GPU Intel)",
    "h264_amf": "AMF (GPU AMD)",
}


def _combo(items: list[tuple[str, object]], current: object = None) -> QComboBox:
    combo = compact_combo(QComboBox())
    for label, value in items:
        combo.addItem(label, value)
    if current is not None:
        combo.setCurrentIndex(max(0, combo.findData(current)))
    return combo


class RenderPanel(QWidget):
    render_requested = pyqtSignal()
    cancel_requested = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)
        layout.addWidget(self._frames_card())
        layout.addWidget(self._restore_card())
        layout.addWidget(self._export_card())
        layout.addStretch(1)

    # ------------------------------------------------------------------ cartes
    def _frames_card(self) -> Card:
        card = Card("Génération de frames", "Interpolation optique par compensation de mouvement.")
        self.interpolate = QCheckBox("Créer des images intermédiaires")
        self.interpolate.setChecked(True)
        card.add(self.interpolate)
        self.backend = _combo([("FFmpeg minterpolate (MCI)", "minterpolate")])
        card.add(form_row("Moteur", self.backend))
        self.target_fps = _combo([("60 FPS", 60), ("120 FPS", 120)], 60)
        card.add(form_row("Cadence cible", self.target_fps))
        self.quality = _combo([("Rapide (fondu)", "fast"), ("Équilibré (MCI + OBMC)", "balanced"),
                               ("Qualité max (AOBMC + VSBMC)", "quality")], "balanced")
        card.add(form_row("Qualité", self.quality))
        self.scene = LabeledSlider("Seuil de coupure (anti-artefacts)", 2, 20, 8, lambda v: f"{v}")
        self.scene.setToolTip("Plus bas = l'interpolation s'arrête plus vite sur les mouvements violents / glitchs")
        card.add(self.scene)
        self.dedup = QCheckBox("Ignorer les doublons (mpdecimate)")
        self.dedup.setChecked(True)
        card.add(self.dedup)
        self.slowmo = QCheckBox("Ralenti fluide 0.5x")
        card.add(self.slowmo)
        return card

    def _restore_card(self) -> Card:
        card = Card("Restauration analogique & HD")
        self.deinterlace = QCheckBox("Désentrelacement (bwdif)")
        self.deinterlace.setChecked(True)
        card.add(self.deinterlace)
        self.denoise = _combo([("Aucun", "none"), ("hqdn3d (rapide)", "hqdn3d"), ("nlmeans (lent, superbe)", "nlmeans")],
                              "hqdn3d")
        card.add(form_row("Anti-grain", self.denoise))
        self.denoise_strength = _combo([("Léger", "light"), ("Moyen", "medium"), ("Fort", "strong")], "medium")
        card.add(form_row("Intensité", self.denoise_strength))
        self.sharpen = QCheckBox("Netteté (unsharp)")
        self.sharpen.setChecked(True)
        card.add(self.sharpen)
        self.stabilize = QCheckBox("Stabilisation (vidstab, 2 passes)")
        card.add(self.stabilize)
        self.upscale = QCheckBox("Upscale HD 1080p (Lanczos)")
        self.upscale.setChecked(True)
        card.add(self.upscale)
        self.aspect = _combo([("4:3 → 1440x1080", "4:3"), ("16:9 → 1920x1080", "16:9"), ("Ratio source", "source")], "4:3")
        card.add(form_row("Format", self.aspect))
        return card

    def _export_card(self) -> Card:
        card = Card("Export")
        self.encoder = _combo([(STUDIO_ENCODERS["libx264"], "libx264")])
        card.add(form_row("Encodeur", self.encoder))
        self.crf = LabeledSlider("Qualité (CRF, bas = meilleur)", 12, 30, 18, str)
        card.add(self.crf)
        self.preset = _combo([("Rapide", "fast"), ("Moyen", "medium"), ("Lent (plus compact)", "slow")], "medium")
        card.add(form_row("Préréglage x264", self.preset))
        self.keep_audio = QCheckBox("Conserver l'audio")
        self.keep_audio.setChecked(True)
        card.add(self.keep_audio)
        self.output_label = hint("Sortie : —")
        card.add(self.output_label)

        buttons = QHBoxLayout()
        self.render_button = QPushButton("✨  Lancer le rendu")
        self.render_button.setObjectName("Primary")
        self.render_button.clicked.connect(self.render_requested)
        self.cancel_button = QPushButton("Annuler")
        self.cancel_button.setObjectName("Danger")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_requested)
        buttons.addWidget(self.render_button, 1)
        buttons.addWidget(self.cancel_button)
        card.add(buttons)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setFormat("%p %")
        card.add(self.progress)
        self.eta_label = QLabel("Prêt")
        self.eta_label.setObjectName("Mono")
        self.eta_label.setWordWrap(True)
        card.add(self.eta_label)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(300)
        self.log.setFixedHeight(90)
        card.add(self.log)
        return card

    # ------------------------------------------------------------------ API
    def set_capabilities(self, ffmpeg: FfmpegInfo | None, rife: RifeInstall | None) -> None:
        has = ffmpeg.has_filter if ffmpeg else (lambda _name: False)
        self.stabilize.setEnabled(has("vidstabdetect"))
        if not has("vidstabdetect"):
            self.stabilize.setChecked(False)
            self.stabilize.setToolTip("Votre FFmpeg n'inclut pas libvidstab (utilisez scripts/get_ffmpeg.ps1)")
        if not has("nlmeans"):
            self.denoise.model().item(2).setEnabled(False)
        if rife and self.backend.findData("rife") < 0:
            self.backend.addItem("RIFE IA (GPU Vulkan)", "rife")
        self.encoder.clear()
        for name in ("libx264", "h264_nvenc", "hevc_nvenc", "h264_qsv", "h264_amf"):
            if ffmpeg and ffmpeg.has_encoder(name):
                self.encoder.addItem(STUDIO_ENCODERS[name], name)
        if self.encoder.count() == 0:
            self.encoder.addItem(STUDIO_ENCODERS["libx264"], "libx264")
        self._has_ffmpeg = ffmpeg is not None
        self.render_button.setEnabled(self._has_ffmpeg and not self.cancel_button.isEnabled())

    def options(self, trim_start: float, trim_end: float | None) -> RenderOptions:
        return RenderOptions(
            trim_start=trim_start,
            trim_end=trim_end,
            deinterlace=self.deinterlace.isChecked(),
            denoise=self.denoise.currentData(),
            denoise_strength=self.denoise_strength.currentData(),
            sharpen=self.sharpen.isChecked(),
            stabilize=self.stabilize.isChecked() and self.stabilize.isEnabled(),
            upscale_1080p=self.upscale.isChecked(),
            aspect=self.aspect.currentData(),
            interpolate=self.interpolate.isChecked(),
            interp_backend=self.backend.currentData(),
            interp_quality=self.quality.currentData(),
            target_fps=self.target_fps.currentData(),
            scene_threshold=float(self.scene.value()),
            dedup=self.dedup.isChecked(),
            slowmo=self.slowmo.isChecked(),
            encoder=self.encoder.currentData() or "libx264",
            crf=self.crf.value(),
            preset=self.preset.currentData(),
            keep_audio=self.keep_audio.isChecked(),
        )

    def set_output(self, path: str) -> None:
        self.output_label.setText(f"Sortie : {Path(path).name}")  # chemin complet en infobulle
        self.output_label.setToolTip(path)

    def set_running(self, running: bool) -> None:
        self.render_button.setEnabled(not running and getattr(self, "_has_ffmpeg", True))
        self.cancel_button.setEnabled(running)
        if running:
            self.progress.setValue(0)
            self.log.clear()

    def set_progress(self, fraction: float, eta: float | None, label: str) -> None:
        self.progress.setValue(int(fraction * 1000))
        self.eta_label.setText(f"{label}\nTemps restant estimé : {format_duration(eta)}")

    def append_log(self, line: str) -> None:
        self.log.appendPlainText(line)

    def set_status(self, text: str) -> None:
        self.eta_label.setText(text)

"""Panneau du rendu Pro : 3 profils, curseur d'intensité, diagnostic auto-adaptatif, export."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ...core.ffmpeg_locator import FfmpegInfo
from ...core.ffmpeg_pipeline import AiTools, RenderOptions
from ...core.ffmpeg_progress import format_duration
from ...core.restoration_plan import ProSettings
from ..theme import compact_combo
from ..widgets.card import Card, LabeledSlider, form_row, hint

PRESET_INFO = (
    ("master", "Master Pro — Netteté & Étalonnage", "0 flou, FPS natif : analyse auto + super-résolution "
                                                    "Lanczos + netteté CAS + étalonnage Pro."),
    ("fluid", "Master Pro + Fluidité IA 60/120 FPS", "Même image Pro + génération de frames RIFE (GPU), "
                                                     "coupures de scène protégées."),
    ("extreme", "Restauration Extrême", "RIFE + super-résolution IA Real-ESRGAN : reconstruction maximale "
                                        "des vidéos très compressées."),
)
ENCODERS = {"libx264": "x264 CRF (qualité maximale)", "h264_nvenc": "NVENC H.264 (GPU NVIDIA, rapide)",
            "hevc_nvenc": "NVENC HEVC (GPU NVIDIA, compact)"}


def intensity_label(value: int) -> str:
    name = "Subtil" if value < 25 else "Naturel" if value < 60 else "Prononcé" if value < 85 else "Cinéma"
    return f"{value} — {name}"


def _combo(items: list[tuple[str, object]], current: object) -> QComboBox:
    combo = compact_combo(QComboBox())
    for label, value in items:
        combo.addItem(label, value)
    combo.setCurrentIndex(max(0, combo.findData(current)))
    return combo


class RenderPanel(QWidget):
    render_requested = pyqtSignal()
    cancel_requested = pyqtSignal()
    analyze_requested = pyqtSignal()
    settings_changed = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self._tools = AiTools()
        self._has_ffmpeg = False
        self._missing_filters: tuple[str, ...] = ()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)
        layout.addWidget(self._profile_card())
        layout.addWidget(self._analysis_card())
        layout.addWidget(self._export_card())
        layout.addStretch(1)
        self._sync_enabled()

    # ------------------------------------------------------------------ cartes
    def _profile_card(self) -> Card:
        card = Card("Profil de rendu Pro", "Chaque filtre est dosé par l'analyse de VOTRE vidéo.")
        self._preset_group = QButtonGroup(self)
        for index, (key, title, description) in enumerate(PRESET_INFO):
            radio = QRadioButton(title.replace("&", "&&"))  # « & » sinon pris pour un raccourci Qt
            radio.setProperty("preset", key)
            radio.setChecked(index == 0)
            self._preset_group.addButton(radio, index)
            card.add(radio)
            card.add(hint("      " + description))
        self._preset_group.idToggled.connect(lambda _id, on: on and self._changed())
        self.intensity = LabeledSlider("Intensité du rendu Pro (Subtil → Cinéma)", 0, 100, 50, intensity_label)
        self.intensity.valueChanged.connect(lambda _v: self._changed())
        card.add(self.intensity)
        self.target_fps = _combo([("60 FPS", 60), ("120 FPS", 120)], 60)
        self.target_fps.currentIndexChanged.connect(lambda _i: self._changed())
        card.add(form_row("Cadence IA", self.target_fps))
        self.slowmo = QCheckBox("Ralenti fluide 0.5x (RIFE)")
        self.slowmo.toggled.connect(lambda _on: self._changed())
        card.add(self.slowmo)
        self.sr_model = _combo([("animevideov3 ×2 (rapide, net)", "realesr-animevideov3"),
                                ("x4plus ×4 (photo-réaliste, lent)", "realesrgan-x4plus")], "realesr-animevideov3")
        self.sr_model.currentIndexChanged.connect(lambda _i: self._changed())
        card.add(form_row("Modèle IA", self.sr_model))
        self.aspect = _combo([("4:3 → 1440x1080", "4:3"), ("16:9 → 1920x1080", "16:9"), ("Ratio source", "source")],
                             "4:3")
        self.aspect.currentIndexChanged.connect(lambda _i: self._changed())
        card.add(form_row("Format 1080p", self.aspect))
        self.tools_label = hint("")
        card.add(self.tools_label)
        return card

    def _analysis_card(self) -> Card:
        analyze = QPushButton("🔍  Analyser")
        analyze.clicked.connect(self.analyze_requested)
        card = Card("Analyse automatique", "Entrelacement (idet), bruit, exposition, couleur, détail, mouvement.",
                    header_widget=analyze)
        self.analyze_button = analyze
        self.diagnosis = QLabel("Sélectionnez une vidéo : l'analyse est lancée automatiquement avant le rendu.")
        self.diagnosis.setWordWrap(True)
        self.diagnosis.setObjectName("Hint")
        card.add(self.diagnosis)
        return card

    def _export_card(self) -> Card:
        card = Card("Export haute qualité")
        self.encoder = _combo([(ENCODERS["libx264"], "libx264")], "libx264")
        card.add(form_row("Encodeur", self.encoder))
        self.crf = LabeledSlider("Qualité (CRF, bas = meilleur)", 12, 28, 16, str)
        card.add(self.crf)
        self.preset = _combo([("Lent (recommandé)", "slow"), ("Moyen", "medium"), ("Très lent", "slower")], "slow")
        card.add(form_row("Préréglage x264", self.preset))
        self.keep_audio = QCheckBox("Conserver l'audio")
        self.keep_audio.setChecked(True)
        card.add(self.keep_audio)
        self.output_label = hint("Sortie : —")
        card.add(self.output_label)
        self.disk_label = hint("")
        card.add(self.disk_label)
        buttons = QHBoxLayout()
        self.render_button = QPushButton("✨  Lancer le rendu Pro")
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

    # ------------------------------------------------------------------ état
    def _changed(self) -> None:
        self._sync_enabled()
        self.settings_changed.emit()

    def _sync_enabled(self) -> None:
        settings = self.pro_settings()
        self.target_fps.setEnabled(settings.wants_rife)
        self.slowmo.setEnabled(settings.wants_rife)
        self.sr_model.setEnabled(settings.wants_sr)
        warnings = []
        if settings.wants_rife and not self._tools.has_rife:
            warnings.append("⚠ RIFE absent : rendu à FPS natif (scripts\\get_ai_tools.ps1)")
        if settings.wants_sr and not self._tools.has_sr:
            warnings.append("⚠ Real-ESRGAN absent : super-résolution Lanczos")
        if self._missing_filters:
            warnings.append("⚠ FFmpeg incomplet (filtres manquants : " + ", ".join(self._missing_filters)
                            + ") : relancez scripts\\get_ffmpeg.ps1")
        status = f"RIFE {'✔' if self._tools.has_rife else '✖'}   ·   Real-ESRGAN {'✔' if self._tools.has_sr else '✖'}"
        self.tools_label.setText("\n".join([status, *warnings]))

    def pro_settings(self) -> ProSettings:
        checked = self._preset_group.checkedButton()
        return ProSettings(
            preset=str(checked.property("preset")) if checked else "master",
            intensity=self.intensity.value(),
            target_fps=int(self.target_fps.currentData()),
            slowmo=self.slowmo.isChecked(),
            sr_model=str(self.sr_model.currentData()),
            aspect=str(self.aspect.currentData()),
        )

    def render_options(self, trim_start: float, trim_end: float | None) -> RenderOptions:
        return RenderOptions(trim_start=trim_start, trim_end=trim_end, encoder=self.encoder.currentData() or "libx264",
                             crf=self.crf.value(), preset=self.preset.currentData(),
                             keep_audio=self.keep_audio.isChecked())

    # ------------------------------------------------------------------ API
    def set_capabilities(self, ffmpeg: FfmpegInfo | None, tools: AiTools) -> None:
        self._tools = tools
        self._missing_filters = ffmpeg.missing_studio_filters if ffmpeg else ()
        self._has_ffmpeg = ffmpeg is not None and not self._missing_filters
        self.encoder.clear()
        for name, label in ENCODERS.items():
            if name == "libx264" or (ffmpeg and ffmpeg.has_encoder(name)):
                self.encoder.addItem(label, name)
        self.render_button.setEnabled(self._has_ffmpeg and not self.cancel_button.isEnabled())
        self._sync_enabled()

    def set_diagnosis(self, lines: tuple[str, ...] | str) -> None:
        text = lines if isinstance(lines, str) else "<br>".join(f"• {line}" for line in lines)
        self.diagnosis.setText(text)

    def set_disk_estimate(self, needed: int, free: int) -> None:
        if not needed:
            self.disk_label.setText("")
            return
        warn = " ⚠ espace insuffisant" if needed > free else ""
        self.disk_label.setText(f"Images temporaires : ~{needed / 1e9:.1f} Go (libre : {free / 1e9:.0f} Go){warn}")

    def set_output(self, path: str) -> None:
        self.output_label.setText(f"Sortie : {Path(path).name}")
        self.output_label.setToolTip(path)

    def set_running(self, running: bool) -> None:
        self.render_button.setEnabled(not running and self._has_ffmpeg)
        self.analyze_button.setEnabled(not running)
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

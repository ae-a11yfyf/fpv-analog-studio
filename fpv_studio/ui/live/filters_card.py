"""Carte « Filtres temps réel » : désentrelacement, netteté adaptative, CLAHE, débruitage."""

from __future__ import annotations

from PyQt6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel

from ..settings_hub import SettingsHub
from ..theme import compact_combo
from ..widgets.card import Card, LabeledSlider


class FiltersCard(Card):
    def __init__(self, hub: SettingsHub) -> None:
        cost_label = QLabel("0.0 ms")
        cost_label.setObjectName("Pill")
        cost_label.setToolTip("Temps de traitement par image dans le thread de capture")
        super().__init__("Filtres temps réel", "Activables à la volée, appliqués dans le thread de capture.",
                         header_widget=cost_label)
        self.cost_label = cost_label
        live = hub.settings.live

        deint_row = QHBoxLayout()
        self.deinterlace = QCheckBox("Désentrelacement")
        self.deinterlace.setChecked(live.deinterlace)
        self.deinterlace.setToolTip("Supprime les stries horizontales du signal PAL/NTSC entrelacé")
        self.deinterlace.toggled.connect(lambda on: hub.patch("live", deinterlace=on))
        deint_row.addWidget(self.deinterlace)
        deint_row.addStretch(1)
        self.deint_mode = compact_combo(QComboBox())
        self.deint_mode.addItem("Fusion (net)", "blend")
        self.deint_mode.addItem("Trame unique (0 peigne)", "bob")
        self.deint_mode.setCurrentIndex(max(0, self.deint_mode.findData(live.deinterlace_mode)))
        self.deint_mode.currentIndexChanged.connect(
            lambda _: hub.patch("live", deinterlace_mode=self.deint_mode.currentData()))
        deint_row.addWidget(self.deint_mode)
        self.add(deint_row)

        self.sharpen = QCheckBox("Netteté adaptative")
        self.sharpen.setChecked(live.sharpen)
        self.sharpen.setToolTip("Renforce les contours sans amplifier le bruit des zones plates")
        self.sharpen.toggled.connect(lambda on: hub.patch("live", sharpen=on))
        self.add(self.sharpen)
        self.sharpen_amount = LabeledSlider("   Intensité", 10, 300, int(live.sharpen_amount * 100),
                                            lambda v: f"{v / 100:.2f}")
        self.sharpen_amount.valueChanged.connect(lambda v: hub.patch("live", sharpen_amount=v / 100))
        self.add(self.sharpen_amount)

        self.clahe = QCheckBox("Contraste local (CLAHE)")
        self.clahe.setChecked(live.clahe)
        self.clahe.setToolTip("Débouche les ombres et récupère le ciel surexposé")
        self.clahe.toggled.connect(lambda on: hub.patch("live", clahe=on))
        self.add(self.clahe)
        self.clahe_clip = LabeledSlider("   Force", 5, 60, int(live.clahe_clip * 10), lambda v: f"{v / 10:.1f}")
        self.clahe_clip.valueChanged.connect(lambda v: hub.patch("live", clahe_clip=v / 10))
        self.add(self.clahe_clip)

        self.denoise = QCheckBox("Débruitage léger (médian 3x3)")
        self.denoise.setChecked(live.denoise)
        self.denoise.toggled.connect(lambda on: hub.patch("live", denoise=on))
        self.add(self.denoise)

    def set_cost(self, milliseconds: float) -> None:
        self.cost_label.setText(f"{milliseconds:.1f} ms")

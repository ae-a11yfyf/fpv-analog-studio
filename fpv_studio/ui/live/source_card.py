"""Carte « Source vidéo » : sélection du périphérique, standard PAL/NTSC, format d'image."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton

from ...core.devices import Device
from ..settings_hub import SettingsHub
from ..theme import compact_combo
from ..widgets.card import Card, form_row, hint


class SourceCard(Card):
    device_selected = pyqtSignal(object)  # Device
    fullscreen_requested = pyqtSignal()

    def __init__(self, hub: SettingsHub) -> None:
        super().__init__("Source vidéo", "Clé d'acquisition USB (UVC) reliée à la sortie AV du masque.")
        self._hub = hub
        self._devices: tuple[Device, ...] = ()
        live = hub.settings.live

        row = QHBoxLayout()
        self.device_combo = compact_combo(QComboBox())
        self.device_combo.setMinimumWidth(180)
        self.device_combo.currentIndexChanged.connect(self._on_device_changed)
        row.addWidget(self.device_combo, 1)
        self.refresh_button = QPushButton("⟳  Rafraîchir")
        self.refresh_button.setToolTip("Relancer la détection des périphériques vidéo et audio")
        row.addWidget(self.refresh_button)
        self.add(row)

        self.standard_combo = compact_combo(QComboBox())
        self.standard_combo.addItems(["PAL", "NTSC"])
        self.standard_combo.setCurrentText(live.standard)
        self.standard_combo.currentTextChanged.connect(self._on_standard_changed)
        self.add(form_row("Standard", self.standard_combo))

        self.aspect_combo = compact_combo(QComboBox())
        for label, value in (("4:3 (caméra 4:3)", "4:3"), ("16:9 (caméra 16:9)", "16:9"), ("Brut (pixels source)", "source")):
            self.aspect_combo.addItem(label, value)
        self.aspect_combo.setCurrentIndex(max(0, self.aspect_combo.findData(live.aspect)))
        self.aspect_combo.currentIndexChanged.connect(
            lambda _: hub.patch("live", aspect=self.aspect_combo.currentData()))
        self.add(form_row("Format", self.aspect_combo))

        self.smooth_check = QCheckBox("Affichage lissé (mise à l'échelle)")
        self.smooth_check.setChecked(live.smooth_scaling)
        self.smooth_check.toggled.connect(lambda on: hub.patch("live", smooth_scaling=on))
        self.add(self.smooth_check)

        status_row = QHBoxLayout()
        self.status_label = QLabel("Détection…")
        self.status_label.setObjectName("Pill")
        status_row.addWidget(self.status_label)
        status_row.addStretch(1)
        fullscreen = QPushButton("⛶  Plein écran (F11)")
        fullscreen.clicked.connect(self.fullscreen_requested)
        status_row.addWidget(fullscreen)
        self.add(status_row)
        self.add(hint("Astuce : double-cliquez sur la vidéo pour passer en plein écran, Échap pour sortir."))

    def set_devices(self, devices: tuple[Device, ...]) -> None:
        self._devices = devices
        wanted = self._hub.settings.live
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        for device in devices:
            self.device_combo.addItem(device.label)
        index = next((i for i, d in enumerate(devices) if d.name == wanted.device_name), None)
        if index is None:
            index = next((i for i, d in enumerate(devices) if d.index == wanted.device_index), 0)
        self.device_combo.setCurrentIndex(index)
        self.device_combo.blockSignals(False)
        self._on_device_changed(index)

    def current_device(self) -> Device | None:
        index = self.device_combo.currentIndex()
        return self._devices[index] if 0 <= index < len(self._devices) else None

    def set_status(self, text: str, ok: bool) -> None:
        self.status_label.setText(text)
        self.status_label.setObjectName("PillOk" if ok else "PillBad")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    def _on_device_changed(self, index: int) -> None:
        device = self.current_device()
        if device is None:
            return
        self._hub.patch("live", device_index=device.index, device_name=device.name)
        self.device_selected.emit(device)

    def _on_standard_changed(self, standard: str) -> None:
        self._hub.patch("live", standard=standard)
        device = self.current_device()
        if device is not None:
            self.device_selected.emit(device)  # réouverture avec la nouvelle résolution

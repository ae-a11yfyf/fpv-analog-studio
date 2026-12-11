"""Fenêtre principale : en-tête + navigation, pages Live/Studio, guide accordéon en bas."""

from __future__ import annotations

import logging

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core.ffmpeg_locator import FfmpegInfo, find_ffmpeg
from ..core.tts import TtsService
from ..live.controller import LiveController
from ..paths import APP_NAME
from ..qt_threads import wait_all_retired
from .guide_panel import GuidePanel
from .live.live_page import LivePage
from .settings_hub import SettingsHub
from .studio.studio_page import StudioPage
from .widgets.video_view import Mode

log = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    def __init__(self, hub: SettingsHub, ffmpeg: FfmpegInfo | None) -> None:
        super().__init__()
        self._hub = hub
        self._ffmpeg = ffmpeg
        self._tts = TtsService(hub.settings.tts_enabled, hub.settings.tts_rate)
        self._controller = LiveController(hub.settings, ffmpeg, self._tts)
        self._was_maximized = False
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1480, 920)
        self.setMinimumSize(1120, 720)

        root = QWidget()
        root.setObjectName("Root")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.header = self._build_header()
        layout.addWidget(self.header)
        self.pages = QStackedWidget()
        self.live_page = LivePage(hub, self._controller)
        self.studio_page = StudioPage(hub)
        self.pages.addWidget(self.live_page)
        self.pages.addWidget(self.studio_page)
        layout.addWidget(self.pages, 1)
        self.guide = GuidePanel(hub.settings.guide_expanded)
        self.guide.expanded_changed.connect(lambda on: hub.update(guide_expanded=on))
        layout.addWidget(self.guide)
        self.setCentralWidget(root)
        self.statusBar().showMessage("Prêt")

        hub.changed.connect(self._controller.apply_settings)
        self._controller.message.connect(self._on_message)
        self._controller.recording_finalized.connect(self.studio_page.on_recording_finalized)
        self.live_page.source_card.fullscreen_requested.connect(self.toggle_fullscreen)
        self.live_page.video.double_clicked.connect(self.toggle_fullscreen)
        self._install_shortcuts()
        self._apply_ffmpeg(ffmpeg)

    # ------------------------------------------------------------------ construction
    def _build_header(self) -> QWidget:
        header = QWidget()
        header.setObjectName("Panel")
        header.setStyleSheet("QWidget#Panel { border-bottom: 1px solid #E5DFD6; }")
        row = QHBoxLayout(header)
        row.setContentsMargins(18, 10, 18, 10)
        title = QLabel("◉  FPV Analog Studio")
        title.setObjectName("AppTitle")
        row.addWidget(title)
        row.addSpacing(24)
        self._nav = QButtonGroup(self)
        for index, label in enumerate(("🎥  Live & DVR", "🎬  Studio Post-Vol")):
            button = QPushButton(label.replace("&", "&&"))
            button.setObjectName("NavButton")
            button.setMinimumWidth(button.sizeHint().width() + 24)  # place pour le texte en gras
            button.setCheckable(True)
            button.setChecked(index == 0)
            self._nav.addButton(button, index)
            row.addWidget(button)
        self._nav.idClicked.connect(lambda index: self.pages.setCurrentIndex(index))
        row.addStretch(1)
        self.voice_check = QCheckBox("🔊 Annonces vocales")
        self.voice_check.setChecked(self._hub.settings.tts_enabled)
        self.voice_check.toggled.connect(lambda on: self._hub.update(tts_enabled=on))
        row.addWidget(self.voice_check)
        row.addSpacing(12)
        self.ffmpeg_pill = QPushButton()
        self.ffmpeg_pill.setToolTip("Cliquer pour choisir manuellement ffmpeg.exe")
        self.ffmpeg_pill.clicked.connect(self._choose_ffmpeg)
        row.addWidget(self.ffmpeg_pill)
        return header

    def _install_shortcuts(self) -> None:
        bindings = {
            "F11": self.toggle_fullscreen,
            "Escape": self._on_escape,
            "R": self._controller.toggle_recording,
            "F1": self.guide.toggle,
        }
        for key, handler in bindings.items():
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.activated.connect(handler)

    # ------------------------------------------------------------------ FFmpeg
    def _apply_ffmpeg(self, ffmpeg: FfmpegInfo | None) -> None:
        self._ffmpeg = ffmpeg
        if ffmpeg:
            self.ffmpeg_pill.setText(f"✔ FFmpeg ({ffmpeg.source})")
            self.ffmpeg_pill.setToolTip(f"{ffmpeg.version}\n{ffmpeg.ffmpeg}\nCliquer pour changer")
        else:
            self.ffmpeg_pill.setText("⚠ FFmpeg introuvable")
            self.statusBar().showMessage("FFmpeg introuvable : DVR et Studio désactivés (voir le guide, section 1).")
        self._controller.set_ffmpeg(ffmpeg)
        self.live_page.set_ffmpeg(ffmpeg)
        self.studio_page.set_ffmpeg(ffmpeg)
        self._controller.refresh_devices()

    def _choose_ffmpeg(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choisir ffmpeg.exe", "", "ffmpeg (ffmpeg.exe)")
        if not path:
            return
        info = find_ffmpeg(path)
        if info is None or info.ffmpeg != path:
            QMessageBox.warning(self, "FFmpeg", "Ce fichier n'est pas un FFmpeg fonctionnel.")
            return
        self._hub.update(ffmpeg_path=path)
        self._apply_ffmpeg(info)

    # ------------------------------------------------------------------ messages
    def _on_message(self, level: str, text: str) -> None:
        self.statusBar().showMessage(text, 8000)
        if level == "error":
            QMessageBox.critical(self, APP_NAME, text)
        elif level == "warning":
            QMessageBox.warning(self, APP_NAME, text)

    # ------------------------------------------------------------------ plein écran
    def _on_escape(self) -> None:
        self.live_page.video.set_mode(Mode.NONE)  # annule une sélection de zone / couleur en cours
        self.set_fullscreen(False)

    def toggle_fullscreen(self) -> None:
        self.set_fullscreen(not self.isFullScreen())

    def set_fullscreen(self, enabled: bool) -> None:
        if enabled == self.isFullScreen():
            return
        if enabled:
            self._was_maximized = self.isMaximized()
            self.pages.setCurrentIndex(0)
            self._nav.button(0).setChecked(True)
        for widget in (self.header, self.guide, self.statusBar()):
            widget.setVisible(not enabled)
        self.live_page.set_immersive(enabled)
        if enabled:
            self.showFullScreen()
        elif self._was_maximized:
            self.showMaximized()
        else:
            self.showNormal()

    # ------------------------------------------------------------------ fermeture
    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self._controller.recorder.recording:
            answer = QMessageBox.question(self, APP_NAME, "Un enregistrement est en cours. Arrêter et quitter ?")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self._controller.shutdown()
        self.studio_page.shutdown()
        self._tts.stop()
        self._hub.flush()
        wait_all_retired()
        event.accept()

"""Initialisation de l'application Qt."""

from __future__ import annotations

import logging
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication, QIcon
from PyQt6.QtWidgets import QApplication

from .config import SettingsStore
from .core.ffmpeg_locator import find_ffmpeg
from .logging_setup import setup_logging
from .paths import APP_NAME, assets_dir
from .ui.main_window import MainWindow
from .ui.settings_hub import SettingsHub
from .ui.theme import apply_theme

log = logging.getLogger(__name__)


def _set_windows_app_id() -> None:
    """Icône propre dans la barre des tâches (sinon regroupée avec python.exe)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FPVAnalogStudio.App")
    except (AttributeError, OSError):
        pass


def run() -> int:
    setup_logging()
    _set_windows_app_id()
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(str(assets_dir() / "icons" / "app.svg")))
    apply_theme(app)
    store = SettingsStore()
    hub = SettingsHub(store)
    ffmpeg = find_ffmpeg(store.settings.ffmpeg_path)
    window = MainWindow(hub, ffmpeg)
    window.show()
    log.info("Application démarrée")
    return app.exec()

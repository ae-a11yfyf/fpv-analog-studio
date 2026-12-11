"""Initialisation de l'application Qt."""

from __future__ import annotations

import logging
import sys
import threading

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication, QIcon
from PyQt6.QtWidgets import QApplication, QMessageBox

from .config import SettingsStore
from .core.ffmpeg_locator import find_ffmpeg
from .logging_setup import setup_logging
from .paths import APP_NAME, assets_dir, purge_render_temp, user_data_dir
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


def _install_exception_hook() -> None:
    """Sans hook, PyQt6 appelle qFatal() sur toute exception non gérée dans un slot : l'application
    se fermerait brutalement (enregistrement DVR compris). On journalise et on informe à la place."""

    def hook(exc_type, exc, tb) -> None:  # type: ignore[no-untyped-def]
        log.critical("Exception non gérée", exc_info=(exc_type, exc, tb))
        app = QApplication.instance()
        if app is not None and threading.current_thread() is threading.main_thread():
            journal = user_data_dir() / "app.log"
            QMessageBox.critical(None, APP_NAME, f"Erreur inattendue : {exc}\n\nDétails dans le journal :\n{journal}")

    sys.excepthook = hook
    threading.excepthook = lambda args: hook(args.exc_type, args.exc_value, args.exc_traceback)


def run() -> int:
    setup_logging()
    _install_exception_hook()
    _set_windows_app_id()
    if purge_render_temp():
        log.info("Images temporaires d'un rendu interrompu supprimées")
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

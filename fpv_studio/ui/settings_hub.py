"""Point central des paramètres côté UI : notifie les changements et sauvegarde en différé."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from ..config import AppSettings, SettingsStore

SAVE_DELAY_MS = 700


class SettingsHub(QObject):
    changed = pyqtSignal(object)  # AppSettings

    def __init__(self, store: SettingsStore) -> None:
        super().__init__()
        self._store = store
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self._store.save)

    @property
    def settings(self) -> AppSettings:
        return self._store.settings

    def update(self, **sections: Any) -> AppSettings:
        settings = self._store.update(**sections)
        self._save_timer.start()
        self.changed.emit(settings)
        return settings

    def patch(self, section: str, **changes: Any) -> AppSettings:
        """Remplace quelques champs d'une section (ex. patch('live', sharpen=True))."""
        return self.update(**{section: replace(getattr(self.settings, section), **changes)})

    def flush(self) -> None:
        self._save_timer.stop()
        self._store.save()

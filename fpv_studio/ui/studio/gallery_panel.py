"""Galerie des vols enregistrés + import de vidéos externes."""

from __future__ import annotations

import os
from pathlib import Path

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QImage, QPixmap
from PyQt6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QListView,
    QListWidget,
    QListWidgetItem,
    QPushButton,
)

from ...core.ffmpeg_progress import format_duration
from ...paths import VIDEO_EXTENSIONS, default_videos_dir
from ...qt_threads import stop_or_retire
from ...studio.thumbnails import ThumbnailLoader
from ..settings_hub import SettingsHub
from ..widgets.card import Card

PATH_ROLE = Qt.ItemDataRole.UserRole


class GalleryPanel(Card):
    video_selected = pyqtSignal(str)

    def __init__(self, hub: SettingsHub) -> None:
        super().__init__("Galerie des vols", "Enregistrements DVR et vidéos importées.")
        self._hub = hub
        self._loader: ThumbnailLoader | None = None
        buttons = QHBoxLayout()
        import_button = QPushButton("＋ Importer…")
        import_button.clicked.connect(self._import)
        refresh = QPushButton("⟳")
        refresh.setFixedWidth(36)
        refresh.setToolTip("Rafraîchir la galerie")
        refresh.clicked.connect(self.refresh)
        folder = QPushButton("📂")
        folder.setFixedWidth(36)
        folder.setToolTip("Ouvrir le dossier des enregistrements")
        folder.clicked.connect(self._open_folder)
        buttons.addWidget(import_button, 1)
        buttons.addWidget(refresh)
        buttons.addWidget(folder)
        self.add(buttons)
        self.list = QListWidget()
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setFlow(QListView.Flow.TopToBottom)
        self.list.setWrapping(False)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setIconSize(QSize(216, 162))
        self.list.setWordWrap(True)
        self.list.setSpacing(4)
        self.list.currentItemChanged.connect(self._on_current)
        self.add(self.list)

    def _record_dir(self) -> Path:
        return Path(self._hub.settings.dvr.output_dir or default_videos_dir())

    def refresh(self, select: str | None = None) -> None:
        folder = self._record_dir()
        found = sorted((p for p in folder.glob("*") if p.suffix.lower() in VIDEO_EXTENSIONS
                        and not p.stem.endswith(".partiel")),  # rendu en cours d'écriture
                       key=lambda p: p.stat().st_mtime, reverse=True) if folder.exists() else []
        imported = [Path(p) for p in self._hub.settings.studio.imported_files if Path(p).exists()]
        paths = list(dict.fromkeys(str(p) for p in (*found, *imported)))
        self.list.blockSignals(True)
        self.list.clear()
        for path in paths:
            item = QListWidgetItem(Path(path).name)
            item.setData(PATH_ROLE, path)
            item.setToolTip(path)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._load_thumbnails(tuple(paths))
        if select:
            self.select(select)

    def select(self, path: str, notify: bool = True) -> None:
        """notify=False : surligne la vidéo sans la recharger (conserve analyse et découpe)."""
        for row in range(self.list.count()):
            if self.list.item(row).data(PATH_ROLE) == path:
                self.list.blockSignals(not notify)
                self.list.setCurrentRow(row)
                self.list.blockSignals(False)
                return

    def _load_thumbnails(self, paths: tuple[str, ...]) -> None:
        if self._loader:
            self._loader.cancel()
            stop_or_retire(self._loader, 2000)
        self._loader = ThumbnailLoader(paths)
        self._loader.thumbnail_ready.connect(self._on_thumbnail)
        self._loader.start()

    def _on_thumbnail(self, path: str, image: QImage, duration: float) -> None:
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item.data(PATH_ROLE) == path:
                item.setIcon(QIcon(QPixmap.fromImage(image)))
                item.setText(f"{Path(path).stem}  ·  {format_duration(duration)}")
                return

    def _on_current(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        if current is not None:
            self.video_selected.emit(current.data(PATH_ROLE))

    def _import(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in VIDEO_EXTENSIONS)
        files, _ = QFileDialog.getOpenFileNames(self, "Importer des vidéos", str(Path.home()), f"Vidéos ({patterns})")
        if not files:
            return
        studio = self._hub.settings.studio
        merged = tuple(dict.fromkeys((*studio.imported_files, *files)))
        self._hub.patch("studio", imported_files=merged)
        self.refresh(select=files[0])

    def _open_folder(self) -> None:
        folder = self._record_dir()
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(str(folder))  # noqa: S606 - ouverture volontaire de l'explorateur Windows

    def shutdown(self) -> None:
        if self._loader:
            self._loader.cancel()
            stop_or_retire(self._loader, 2000)

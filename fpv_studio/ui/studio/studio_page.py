"""Module 3 — Studio Post-Vol : galerie, lecteur + découpe, comparateur, rendu FFmpeg."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from pathlib import Path

import cv2
from PyQt6.QtCore import QThread, Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...core.aspect import hd_size
from ...core.ffmpeg_locator import FfmpegInfo
from ...core.ffmpeg_pipeline import RenderOptions, build_render_plan, default_output_name
from ...core.media_probe import MediaInfo, probe_media
from ...paths import default_videos_dir, user_data_dir
from ...studio.player_worker import OpenRequest, PlayerWorker, TimeMapping
from ...studio.render_job import RenderJob
from ...studio.rife import RifeInstall, find_rife
from ...qt_threads import stop_or_retire
from ..settings_hub import SettingsHub
from ..widgets.compare_view import CompareView
from ..widgets.timeline import Timeline
from .gallery_panel import GalleryPanel
from .render_panel import RenderPanel

log = logging.getLogger(__name__)


class StudioPage(QWidget):
    def __init__(self, hub: SettingsHub) -> None:
        super().__init__()
        self._hub = hub
        self._ffmpeg: FfmpegInfo | None = None
        self._rife: RifeInstall | None = find_rife()
        self._media: MediaInfo | None = None
        self._rendered: str | None = None
        self._mapping = TimeMapping()
        self._job: RenderJob | None = None
        self._player = PlayerWorker()
        self._player.frame_ready.connect(self._on_frame_ready)
        self._player.opened.connect(self._on_opened)
        self._player.playing_changed.connect(lambda p: self.play_button.setText("⏸" if p else "▶"))
        self._player.error.connect(lambda text: QMessageBox.warning(self, "Lecture", text))
        self._player.start()

        root = QHBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(14)
        self.gallery = GalleryPanel(hub)
        self.gallery.setFixedWidth(270)
        self.gallery.video_selected.connect(self._open_source)
        root.addWidget(self.gallery)
        root.addLayout(self._center(), 1)

        scroll = QScrollArea()
        scroll.setObjectName("Panel")
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(405)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.render_panel = RenderPanel()
        self.render_panel.render_requested.connect(self._start_render)
        self.render_panel.cancel_requested.connect(self._cancel_render)
        scroll.setWidget(self.render_panel)
        root.addWidget(scroll)
        self.gallery.refresh()

    def _center(self) -> QVBoxLayout:
        center = QVBoxLayout()
        center.setSpacing(8)
        self.view = CompareView()
        center.addWidget(self.view, 1)
        self.timeline = Timeline()
        self.timeline.seek_requested.connect(self._player.seek)
        self.timeline.range_changed.connect(lambda *_: self._update_output_label())
        center.addWidget(self.timeline)
        controls = QHBoxLayout()
        self.play_button = QPushButton("▶")
        self.play_button.setFixedWidth(44)
        self.play_button.clicked.connect(self._player.toggle)
        controls.addWidget(self.play_button)
        mark_in = QPushButton("[ Début ici")
        mark_in.clicked.connect(lambda: self.timeline.set_in(self._position))
        mark_out = QPushButton("Fin ici ]")
        mark_out.clicked.connect(lambda: self.timeline.set_out(self._position))
        controls.addWidget(mark_in)
        controls.addWidget(mark_out)
        controls.addStretch(1)
        self.compare_button = QPushButton("⇔  Avant / Après")
        self.compare_button.setCheckable(True)
        self.compare_button.setEnabled(False)
        self.compare_button.toggled.connect(self._toggle_compare)
        controls.addWidget(self.compare_button)
        self.hd_capture = QCheckBox("HD")
        self.hd_capture.setChecked(True)
        self.hd_capture.setToolTip("Upscale Lanczos 1080p de la capture si l'image est plus petite")
        controls.addWidget(self.hd_capture)
        snapshot = QPushButton("📸  Capture PNG")
        snapshot.clicked.connect(self._export_png)
        controls.addWidget(snapshot)
        center.addLayout(controls)
        self._position = 0.0
        return center

    # ------------------------------------------------------------------ dépendances
    def set_ffmpeg(self, ffmpeg: FfmpegInfo | None) -> None:
        self._ffmpeg = ffmpeg
        self.render_panel.set_capabilities(ffmpeg, self._rife)

    def on_recording_finalized(self, path: str) -> None:
        self.gallery.refresh()

    # ------------------------------------------------------------------ lecture
    def _open_source(self, path: str) -> None:
        self._media = probe_media(path, self._ffmpeg.ffprobe if self._ffmpeg else None)
        self._rendered = None
        self.compare_button.setChecked(False)
        self.compare_button.setEnabled(False)
        self._player.open(OpenRequest(path))
        self._update_output_label()

    def _on_opened(self, duration: float, _fps: float) -> None:
        if self._media and self._media.duration_s > 0:
            duration = self._media.duration_s
        if not self._rendered:
            self.timeline.set_duration(duration)

    def _on_frame_ready(self) -> None:
        latest = self._player.take_latest()
        if latest is not None:
            self._on_frame(*latest)

    def _on_frame(self, frame_a, frame_b, t: float) -> None:
        self._position = t
        self.timeline.set_position(t)
        self.view.set_frames(frame_a, frame_b)

    def _toggle_compare(self, enabled: bool) -> None:
        self.view.set_compare(enabled)
        if self._media is None:
            return
        rendered = self._rendered if enabled else None
        self._player.open(OpenRequest(self._media.path, rendered, self._mapping if rendered else TimeMapping()))

    # ------------------------------------------------------------------ rendu
    def _current_options(self) -> RenderOptions:
        trim_in, trim_out = self.timeline.trim
        end = trim_out if self._media and trim_out < self._media.duration_s - 0.05 else None
        return self.render_panel.options(trim_in, end)

    def _update_output_label(self) -> None:
        if self._media:
            self.render_panel.set_output(default_output_name(self._media.path, self._current_options()))

    def _start_render(self) -> None:
        if self._job is not None and self._job.isRunning():
            return  # un seul rendu à la fois (le précédent nettoie peut-être encore ses fichiers)
        if not (self._ffmpeg and self._media):
            QMessageBox.information(self, "Studio", "Sélectionnez d'abord une vidéo (et vérifiez FFmpeg).")
            return
        opts = self._current_options()
        suggested = default_output_name(self._media.path, opts)
        output, _ = QFileDialog.getSaveFileName(self, "Enregistrer le rendu", suggested, "Vidéo MP4 (*.mp4)")
        if not output:
            return
        work_dir = str(user_data_dir() / "render_tmp" / uuid.uuid4().hex[:10])
        try:
            plan = build_render_plan(self._ffmpeg.ffmpeg, self._media, output, opts, work_dir,
                                     self._rife.exe if self._rife else None, self._rife.model_dir if self._rife else None)
        except ValueError as exc:
            QMessageBox.warning(self, "Studio", str(exc))
            return
        self._mapping = TimeMapping(opts.trim_start, 2.0 if opts.slowmo else 1.0)
        self._job = RenderJob(plan)
        self._job.progress.connect(self.render_panel.set_progress)
        self._job.log_line.connect(self.render_panel.append_log)
        self._job.succeeded.connect(self._on_render_done)
        self._job.failed.connect(self._on_render_failed)
        self._job.finished.connect(lambda: self.render_panel.set_running(False))
        self.render_panel.set_running(True)
        self._job.start(QThread.Priority.LowPriority)

    def _cancel_render(self) -> None:
        if self._job:
            self._job.cancel()

    def _on_render_done(self, output: str) -> None:
        self.render_panel.set_status(f"✔ Rendu terminé : {Path(output).name}")
        self._rendered = output
        self.compare_button.setEnabled(True)
        self.compare_button.setChecked(True)

    def _on_render_failed(self, message: str) -> None:
        self.render_panel.set_status("✖ Rendu interrompu")
        if message != "Rendu annulé.":
            QMessageBox.warning(self, "Rendu FFmpeg", message)

    # ------------------------------------------------------------------ capture PNG
    def _export_png(self) -> None:
        frame_a, frame_b = self.view.current_frames()
        frame = frame_b if self.compare_button.isChecked() and frame_b is not None else frame_a
        if frame is None:
            return
        if self.hd_capture.isChecked() and frame.shape[0] < 1080:
            aspect = self.render_panel.aspect.currentData()
            frame = cv2.resize(frame, hd_size(aspect, frame.shape[1], frame.shape[0]), interpolation=cv2.INTER_LANCZOS4)
        folder = Path(self._hub.settings.studio.export_dir or default_videos_dir() / "Captures")
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / datetime.now().strftime("capture_%Y-%m-%d_%H-%M-%S.png")
        ok, encoded = cv2.imencode(".png", frame)
        if ok:
            target.write_bytes(encoded.tobytes())  # write_bytes : compatible chemins accentués
            self.render_panel.set_status(f"📸 Capture enregistrée : {target.name}")
            self.render_panel.eta_label.setToolTip(str(target))

    # ------------------------------------------------------------------ arrêt
    def shutdown(self) -> None:
        if self._job:
            self._job.cancel()
            stop_or_retire(self._job, 10000)
        self._player.shutdown()
        self.gallery.shutdown()

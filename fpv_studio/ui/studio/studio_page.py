"""Module 3 — Studio Post-Vol : galerie, lecteur + découpe, comparateur, analyse auto + rendu Pro."""

from __future__ import annotations

import logging
import shutil
import uuid
from datetime import datetime
from pathlib import Path

import cv2
from PyQt6.QtCore import Qt, QThread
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
from ...core.ffmpeg_pipeline import (
    build_render_plan,
    default_output_name,
    estimate_temp_bytes,
)
from ...core.media_probe import MediaInfo, probe_media
from ...core.restoration_plan import plan_restoration
from ...core.video_analysis import VideoAnalysis
from ...paths import default_videos_dir, render_temp_dir
from ...qt_threads import stop_or_retire
from ...studio.ai_tools import detect_ai_tools
from ...studio.analysis_job import AnalysisJob
from ...studio.player_worker import OpenRequest, PlayerWorker, TimeMapping
from ...studio.render_job import RenderJob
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
        self._tools = detect_ai_tools()
        self._media: MediaInfo | None = None
        self._analysis: VideoAnalysis | None = None
        self._analysis_key: tuple | None = None
        self._analysis_job: AnalysisJob | None = None
        self._pending_output: str | None = None
        self._render_source: str | None = None
        self._reset_timeline = False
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
        self.render_panel.analyze_requested.connect(lambda: self._start_analysis(None))
        self.render_panel.settings_changed.connect(self._refresh_plan_view)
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
        self.timeline.range_changed.connect(lambda *_: self._refresh_plan_view())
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
        self.render_panel.set_capabilities(ffmpeg, self._tools)

    def on_recording_finalized(self, path: str) -> None:
        self.gallery.refresh()

    # ------------------------------------------------------------------ lecture
    def _open_source(self, path: str) -> None:
        self._media = probe_media(path, self._ffmpeg.ffprobe if self._ffmpeg else None)
        self._rendered = None
        self.compare_button.setChecked(False)
        self.compare_button.setEnabled(False)
        self._analysis = self._analysis_key = None
        self._pending_output = None  # un rendu en attente portait sur la vidéo précédente
        self._reset_timeline = True  # seule l'ouverture d'une NOUVELLE vidéo réinitialise la découpe
        self._player.open(OpenRequest(path))
        self._refresh_plan_view()

    def _on_opened(self, duration: float, _fps: float) -> None:
        if not self._reset_timeline:
            return  # simple réouverture (comparateur activé / désactivé) : la découpe est conservée
        self._reset_timeline = False
        if self._media and self._media.duration_s > 0:
            duration = self._media.duration_s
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

    # ------------------------------------------------------------------ analyse auto-adaptative
    def _trim_range(self) -> tuple[float, float | None]:
        trim_in, trim_out = self.timeline.trim
        end = trim_out if self._media and trim_out < self._media.duration_s - 0.05 else None
        return trim_in, end

    def _current_key(self) -> tuple | None:
        return (self._media.path, *self._trim_range()) if self._media else None

    def _start_analysis(self, then_render_to: str | None) -> None:
        if self._media is None or (self._analysis_job and self._analysis_job.isRunning()):
            return
        start, end = self._trim_range()
        self._pending_output = then_render_to
        self.render_panel.set_diagnosis("🔍 Analyse en cours (entrelacement, bruit, exposition, couleur, mouvement)…")
        self.render_panel.set_running(True)
        self._analysis_job = AnalysisJob(self._ffmpeg.ffmpeg if self._ffmpeg else None, self._media.path, start,
                                         end if end is not None else self._media.duration_s)
        key = self._current_key()
        self._analysis_job.succeeded.connect(lambda analysis: self._on_analysis_done(analysis, key))
        self._analysis_job.failed.connect(self._on_analysis_failed)
        self._analysis_job.start(QThread.Priority.LowPriority)

    def _on_analysis_done(self, analysis: VideoAnalysis, key: tuple | None) -> None:
        self._analysis, self._analysis_key = analysis, key
        self.render_panel.set_running(False)
        self._refresh_plan_view()
        output, self._pending_output = self._pending_output, None
        if output and key == self._current_key():
            self._launch_render(output)
        elif output:  # vidéo ou découpe changée pendant l'analyse : on ne rend pas avec un mauvais diagnostic
            self.render_panel.set_status("Rendu non lancé : la vidéo ou la découpe a changé pendant l'analyse.")

    def _on_analysis_failed(self, message: str) -> None:
        self._pending_output = None
        self.render_panel.set_running(False)
        self.render_panel.set_diagnosis(f"✖ {message}")

    def _analysis_is_current(self) -> bool:
        return self._analysis is not None and self._analysis_key == self._current_key()

    def _refresh_plan_view(self) -> None:
        if self._media is None:
            return
        settings = self.render_panel.pro_settings()
        self.render_panel.set_output(default_output_name(self._media.path, settings))
        opts = self.render_panel.render_options(*self._trim_range())
        free = shutil.disk_usage(render_temp_dir()).free
        self.render_panel.set_disk_estimate(estimate_temp_bytes(self._media, opts, settings, self._tools), free)
        if self._analysis_is_current():
            plan = plan_restoration(self._analysis, settings, self._tools.has_sr, self._tools.has_rife)
            self.render_panel.set_diagnosis(plan.notes)
        elif self._analysis is not None:
            self.render_panel.set_diagnosis("Découpe modifiée : l'analyse sera relancée au rendu (ou cliquez Analyser).")

    # ------------------------------------------------------------------ rendu
    def _start_render(self) -> None:
        if (self._job is not None and self._job.isRunning()) or (self._analysis_job and self._analysis_job.isRunning()):
            return  # un seul traitement à la fois
        if not (self._ffmpeg and self._media):
            QMessageBox.information(self, "Studio", "Sélectionnez d'abord une vidéo (et vérifiez FFmpeg).")
            return
        settings = self.render_panel.pro_settings()
        suggested = default_output_name(self._media.path, settings)
        output, _ = QFileDialog.getSaveFileName(self, "Enregistrer le rendu", suggested, "Vidéo MP4 (*.mp4)")
        if not output:
            return
        if self._analysis_is_current():
            self._launch_render(output)
        else:
            self._start_analysis(then_render_to=output)

    def _launch_render(self, output: str) -> None:
        if not (self._ffmpeg and self._media and self._analysis_is_current()):
            return
        settings = self.render_panel.pro_settings()
        opts = self.render_panel.render_options(*self._trim_range())
        needed = estimate_temp_bytes(self._media, opts, settings, self._tools)
        if needed > shutil.disk_usage(render_temp_dir()).free:
            QMessageBox.warning(self, "Studio", f"Espace disque insuffisant pour les images temporaires "
                                                f"(~{needed / 1e9:.1f} Go). Réduisez la découpe ou la cadence.")
            return
        plan = plan_restoration(self._analysis, settings, self._tools.has_sr, self._tools.has_rife)
        work_dir = str(render_temp_dir() / uuid.uuid4().hex[:10])
        partial = str(Path(output).with_name(f"{Path(output).stem}.partiel{Path(output).suffix}"))
        try:
            render = build_render_plan(self._ffmpeg.ffmpeg, self._media, partial, opts, plan, settings, work_dir,
                                       self._tools)
        except ValueError as exc:
            QMessageBox.warning(self, "Studio", str(exc))
            return
        self._mapping = TimeMapping(opts.trim_start, 2.0 if settings.slowmo and render.uses_rife else 1.0)
        self.compare_button.setChecked(False)  # libère un éventuel ancien rendu ouvert (même nom de fichier)
        self.compare_button.setEnabled(False)
        self._rendered = None
        self._render_source = self._media.path
        self._job = RenderJob(render, final_output=output)
        self._job.progress.connect(self.render_panel.set_progress)
        self._job.log_line.connect(self.render_panel.append_log)
        self._job.succeeded.connect(self._on_render_done)
        self._job.failed.connect(self._on_render_failed)
        self._job.finished.connect(lambda: self.render_panel.set_running(False))
        self.render_panel.set_running(True)
        for note in plan.notes:
            self.render_panel.append_log(f"• {note}")
        self._job.start(QThread.Priority.LowPriority)

    def _cancel_render(self) -> None:
        if self._analysis_job and self._analysis_job.isRunning():
            self._pending_output = None  # l'analyse se termine, mais le rendu ne sera pas lancé
            self.render_panel.set_status("Rendu annulé (l'analyse en cours sera conservée).")
        if self._job:
            self._job.cancel()

    def _on_render_done(self, output: str) -> None:
        self.render_panel.set_status(f"✔ Rendu terminé : {Path(output).name}")
        self.gallery.refresh()
        if self._media is None or self._media.path != self._render_source:
            return  # une autre vidéo est ouverte : pas de comparaison avec la mauvaise source
        self.gallery.select(self._media.path, notify=False)
        self._rendered = output
        self.compare_button.setEnabled(True)
        self.compare_button.setChecked(True)

    def _on_render_failed(self, message: str) -> None:
        self.render_panel.set_status("✖ Rendu interrompu")
        if message != "Rendu annulé.":
            QMessageBox.warning(self, "Rendu", message)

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
        if self._analysis_job:
            stop_or_retire(self._analysis_job, 10000)
        self._player.shutdown()
        self.gallery.shutdown()

"""Audit de bout en bout de l'interface : chaque bouton, case, curseur et raccourci est actionné
sur la vraie fenêtre (Qt hors écran) et son effet réel est vérifié.

- Live : mire de test, filtres à chaud, Mode Race, OCR, plein écran F11 / Échap.
- DVR : REC / STOP / raccourci R, double flux, Auto-REC, anti-neige, arrêt propre.
- Studio : import, lecture, découpe, analyse, 3 profils Pro, comparateur, capture PNG, annulation.
- Guide : accordéons dépliés et contenus présents.
- Fermeture : aucun processus FFmpeg / RIFE / Real-ESRGAN orphelin, aucune exception.

Les boîtes de dialogue sont simulées et les chemins (paramètres, vidéos, temporaires) isolés
dans un dossier de test. Le test audio réel (micro) est facultatif : FPV_TEST_AUDIO=1.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from fpv_studio.core.ffmpeg_locator import find_ffmpeg
from fpv_studio.core.media_probe import probe_media
from fpv_studio.core.proc import run_hidden

FFMPEG = find_ffmpeg()
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="FFmpeg indisponible")
TEST_PATTERN_NAME = "Mire de test (simulation, sans matériel)"


# --------------------------------------------------------------------------- outillage


def wait_until(app, predicate, timeout=15.0, message="condition"):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError(f"Délai dépassé : {message}")


def pump(app, seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        app.processEvents()
        time.sleep(0.02)


def find_button(root, text):
    from PyQt6.QtWidgets import QPushButton

    matches = [b for b in root.findChildren(QPushButton) if text in b.text()]
    assert matches, f"bouton « {text} » introuvable"
    return matches[0]


def child_processes() -> list[str]:
    script = (f"Get-CimInstance Win32_Process -Filter 'ParentProcessId={os.getpid()}' | "
              "Select-Object -ExpandProperty Name")
    result = run_hidden(["powershell", "-NoProfile", "-Command", script], timeout=30)
    return [line.strip().lower() for line in result.stdout.splitlines() if line.strip()]


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    """Fenêtre principale complète, isolée du profil utilisateur."""
    from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

    root = tmp_path_factory.mktemp("e2e")
    state = {"dialogs": [], "errors": [], "save_as": None, "open_files": []}
    with pytest.MonkeyPatch.context() as mp:
        for var in ("APPDATA", "LOCALAPPDATA", "USERPROFILE"):
            mp.setenv(var, str(root / var.lower()))
        mp.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (state["save_as"] or "", "")))
        mp.setattr(QFileDialog, "getOpenFileNames", staticmethod(lambda *a, **k: (state["open_files"], "")))
        mp.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(root / "choisi")))
        for kind in ("warning", "critical", "information"):
            mp.setattr(QMessageBox, kind, staticmethod(
                lambda *a, _k=kind, **kw: state["dialogs"].append((_k, a[2] if len(a) > 2 else ""))))
        mp.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
        mp.setattr("fpv_studio.ui.studio.gallery_panel.os.startfile", lambda path: state["dialogs"].append(
            ("explorer", path)), raising=False)
        mp.setattr(sys, "excepthook", lambda *exc: state["errors"].append(exc))

        app = QApplication.instance() or QApplication([])
        from fpv_studio.config import SettingsStore
        from fpv_studio.ui.main_window import MainWindow
        from fpv_studio.ui.settings_hub import SettingsHub
        from fpv_studio.ui.theme import apply_theme

        apply_theme(app)
        hub = SettingsHub(SettingsStore(root / "settings.json"))
        hub.update(tts_enabled=False)  # aucune annonce vocale pendant les tests
        hub.patch("live", device_index=-1, device_name=TEST_PATTERN_NAME)
        hub.patch("dvr", output_dir=str(root / "dvr"))
        hub.patch("studio", export_dir=str(root / "captures"))
        window = MainWindow(hub, FFMPEG)
        window.resize(1500, 1000)
        window.show()
        yield {"app": app, "win": window, "hub": hub, "root": root, "state": state}
        if window.isVisible():
            window.close()
        pump(app, 0.5)


# --------------------------------------------------------------------------- Live


def test_live_test_pattern_and_filters(env):
    app, win, hub = env["app"], env["win"], env["hub"]
    controller, live = win._controller, win.live_page
    wait_until(app, lambda: controller.peek_latest() is not None, 20, "images de la mire")
    wait_until(app, lambda: live._stats is not None and live._stats.fps > 20, 10, "statistiques de capture")
    assert live.video._frame is not None and "simulation" in live.source_card.status_label.text()

    filters = live.filters_card
    for checkbox, field in ((filters.deinterlace, "deinterlace"), (filters.sharpen, "sharpen"),
                            (filters.clahe, "clahe"), (filters.denoise, "denoise")):
        checkbox.click()
        assert getattr(hub.settings.live, field) is True
        assert getattr(controller._capture._filters, field) is True  # appliqué à chaud au thread de capture
    filters.deint_mode.setCurrentIndex(1)
    filters.sharpen_amount.setValue(150)
    filters.clahe_clip.setValue(30)
    assert hub.settings.live.deinterlace_mode == "bob" and hub.settings.live.sharpen_amount == 1.5
    assert controller._capture._filters.clahe_clip == 3.0
    pump(app, 1.0)
    assert float(filters.cost_label.text().split()[0]) > 0  # coût de traitement mesuré en direct
    for checkbox in (filters.deinterlace, filters.sharpen, filters.clahe, filters.denoise):
        checkbox.click()
    assert not controller._capture._filters.any_enabled

    source = live.source_card
    source.aspect_combo.setCurrentIndex(1)
    assert live.video._aspect == "16:9"
    source.smooth_check.click()
    assert live.video._smooth is False
    source.smooth_check.click()
    source.aspect_combo.setCurrentIndex(0)


def test_device_refresh_lists_test_pattern(env):
    app, win = env["app"], env["win"]
    source = win.live_page.source_card
    source.refresh_button.click()
    wait_until(app, lambda: any("Mire" in source.device_combo.itemText(i) for i in range(source.device_combo.count())),
               20, "liste des périphériques")
    assert source.current_device().index == -1  # le choix de l'utilisateur est conservé


def test_race_mode_end_to_end(env):
    from fpv_studio.ui.widgets.video_view import Mode

    app, win, hub = env["app"], env["win"], env["hub"]
    live, controller = win.live_page, win._controller
    race = live.race_card
    race.enable_check.click()
    assert controller.race_worker is not None
    find_button(race, "Couleur cible").click()
    assert live.video._mode is Mode.PICK_COLOR
    live.video.point_picked.emit(0.5, 0.5)
    assert hub.settings.race.target_hsv is not None and live.video._mode is Mode.NONE
    hub.patch("race", target_hsv=(0, 200, 200), enter_threshold=0.05, exit_threshold=0.01, min_lap_s=1.0)
    find_button(race, "Zone").click()
    assert live.video._mode is Mode.SELECT_ZONE
    live.video.rect_selected.emit(Mode.SELECT_ZONE, (0.1, 0.1, 0.8, 0.8))
    assert hub.settings.race.zone == (0.1, 0.1, 0.8, 0.8)
    find_button(race, "✕").click()
    assert hub.settings.race.zone is None
    race.tolerance.setValue(15)
    race.min_lap.setValue(1.5)
    race.announce.click()
    assert hub.settings.race.hue_tolerance == 15 and hub.settings.race.announce is False
    hub.patch("race", min_lap_s=1.0)
    wait_until(app, lambda: race.coverage.value() > 5, 12, "porte rouge détectée")
    wait_until(app, lambda: controller.race_worker.timer.running, 12, "passage de porte → départ du chrono")
    find_button(race, "Réinitialiser").click()
    assert race.laps.count() == 0 and not controller.race_worker.timer.running
    race.enable_check.click()
    assert controller.race_worker is None


def test_ocr_option_reports_missing_tesseract_or_runs(env):
    from fpv_studio.core.voltage_ocr import find_tesseract
    from fpv_studio.ui.widgets.video_view import Mode

    app, win, hub, state = env["app"], env["win"], env["hub"], env["state"]
    ocr = win.live_page.ocr_card
    state["dialogs"].clear()
    ocr.enable_check.click()
    if find_tesseract() is None:
        assert not ocr.enable_check.isChecked() and win._controller._ocr is None
        assert any("Tesseract" in text for kind, text in state["dialogs"] if kind == "warning")
    else:
        assert win.live_page.video._mode is Mode.SELECT_OCR  # zone demandée automatiquement
        win.live_page.video.rect_selected.emit(Mode.SELECT_OCR, (0.02, 0.84, 0.3, 0.14))
        wait_until(app, lambda: "V" in ocr.voltage_label.text() and "—" not in ocr.voltage_label.text(), 15,
                   "lecture OCR de la tension de la mire")
        ocr.enable_check.click()
    find_button(ocr, "Zone de tension").click()
    assert win.live_page.video._mode is Mode.SELECT_OCR
    win._on_escape()  # Échap annule une sélection en cours
    assert win.live_page.video._mode is Mode.NONE
    ocr.threshold.setValue(3.5)
    ocr.cells.setCurrentIndex(4)
    ocr.voice.click()
    assert hub.settings.ocr.critical_cell_v == 3.5 and hub.settings.ocr.cell_count == 4
    assert hub.settings.ocr.voice_alert is False


# --------------------------------------------------------------------------- DVR


def _record(app, win, seconds=1.5):
    recorder = win._controller.recorder
    win.live_page.dvr_bar.rec_button.click()
    wait_until(app, lambda: recorder.recording, 5, "démarrage REC")
    paths = recorder.output_paths
    pump(app, seconds)
    wait_until(app, lambda: win.live_page.dvr_bar.size_label.text() != "—", 3, "taille du fichier en direct")
    assert recorder.bytes_on_disk() > 0
    win.live_page.dvr_bar.rec_button.click()
    wait_until(app, lambda: not recorder.recording and not recorder._finalizers, 25, "finalisation DVR")
    return [probe_media(p, FFMPEG.ffprobe) for p in paths]


def test_dvr_rec_stop_dual_stream_and_settings(env):
    app, win, hub = env["app"], env["win"], env["hub"]
    dvr = win.live_page.dvr_card
    find_button(dvr, "…").click()
    assert hub.settings.dvr.output_dir.endswith("choisi")
    hub.patch("dvr", output_dir=str(env["root"] / "dvr"))
    dvr.container.setCurrentIndex(1)
    dvr.fps.setCurrentIndex(1)
    dvr.bitrate.setValue(6)
    dvr.dual_check.click()
    assert (hub.settings.dvr.container, hub.settings.dvr.fps, hub.settings.dvr.bitrate_kbps) == ("mkv", 60, 6000)
    assert "Bruit mesuré" in dvr.noise_label.text() and "—" not in dvr.noise_label.text()
    main, raw = _record(app, win)
    assert main.width == 720 and main.fps == pytest.approx(60, abs=0.5) and main.duration_s > 1.0
    assert raw is not None and raw.duration_s > 1.0  # double flux : brut + traité
    dvr.dual_check.click()
    dvr.container.setCurrentIndex(0)
    dvr.fps.setCurrentIndex(0)
    dvr.resolution.setCurrentIndex(1)
    (upscaled,) = _record(app, win, 1.0)
    assert (upscaled.width, upscaled.height) == (1440, 1080) and upscaled.fps == pytest.approx(50, abs=0.5)
    dvr.resolution.setCurrentIndex(0)


def test_dvr_keyboard_shortcut_and_auto_rec(env):
    from PyQt6.QtGui import QKeySequence, QShortcut

    app, win, hub = env["app"], env["win"], env["hub"]
    recorder = win._controller.recorder
    shortcuts = {s.key().toString(): s for s in win.findChildren(QShortcut)}
    assert set(shortcuts) >= {"F11", "Esc", "R", "F1"}
    shortcuts["R"].activated.emit()
    wait_until(app, lambda: recorder.recording, 5, "REC via la touche R")
    pump(app, 0.5)
    shortcuts["R"].activated.emit()
    wait_until(app, lambda: not recorder.recording and not recorder._finalizers, 25, "STOP via la touche R")
    assert QKeySequence("R").toString() == "R"

    win.live_page.dvr_card.auto_rec.click()
    assert hub.settings.dvr.auto_rec is True
    win._controller._on_signal_changed(True)   # signal vidéo valide → REC automatique
    wait_until(app, lambda: recorder.recording, 5, "Auto-REC démarrage")
    pump(app, 0.5)
    win._controller._on_signal_changed(False)  # perte de signal → arrêt automatique
    wait_until(app, lambda: not recorder.recording and not recorder._finalizers, 25, "Auto-REC arrêt")
    win.live_page.dvr_card.auto_rec.click()
    win.live_page.dvr_card.anti_snow.click()
    win.live_page.dvr_card.snow_threshold.setValue(30)
    assert hub.settings.dvr.anti_snow is False and win._controller._capture._snow_threshold == 30.0
    win.live_page.dvr_card.anti_snow.click()


@pytest.mark.skipif(os.environ.get("FPV_TEST_AUDIO") != "1", reason="test micro réel facultatif (FPV_TEST_AUDIO=1)")
def test_dvr_records_audio_and_stops_cleanly(env):
    app, win, hub = env["app"], env["win"], env["hub"]
    dvr = win.live_page.dvr_card
    if dvr.audio_combo.count() == 0:
        pytest.skip("aucune entrée audio DirectShow")
    dvr.audio_check.click()
    assert hub.settings.dvr.record_audio and hub.settings.dvr.audio_device
    (clip,) = _record(app, win, 2.0)
    assert clip.has_audio and clip.duration_s > 1.5  # -shortest : FFmpeg s'arrête avec la vidéo
    dvr.audio_check.click()


# --------------------------------------------------------------------------- plein écran & guide


def test_fullscreen_and_escape(env):
    app, win = env["app"], env["win"]
    find_button(win.live_page.source_card, "Plein écran").click()
    wait_until(app, lambda: win.isFullScreen(), 5, "plein écran")
    assert not win.header.isVisible() and not win.live_page.side.isVisible()
    win._on_escape()
    wait_until(app, lambda: not win.isFullScreen(), 5, "sortie du plein écran")
    assert win.header.isVisible() and win.live_page.side.isVisible()
    win.live_page.video.double_clicked.emit()
    wait_until(app, lambda: win.isFullScreen(), 5, "plein écran par double-clic")
    win.toggle_fullscreen()
    wait_until(app, lambda: not win.isFullScreen(), 5, "F11 pour sortir")


def test_guide_accordions_unfold_with_content(env):
    app, win = env["app"], env["win"]
    guide = win.guide
    guide.toggle()
    pump(app, 0.2)
    assert guide.bar.content.isVisible()
    expected = ("Skyzone", "porte", "RIFE", "Live brut")
    for section, keyword in zip(guide.sections, expected, strict=True):
        if not section.content.isVisible():
            section.header.click()
        pump(app, 0.1)
        assert section.content.isVisible()
        from PyQt6.QtWidgets import QLabel

        assert any(keyword in label.text() for label in section.content.findChildren(QLabel)), keyword
        section.header.click()
        assert not section.content.isVisible()
    guide.toggle()
    assert not guide.bar.content.isVisible()


# --------------------------------------------------------------------------- Studio


@pytest.fixture(scope="module")
def clip(env):
    path = env["root"] / "vol_externe.mp4"
    result = run_hidden([FFMPEG.ffmpeg, "-hide_banner", "-y", "-f", "lavfi", "-i",
                         "testsrc2=size=720x576:rate=50:duration=1.5", "-f", "lavfi", "-i",
                         "mandelbrot=size=720x576:rate=50,trim=duration=1.5", "-f", "lavfi", "-i",
                         "sine=frequency=440:duration=3", "-filter_complex",
                         "[0][1]concat=n=2,tinterlace=mode=interleave_top,setfield=tff,noise=alls=12:allf=t+u,"
                         "format=yuv420p[v]", "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-crf", "16",
                         "-c:a", "aac", "-shortest", str(path)], timeout=120)
    assert result.returncode == 0, result.stderr
    return path


def _open_studio(env, clip):
    app, win, state = env["app"], env["win"], env["state"]
    win._nav.button(1).click()
    assert win.pages.currentIndex() == 1
    studio = win.studio_page
    state["open_files"] = [str(clip)]
    find_button(studio.gallery, "Importer").click()
    wait_until(app, lambda: studio._media is not None and Path(studio._media.path) == clip, 10, "vidéo importée")
    return studio


def test_studio_import_playback_trim_and_analysis(env, clip):
    app = env["app"]
    studio = _open_studio(env, clip)
    wait_until(app, lambda: studio.timeline._duration > 2.5, 10, "durée dans la frise")
    studio.play_button.click()
    wait_until(app, lambda: studio._position > 0.3, 10, "lecture")
    studio.play_button.click()
    studio.timeline.seek_requested.emit(0.8)
    wait_until(app, lambda: abs(studio._position - 0.8) < 0.15, 10, "positionnement")
    find_button(studio, "Début ici").click()
    studio.timeline.seek_requested.emit(2.2)
    wait_until(app, lambda: abs(studio._position - 2.2) < 0.15, 10, "positionnement fin")
    find_button(studio, "Fin ici").click()
    trim_in, trim_out = studio.timeline.trim
    assert trim_in == pytest.approx(0.8, abs=0.15) and trim_out == pytest.approx(2.2, abs=0.15)
    studio.render_panel.analyze_button.click()
    wait_until(app, lambda: studio._analysis_is_current(), 60, "analyse automatique")
    text = studio.render_panel.diagnosis.text()
    assert "Entrelacement réel" in text and "Bruit" in text and "Netteté CAS" in text
    find_button(studio.gallery, "📂").click()
    assert any(kind == "explorer" for kind, _ in env["state"]["dialogs"])


@pytest.mark.parametrize("preset_index,expected_fps", [(0, 25.0), (1, 60.0), (2, 60.0)])
def test_studio_renders_each_pro_preset(env, clip, preset_index, expected_fps):
    from fpv_studio.studio.ai_tools import detect_ai_tools

    app, state = env["app"], env["state"]
    studio = _open_studio(env, clip) if env["win"].studio_page._media is None else env["win"].studio_page
    panel = studio.render_panel
    panel._preset_group.button(preset_index).click()
    panel.preset.setCurrentIndex(1)  # préréglage x264 « moyen » : tests plus rapides
    tools = detect_ai_tools()
    if preset_index > 0 and not tools.has_rife:
        expected_fps = 25.0  # repli documenté : FPS natif sans RIFE
    output = env["root"] / f"rendu_{preset_index}.mp4"
    state["save_as"] = str(output)
    previous_job = studio._job
    state["dialogs"].clear()
    panel.render_button.click()
    wait_until(app, lambda: studio._job is not previous_job or state["dialogs"], 60, "démarrage du rendu")
    assert studio._job is not previous_job, state["dialogs"]
    trim_before = studio.timeline.trim
    pump(app, 1.0)  # le comparateur se ferme et la vidéo est rouverte pendant le rendu…
    assert studio.timeline.trim == trim_before  # … sans perdre la découpe choisie
    wait_until(app, lambda: not studio._job.isRunning(), 300, "fin du rendu")
    pump(app, 0.5)
    assert "terminé" in panel.eta_label.text(), (panel.eta_label.text(), state["dialogs"])
    info = probe_media(str(output), FFMPEG.ffprobe)
    assert (info.width, info.height) == (1440, 1080) and info.fps == pytest.approx(expected_fps, abs=0.5)
    assert info.has_audio and not output.with_name(f"{output.stem}.partiel.mp4").exists()
    assert studio.compare_button.isChecked()
    wait_until(app, lambda: studio.view.current_frames()[1] is not None, 10, "image « après » du comparateur")
    find_button(studio, "Capture PNG").click()
    assert list((env["root"] / "captures").glob("capture_*.png"))
    from fpv_studio.paths import render_temp_dir

    assert not any(render_temp_dir().iterdir())  # images temporaires supprimées


def test_studio_cancel_keeps_existing_file(env, clip):
    app, state = env["app"], env["state"]
    studio = env["win"].studio_page
    panel = studio.render_panel
    panel._preset_group.button(1).click()
    existing = env["root"] / "deja_la.mp4"
    existing.write_bytes(b"rendu precedent")
    state["save_as"] = str(existing)
    panel.render_button.click()
    wait_until(app, lambda: studio._job is not None and studio._job.isRunning(), 30, "rendu lancé")
    panel.cancel_button.click()
    wait_until(app, lambda: not studio._job.isRunning(), 30, "annulation")
    pump(app, 0.3)
    assert existing.read_bytes() == b"rendu precedent"
    assert "interrompu" in panel.eta_label.text()


# --------------------------------------------------------------------------- fermeture


def test_close_leaves_no_orphan_process_nor_exception(env):
    app, win, state = env["app"], env["win"], env["state"]
    win._nav.button(0).click()
    win.live_page.dvr_bar.rec_button.click()  # fermeture PENDANT un enregistrement
    wait_until(app, lambda: win._controller.recorder.recording, 5, "REC avant fermeture")
    pump(app, 0.5)
    win.close()
    pump(app, 1.0)
    leftovers = [name for name in child_processes()
                 if any(tool in name for tool in ("ffmpeg", "rife", "realesrgan"))]
    assert leftovers == [], leftovers
    assert state["errors"] == [], state["errors"]
    assert not [d for d in state["dialogs"] if d[0] == "critical"], state["dialogs"]
    subprocess.run(["cmd", "/c", "ver"], capture_output=True, check=False)  # pas de handle bloqué

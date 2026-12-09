"""Tests d'intégration : vrais processus FFmpeg (ignorés si FFmpeg est absent)."""

from __future__ import annotations

import time

import numpy as np
import pytest

from fpv_studio.core.dvr_command import RecordSpec
from fpv_studio.core.ffmpeg_locator import find_ffmpeg
from fpv_studio.core.ffmpeg_pipeline import RenderOptions, build_render_plan
from fpv_studio.core.media_probe import probe_media
from fpv_studio.core.signal_detector import SignalState

FFMPEG = find_ffmpeg()
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="FFmpeg indisponible")


@pytest.fixture(scope="module")
def qt_app():
    from PyQt6.QtCore import QCoreApplication

    return QCoreApplication.instance() or QCoreApplication([])


def _packet(seq: int, state: SignalState = SignalState.VALID):
    from fpv_studio.live.capture_worker import FramePacket

    frame = np.full((576, 720, 3), (seq * 7) % 255, dtype=np.uint8)
    return FramePacket(seq, time.perf_counter(), frame, frame, state, 1.0)


def test_recorder_writes_playable_file(tmp_path, qt_app):
    from fpv_studio.live.recorder import Recorder, RecordingPlan

    output = tmp_path / "dvr.mp4"
    spec = RecordSpec(FFMPEG.ffmpeg, str(output), 720, 576, 50)
    recorder = Recorder()
    recorder.push(_packet(0))
    recorder.start(RecordingPlan(spec, None, anti_snow=True))
    for seq in range(1, 40):
        recorder.push(_packet(seq, SignalState.SNOW if seq % 5 == 0 else SignalState.VALID))
        time.sleep(0.02)
    recorder.stop()
    deadline = time.time() + 20
    while time.time() < deadline and (not output.exists() or output.stat().st_size == 0):
        time.sleep(0.2)
    time.sleep(1.0)
    info = probe_media(str(output), FFMPEG.ffprobe)
    assert info is not None and info.width == 720 and info.duration_s > 0.3


def test_render_plan_executes(tmp_path, qt_app):
    from fpv_studio.core.proc import run_hidden

    src = tmp_path / "src.mp4"
    run_hidden([FFMPEG.ffmpeg, "-y", "-f", "lavfi", "-i", "testsrc2=size=720x576:rate=25:duration=2",
                "-pix_fmt", "yuv420p", str(src)], timeout=60)
    media = probe_media(str(src), FFMPEG.ffprobe)
    opts = RenderOptions(target_fps=50, interp_quality="fast", denoise="hqdn3d", upscale_1080p=True,
                         trim_start=0.5, trim_end=1.5, keep_audio=False, preset="ultrafast")
    out = tmp_path / "out.mp4"
    plan = build_render_plan(FFMPEG.ffmpeg, media, str(out), opts, str(tmp_path / "work"))
    for step in plan.steps:
        (tmp_path / "work").mkdir(exist_ok=True)
        result = run_hidden(list(step.args), timeout=120)
        assert result.returncode == 0, result.stderr
    rendered = probe_media(str(out), FFMPEG.ffprobe)
    assert rendered.height == 1080 and rendered.width == 1440
    assert rendered.fps == pytest.approx(50, abs=0.5)
    assert rendered.duration_s == pytest.approx(1.0, abs=0.2)


def test_quick_stop_restart_produces_two_clean_files(tmp_path, qt_app):
    from fpv_studio.live.recorder import Recorder, RecordingPlan

    recorder = Recorder()
    recorder.push(_packet(0))
    outputs = [tmp_path / "a.mkv", tmp_path / "b.mkv"]
    for index, output in enumerate(outputs):
        spec = RecordSpec(FFMPEG.ffmpeg, str(output), 720, 576, 50, container="mkv")
        recorder.start(RecordingPlan(spec, None, anti_snow=False))
        for seq in range(1, 15):
            recorder.push(_packet(seq + index * 100))
            time.sleep(0.02)
        recorder.stop()  # redémarrage immédiat : sessions isolées
    recorder.wait_finalized()
    for output in outputs:
        info = probe_media(str(output), FFMPEG.ffprobe)
        assert info is not None and 0.1 < info.duration_s < 2.0

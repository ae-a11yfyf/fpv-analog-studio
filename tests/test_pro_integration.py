"""Intégration réelle du moteur Pro : analyse + rendu (FFmpeg, et RIFE si installé)."""

from __future__ import annotations

import subprocess
from itertools import pairwise

import pytest

from fpv_studio.core.ffmpeg_locator import find_ffmpeg
from fpv_studio.core.ffmpeg_pipeline import RenderOptions, build_render_plan
from fpv_studio.core.media_probe import probe_media
from fpv_studio.core.proc import run_hidden
from fpv_studio.core.restoration_plan import ProSettings, plan_restoration
from fpv_studio.studio.ai_tools import detect_ai_tools
from fpv_studio.studio.analysis_job import analyze_video

FFMPEG = find_ffmpeg()
TOOLS = detect_ai_tools()
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="FFmpeg indisponible")

# Clip « analogique dégradé » : entrelacé TFF, sombre, dominante verte, grain, coupure de scène à 1 s.
DEGRADED = ("[0][1]concat=n=2,tinterlace=mode=interleave_top,setfield=tff,eq=brightness=-0.12:contrast=0.85,"
            "colorbalance=gm=0.12:gh=0.08,noise=alls=14:allf=t+u,format=yuv420p")


@pytest.fixture(scope="module")
def degraded_clip(tmp_path_factory):
    path = tmp_path_factory.mktemp("clip") / "analog.mp4"
    result = run_hidden([FFMPEG.ffmpeg, "-hide_banner", "-y", "-f", "lavfi", "-i",
                         "testsrc2=size=720x576:rate=50:duration=1", "-f", "lavfi", "-i",
                         "mandelbrot=size=720x576:rate=50,trim=duration=1", "-filter_complex", DEGRADED,
                         "-c:v", "libx264", "-crf", "14", str(path)], timeout=120)
    assert result.returncode == 0, result.stderr
    return probe_media(str(path), FFMPEG.ffprobe)


@pytest.fixture(scope="module")
def qt_app():
    from PyQt6.QtCore import QCoreApplication

    return QCoreApplication.instance() or QCoreApplication([])


def _run(plan, qt_app):
    from fpv_studio.studio.render_job import RenderJob

    job = RenderJob(plan)
    outcome: dict[str, str] = {}
    job.succeeded.connect(lambda path: outcome.update(ok=path))
    job.failed.connect(lambda message: outcome.update(error=message))
    job.start()
    while not job.wait(50):
        qt_app.processEvents()
    qt_app.processEvents()
    assert "error" not in outcome, outcome.get("error")
    return probe_media(plan.output, FFMPEG.ffprobe)


def test_analysis_detects_interlacing_and_noise(degraded_clip):
    analysis = analyze_video(FFMPEG.ffmpeg, degraded_clip.path, 0.0, degraded_clip.duration_s)
    assert analysis.interlace.is_interlaced and analysis.interlace.parity == "tff"
    assert analysis.noise > 2.0
    assert analysis.frames_sampled >= 20


def test_master_pro_render(degraded_clip, tmp_path, qt_app):
    analysis = analyze_video(FFMPEG.ffmpeg, degraded_clip.path, 0.0, degraded_clip.duration_s)
    settings = ProSettings(preset="master", intensity=80)
    plan = plan_restoration(analysis, settings)
    render = build_render_plan(FFMPEG.ffmpeg, degraded_clip, str(tmp_path / "master.mp4"),
                               RenderOptions(preset="ultrafast"), plan, settings, str(tmp_path / "w"))
    info = _run(render, qt_app)
    assert (info.width, info.height) == (1440, 1080)
    assert info.fps == pytest.approx(degraded_clip.fps, abs=0.5)
    assert not (tmp_path / "w").exists()  # dossier de travail nettoyé


@pytest.mark.skipif(not TOOLS.has_rife, reason="rife-ncnn-vulkan non installé (scripts/get_ai_tools.ps1)")
def test_fluid_rife_render_protects_scene_cut(degraded_clip, tmp_path, qt_app):
    analysis = analyze_video(FFMPEG.ffmpeg, degraded_clip.path, 0.0, degraded_clip.duration_s)
    settings = ProSettings(preset="fluid", target_fps=60)
    plan = plan_restoration(analysis, settings, rife_available=True)
    render = build_render_plan(FFMPEG.ffmpeg, degraded_clip, str(tmp_path / "fluid.mp4"),
                               RenderOptions(preset="ultrafast"), plan, settings, str(tmp_path / "w"), TOOLS)
    info = _run(render, qt_app)
    assert info.fps == pytest.approx(60, abs=0.5) and info.height == 1080
    assert info.duration_s == pytest.approx(degraded_clip.duration_s, abs=0.15)


def _gray_ramp_through(vf: str) -> list[int]:
    import numpy as np

    ramp = np.dstack([np.tile(np.arange(256, dtype=np.uint8), (2, 1))] * 3).tobytes()
    result = subprocess.run([FFMPEG.ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt",
                             "rgb24", "-s", "256x2", "-i", "-", "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                            input=ramp, capture_output=True, check=True)
    return np.frombuffer(result.stdout, np.uint8).reshape(2, 256, 3)[0, :, 1].astype(int).tolist()


@pytest.mark.parametrize("p1,p99,mean,clip_high,intensity", [
    (0.09, 0.90, 0.30, 0.0, 50),   # cas réel de la revue : noirs laiteux + vol sombre
    (0.085, 0.95, 0.37, 0.0, 50),
    (0.12, 0.80, 0.20, 0.0, 100),
    (0.05, 0.995, 0.45, 0.08, 100),
    (0.10, 0.85, 0.25, 0.06, 0),
])
def test_tonal_chain_never_inverts_in_real_ffmpeg(p1, p99, mean, clip_high, intensity):
    """Non-régression : la spline de `curves` ne doit jamais inverser ombres et tons moyens."""
    from fpv_studio.core.ffmpeg_pipeline import grade_filters
    from fpv_studio.core.video_analysis import InterlaceReport, VideoAnalysis

    analysis = VideoAnalysis(InterlaceReport(), 2.0, mean, p1, p99, clip_high, 0.0, 0.4, (1, 1, 1), 4.0, 5.0, 24)
    chain = [f for f in grade_filters(plan_restoration(analysis, ProSettings(intensity=intensity)))
             if not f.startswith("vibrance")]
    out = _gray_ramp_through(",".join(chain) or "null")
    assert all(b >= a for a, b in pairwise(out)), out


def test_hqdn3d_luma_spatial_really_off():
    """hqdn3d=0:… vaut le défaut 4 ; 0.01 désactive vraiment le flou spatial de la luminance."""
    from fpv_studio.core.ffmpeg_pipeline import LUMA_SPATIAL_OFF

    def psnr(vf):
        result = run_hidden([FFMPEG.ffmpeg, "-hide_banner", "-f", "lavfi", "-i",
                             "testsrc2=size=320x240:rate=5:duration=1,noise=alls=10:allf=t,format=yuv420p,split[a][b];"
                             f"[b]{vf}[c];[a][c]psnr", "-f", "null", "-"], timeout=60)
        return float(result.stderr.rsplit("y:", 1)[1].split()[0])

    assert psnr(f"hqdn3d={LUMA_SPATIAL_OFF}:0.01:0.01:0.01") > psnr("hqdn3d=0:0.01:0.01:0.01") + 3


def test_cancelled_render_keeps_existing_output(degraded_clip, tmp_path, qt_app):
    from fpv_studio.core.ffmpeg_pipeline import RenderPlan, RenderStep

    existing = tmp_path / "rendu.mp4"
    existing.write_bytes(b"ancien rendu")
    partial = tmp_path / "rendu.partiel.mp4"
    failing = RenderStep("échec volontaire", "ffmpeg", (FFMPEG.ffmpeg, "-hide_banner", "-i", "inexistant.mp4",
                                                        str(partial)), 1.0, 1.0)
    plan = RenderPlan((failing,), str(partial), str(tmp_path / "w"), 1.0, 25.0, False, False)
    from fpv_studio.studio.render_job import RenderJob

    job = RenderJob(plan, final_output=str(existing))
    errors = []
    job.failed.connect(errors.append)
    job.start()
    while not job.wait(50):
        qt_app.processEvents()
    qt_app.processEvents()
    assert errors and existing.read_bytes() == b"ancien rendu" and not partial.exists()

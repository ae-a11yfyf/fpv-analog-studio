"""Moteur Pro — analyse automatique et décisions adaptatives (logique pure)."""

from __future__ import annotations

from dataclasses import replace
from itertools import pairwise

import cv2
import numpy as np
import pytest

from fpv_studio.core.restoration_plan import (
    ProSettings,
    intensity_scale,
    plan_restoration,
)
from fpv_studio.core.video_analysis import (
    InterlaceReport,
    VideoAnalysis,
    aggregate,
    cast_gains,
    estimate_noise,
    frame_stats,
    idet_command,
    parse_idet,
    sample_times,
)

IDET_STDERR = """[Parsed_idet_0 @ 0x1] Repeated Fields: Neither:   150 Top:     0 Bottom:     0
[Parsed_idet_0 @ 0x1] Single frame detection: TFF:    90 BFF:     2 Progressive:    40 Undetermined:    18
[Parsed_idet_0 @ 0x1] Multi frame detection: TFF:   120 BFF:     0 Progressive:    25 Undetermined:     5
"""

CLEAN_BRIGHT = VideoAnalysis(
    interlace=InterlaceReport(0, 0, 200, 0), noise=1.2, luma_mean=0.55, luma_p1=0.02, luma_p99=0.97,
    clip_high=0.002, clip_low=0.001, saturation=0.45, wb_gains=(1.0, 1.0, 1.0), detail=7.0, motion=12.0,
    frames_sampled=24)


def _natural_frame(seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    base = cv2.resize(rng.integers(40, 210, (36, 45, 3), dtype=np.uint8), (720, 576), interpolation=cv2.INTER_CUBIC)
    return cv2.GaussianBlur(base, (0, 0), 1.5)


# ----------------------------------------------------------------------------- mesures
def test_parse_idet_uses_multi_frame_summary():
    report = parse_idet(IDET_STDERR)
    assert (report.tff, report.bff, report.progressive) == (120, 0, 25)
    assert report.is_interlaced and report.parity == "tff"
    assert parse_idet("rien") == InterlaceReport()
    assert not InterlaceReport(2, 0, 0, 100).is_interlaced  # trop peu de preuves


def test_idet_command_is_bounded():
    cmd = idet_command("ffmpeg", "v.mp4", 3.0, 20.0)
    assert cmd[cmd.index("-ss") + 1] == "3.000" and cmd[cmd.index("-t") + 1] == "20.000"
    assert cmd[cmd.index("-vf") + 1] == "idet" and cmd[-2:] == ["null", "-"]


@pytest.mark.parametrize("sigma", [3.0, 8.0])
def test_noise_estimator_recovers_sigma(sigma):
    clean = cv2.cvtColor(_natural_frame(), cv2.COLOR_BGR2GRAY).astype(np.float32)
    noisy = np.clip(clean + np.random.default_rng(1).normal(0, sigma, clean.shape), 0, 255).astype(np.uint8)
    assert estimate_noise(noisy) == pytest.approx(sigma, rel=0.3)
    assert estimate_noise(clean.astype(np.uint8)) < 1.5


def _scene(sky_bgr: tuple[int, int, int], ground_bgr: tuple[int, int, int]) -> np.ndarray:
    rng = np.random.default_rng(0)
    frame = np.zeros((200, 200, 3), np.int16)
    frame[:100], frame[100:] = sky_bgr, ground_bgr
    return np.clip(frame + rng.integers(-12, 12, frame.shape), 0, 255).astype(np.uint8)


@pytest.mark.parametrize("name,sky,ground,expected", [
    ("herbe seule", (40, 140, 60), (30, 160, 40), None),
    ("ciel bleu naturel", (220, 190, 160), (40, 140, 60), "aucune"),
    ("dominante verte", (200, 215, 195), (60, 110, 70), "verte"),
    ("dominante jaune", (170, 205, 210), (60, 100, 90), "jaune"),
])
def test_cast_detection_corrects_only_green_or_yellow(name, sky, ground, expected):
    gains = cast_gains(_scene(sky, ground))
    if expected is None:
        assert gains is None, name  # aucune référence neutre : jamais de correction vers le magenta
        return
    plan = plan_restoration(replace(CLEAN_BRIGHT, wb_gains=gains), ProSettings())
    if expected == "aucune":
        assert plan.wb_gains is None, name  # ciel bleu conservé
    elif expected == "verte":
        assert plan.wb_gains is not None and plan.wb_gains[1] < 1.0
    else:
        assert plan.wb_gains is not None and plan.wb_gains[2] > 1.0


def test_frame_stats_and_aggregate_are_robust():
    stats = [frame_stats(_natural_frame(seed)) for seed in range(3)]
    burned = np.full((576, 720, 3), 255, np.uint8)
    stats.append(frame_stats(burned))
    analysis = aggregate(InterlaceReport(), stats, [5.0, 6.0, 40.0])
    assert analysis.frames_sampled == 4
    assert analysis.clip_high < 0.5  # médiane : une image brûlée ne fausse pas le diagnostic
    assert 0.0 <= analysis.luma_p1 <= analysis.luma_mean <= analysis.luma_p99 <= 1.0
    with pytest.raises(ValueError):
        aggregate(InterlaceReport(), [], [])


def test_sample_times_are_inside_range():
    times = sample_times(10.0, 20.0, 5)
    assert len(times) == 5 and all(10.0 < t < 20.0 for t in times)


# ----------------------------------------------------------------------------- décisions
def test_clean_bright_video_gets_no_destructive_filter():
    plan = plan_restoration(CLEAN_BRIGHT, ProSettings())
    assert plan.deinterlace is False
    assert plan.denoise is None
    assert plan.wb_gains is None
    assert any("aucun débruitage" in note for note in plan.notes)


def test_noisy_dark_video_gets_chroma_and_shadow_denoise():
    dark = replace(CLEAN_BRIGHT, noise=6.0, luma_mean=0.25)
    plan = plan_restoration(dark, ProSettings())
    assert plan.denoise is not None
    assert plan.denoise.chroma_temporal > plan.denoise.luma_temporal > 0
    assert plan.denoise.shadow_full < plan.denoise.shadow_none


def test_real_interlacing_enables_bwdif_with_detected_parity():
    interlaced = replace(CLEAN_BRIGHT, interlace=InterlaceReport(0, 140, 10, 0))
    plan = plan_restoration(interlaced, ProSettings())
    assert plan.deinterlace and plan.parity == "bff"


def test_intensity_slider_scales_effects_monotonically():
    dull = replace(CLEAN_BRIGHT, saturation=0.2, detail=3.0, noise=5.0, luma_mean=0.3)
    subtle, cinema = (plan_restoration(dull, ProSettings(intensity=k)) for k in (0, 100))
    assert subtle.cas < cinema.cas and subtle.vibrance < cinema.vibrance
    assert intensity_scale(0) == 0.5 and intensity_scale(50) == 1.0 and intensity_scale(100) == 1.5


def test_levels_and_tone_curve_are_separate_and_monotonic():
    washed = replace(CLEAN_BRIGHT, luma_p1=0.10, luma_p99=0.85, clip_high=0.0, clip_low=0.0, luma_mean=0.3)
    plan = plan_restoration(washed, ProSettings())
    assert plan.levels is not None and 0 < plan.levels[0] <= 0.12 and 0.88 <= plan.levels[1] < 1.0  # plafonds
    curve = plan.curve
    assert curve is not None and len(curve) == 17  # fonction lisse finement échantillonnée
    assert curve[0] == (0.0, 0.0) and curve[-1] == (1.0, 1.0)
    assert all(b[0] > a[0] and b[1] >= a[1] for a, b in pairwise(curve))
    assert dict(curve)[0.1875] > 0.1875  # ombres débouchées
    burned = plan_restoration(replace(CLEAN_BRIGHT, clip_high=0.08, luma_p99=0.99), ProSettings()).curve
    assert burned is not None and dict(burned)[0.8125] < 0.8125  # épaule douce sur le ciel brûlé
    assert plan_restoration(CLEAN_BRIGHT, ProSettings()).curve is None  # exposition correcte : rien


@pytest.mark.parametrize("lift,drop", [(0.0675, 0.0), (0.0, 0.07), (0.0675, 0.07)])
def test_tone_function_strictly_increasing_at_max_strength(lift, drop):
    from fpv_studio.core.restoration_plan import tone_function

    values = [tone_function(i / 1000, lift, drop) for i in range(1001)]
    assert all(b > a for a, b in pairwise(values))


def test_vibrance_only_for_dull_colors_and_wb_bounded():
    assert plan_restoration(replace(CLEAN_BRIGHT, saturation=0.6), ProSettings()).vibrance == 0.0
    assert plan_restoration(replace(CLEAN_BRIGHT, saturation=0.15), ProSettings()).vibrance > 0.1
    gains = plan_restoration(replace(CLEAN_BRIGHT, wb_gains=(1.4, 0.7, 1.0)), ProSettings(intensity=100)).wb_gains
    assert gains is not None and all(0.88 <= g <= 1.15 for g in gains)


def test_scene_threshold_and_sr_dosing():
    calm, wild = (plan_restoration(replace(CLEAN_BRIGHT, motion=m), ProSettings(preset="fluid")) for m in (1.0, 30.0))
    assert calm.scdet_threshold < wild.scdet_threshold <= 25
    extreme = plan_restoration(CLEAN_BRIGHT, ProSettings(preset="extreme"), sr_available=True)
    master = plan_restoration(CLEAN_BRIGHT, ProSettings(preset="master"))
    assert extreme.cas < master.cas  # la super-résolution reconstruit déjà les contours
    assert 0.55 <= extreme.sr_blend <= 0.85
    assert any("RIFE" in n for n in extreme.notes)
    no_rife = plan_restoration(CLEAN_BRIGHT, ProSettings(preset="fluid"), rife_available=False)
    assert not any("RIFE" in n for n in no_rife.notes)

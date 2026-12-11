"""Moteur Pro — construction du pipeline et protection des coupures de scène."""

from __future__ import annotations

from dataclasses import replace

import pytest

from fpv_studio.core.ffmpeg_pipeline import (
    N_OUT,
    AiTools,
    RenderOptions,
    build_render_plan,
    default_output_name,
    effective_target_fps,
    estimate_temp_bytes,
    hd_scale_filter,
    rate,
    trimmed_duration,
)
from fpv_studio.core.media_probe import MediaInfo
from fpv_studio.core.restoration_plan import DenoiseParams, ProSettings, RestorationPlan
from fpv_studio.core.scene_repair import (
    parse_scene_cuts,
    plan_repairs,
    repair_scene_cuts,
    rife_mapping,
)
from fpv_studio.studio.render_job import resolve_args, resolve_target

SRC = MediaInfo("C:/v/vol.mp4", 60.0, 25.0, 720, 576, True)
TOOLS = AiTools("rife.exe", "C:/t/rife-v4.6", "sr.exe", "C:/t/models")
FULL_PLAN = RestorationPlan(
    deinterlace=True, parity="tff", denoise=DenoiseParams(3.0, 2.0, 4.0), wb_gains=(1.05, 0.95, 1.0),
    levels=(0.06, 0.94), curve=((0.0, 0.0), (0.5, 0.52), (1.0, 1.0)), vibrance=0.2, cas=0.5, scdet_threshold=12.0, sr_blend=0.7,
    notes=())
FORBIDDEN = ("minterpolate", "mpdecimate", "unsharp", "tblend", "framerate=")


def _vf(args: tuple[str, ...]) -> str:
    return args[args.index("-vf") + 1]


def test_master_is_single_ffmpeg_pass_in_pro_order():
    plan = build_render_plan("ffmpeg", SRC, "C:/v/o.mp4", RenderOptions(trim_start=5, trim_end=15), FULL_PLAN,
                             ProSettings(preset="master"), "C:/w", TOOLS)
    assert len(plan.steps) == 1 and not plan.uses_rife and plan.output_fps == 25.0
    args = plan.steps[0].args
    vf = _vf(args)
    order = ["bwdif=mode=send_frame:parity=tff", "maskedmerge", "colorchannelmixer", "colorlevels=rimin=0.06",
             "curves=master=",
             "vibrance=", "scale=1440:1080:flags=lanczos", "cas=strength=0.5", "format=yuv420p"]
    positions = [vf.rindex(token) for token in order]  # dernier format=yuv420p = sortie finale
    assert positions == sorted(positions)
    assert not any(bad in vf for bad in FORBIDDEN)
    assert args[args.index("-crf") + 1] == "16" and args[args.index("-preset") + 1] == "slow"
    assert args[args.index("-pix_fmt") + 1] == "yuv420p" and "bt709" in args
    assert args[args.index("-ss") + 1] == "5.000" and args[args.index("-t") + 1] == "10.000"


def test_denoise_graph_touches_luma_only_in_shadows():
    vf = _vf(build_render_plan("ffmpeg", SRC, "o.mp4", RenderOptions(), FULL_PLAN, ProSettings(), "w").steps[0].args)
    assert "hqdn3d=0.01:2:3:4" in vf  # 0 vaudrait « défaut = 4 » (flou spatial fort) dans hqdn3d
    assert "lutyuv=y='clip((130-val)*255/40,0,255)':u=255:v=255" in vf


def test_minimal_plan_skips_unneeded_filters():
    clean = replace(FULL_PLAN, deinterlace=False, denoise=None, wb_gains=None, levels=None, curve=None, vibrance=0.0)
    vf = _vf(build_render_plan("ffmpeg", SRC, "o.mp4", RenderOptions(), clean, ProSettings(), "w").steps[0].args)
    assert not any(name in vf for name in ("bwdif", "hqdn3d", "colorchannelmixer", "colorlevels", "curves", "vibrance"))
    assert "cas=" in vf and "lanczos" in vf


def test_fluid_preset_uses_rife_with_scene_protection():
    plan = build_render_plan("ffmpeg", SRC, "o.mp4", RenderOptions(trim_end=10), FULL_PLAN,
                             ProSettings(preset="fluid", target_fps=60), "C:/w", TOOLS)
    assert [s.kind for s in plan.steps] == ["ffmpeg", "external", "python", "ffmpeg"]
    extract, rife, repair, assemble = plan.steps
    assert "scdet=threshold=12" in _vf(extract.args) and "metadata=mode=print:key=lavfi.scd.time" in _vf(extract.args)
    assert N_OUT in rife.args and rife.count_ratio == pytest.approx(60 / 25)
    assert rife.args[rife.args.index("-m") + 1] == "C:/t/rife-v4.6"
    assert repair.action == "scene_repair"
    assert assemble.args[assemble.args.index("-framerate") + 1] == "60"
    assert repair.cleanup_dirs == (rife.args[rife.args.index("-i") + 1],)  # images source libérées au plus tôt
    assert "cas=" in _vf(assemble.args) and "scale=1440:1080" in _vf(assemble.args)
    assert plan.uses_rife and plan.output_fps == 60.0


def test_extreme_preset_chains_sr_blend_then_rife():
    plan = build_render_plan("ffmpeg", SRC, "o.mp4", RenderOptions(trim_end=10), FULL_PLAN,
                             ProSettings(preset="extreme", sr_model="realesrgan-x4plus"), "C:/w", TOOLS)
    labels = [s.label for s in plan.steps]
    assert len(plan.steps) == 6 and plan.uses_sr and plan.uses_rife
    sr, mix = plan.steps[1], plan.steps[2]
    assert sr.args[sr.args.index("-s") + 1] == "4" and sr.args[sr.args.index("-n") + 1] == "realesrgan-x4plus"
    graph = mix.args[mix.args.index("-filter_complex") + 1]
    assert "blend=all_mode=normal:all_opacity=0.7" in graph
    assert "scale=1440:1080" not in _vf(plan.steps[-1].args)  # déjà à la taille finale après fusion
    assert "Fusion" in labels[2]
    assert set(mix.cleanup_dirs) == {sr.args[sr.args.index("-o") + 1], sr.args[sr.args.index("-i") + 1]}


def test_slowmo_doubles_rife_ratio_and_audio_tempo():
    plan = build_render_plan("ffmpeg", SRC, "o.mp4", RenderOptions(trim_end=10), FULL_PLAN,
                             ProSettings(preset="fluid", target_fps=120, slowmo=True), "w", TOOLS)
    assert plan.steps[1].count_ratio == pytest.approx(120 * 2 / 25)
    assert "atempo=0.5" in plan.steps[-1].args and plan.output_duration_s == pytest.approx(20.0)


def test_missing_ai_tools_fall_back_to_single_pass():
    plan = build_render_plan("ffmpeg", SRC, "o.mp4", RenderOptions(), FULL_PLAN, ProSettings(preset="extreme"),
                             "w", AiTools())
    assert len(plan.steps) == 1 and not plan.uses_rife and not plan.uses_sr


def test_empty_trim_and_helpers():
    with pytest.raises(ValueError):
        build_render_plan("ffmpeg", SRC, "o.mp4", RenderOptions(trim_start=70), FULL_PLAN, ProSettings(), "w")
    assert trimmed_duration(RenderOptions(trim_start=10), 60) == 50
    assert default_output_name("C:/v/vol.mp4", ProSettings(preset="fluid", target_fps=120, slowmo=True)).endswith(
        "vol_pro_120fps_ralenti.mp4")
    opts = RenderOptions(trim_end=10)
    assert estimate_temp_bytes(SRC, opts, ProSettings(preset="master"), TOOLS) == 0
    fluid = estimate_temp_bytes(SRC, opts, ProSettings(preset="fluid"), TOOLS)
    assert 0 < fluid < estimate_temp_bytes(SRC, opts, ProSettings(preset="extreme"), TOOLS)


# ----------------------------------------------------------------------------- coupures
def test_rife_mapping_matches_reference_loop():
    default = rife_mapping(3, 6)  # mode 2x par défaut : originaux aux indices pairs
    assert [(s.source, s.t) for s in default] == [(0, 0.0), (0, 0.5), (1, 0.0), (1, 0.5), (1, 1.0), (1, 1.0)]
    upsampled = rife_mapping(25, 60)
    assert len(upsampled) == 60 and upsampled[0].t == 0.0
    assert all(0 <= s.source <= 23 and 0.0 <= s.t <= 1.0 for s in upsampled)


def test_parse_scene_cuts_from_scdet_metadata():
    text = ("frame:10   pts:10      pts_time:0.4\nlavfi.scd.time=0.4\n"
            "frame:57   pts:57      pts_time:2.28\nlavfi.scd.time=2.28\n")
    assert parse_scene_cuts(text) == {10, 57}
    assert parse_scene_cuts("") == frozenset()


def test_plan_repairs_never_blends_across_a_cut():
    samples = rife_mapping(20, 50)
    decisions = {d.output_index: d.source_index for d in plan_repairs(samples, frozenset({10}))}
    for index, sample in enumerate(samples):
        if sample.source == 9 and 0 < sample.t < 1:  # intervalle 9 → 10 = coupure
            assert decisions[index] == (9 if sample.t < 0.5 else 10)
        if sample.t == 0.0:
            assert decisions[index] == sample.source  # originaux recopiés à l'identique


def test_repair_scene_cuts_on_files(tmp_path):
    frames_in, frames_out = tmp_path / "in", tmp_path / "out"
    frames_in.mkdir()
    frames_out.mkdir()
    for i in range(4):
        (frames_in / f"{i + 1:08d}.png").write_bytes(f"src{i}".encode())
    for i in range(8):
        (frames_out / f"{i + 1:08d}.png").write_bytes(b"generated")
    scenes = tmp_path / "scenes.txt"
    scenes.write_text("frame:2 pts:2 pts_time:0.08\nlavfi.scd.time=0.08\n", encoding="utf-8")
    dropped = repair_scene_cuts(str(frames_in), str(frames_out), str(scenes))
    contents = [(frames_out / f"{i + 1:08d}.png").read_bytes() for i in range(8)]
    assert dropped == 1
    assert contents[2] == b"src1" and contents[3] == b"src2"  # 1→2 (coupure) : pas d'image mélangée
    assert contents[0] == b"src0" and contents[1] == b"generated"


def test_runtime_frame_count_resolution(tmp_path):
    from fpv_studio.core.ffmpeg_pipeline import RenderStep

    for i in range(10):
        (tmp_path / f"{i + 1:08d}.png").write_bytes(b"x")
    step = RenderStep("RIFE", "external", ("rife", "-n", N_OUT), 1.0, count_dir=str(tmp_path), count_ratio=2.4)
    assert resolve_target(step) == 24 and resolve_args(step, 24) == ("rife", "-n", "24")
    empty = RenderStep("RIFE", "external", ("rife",), 1.0, count_dir=str(tmp_path / "vide"))
    with pytest.raises(RuntimeError):
        resolve_target(empty)


def test_ntsc_target_snaps_to_exact_multiple():
    ntsc = 30000 / 1001
    assert effective_target_fps(ntsc, 60) == pytest.approx(2 * ntsc)  # 59,94 : 1 image sur 2 reste originale
    assert effective_target_fps(ntsc, 120) == pytest.approx(4 * ntsc)
    assert effective_target_fps(25.0, 60) == 60.0 and effective_target_fps(50.0, 120) == 120.0
    assert rate(ntsc) == "30000/1001" and rate(2 * ntsc) == "60000/1001" and rate(25.0) == "25"
    plan = build_render_plan("ffmpeg", replace(SRC, fps=ntsc, height=480), "o.mp4", RenderOptions(trim_end=10),
                             FULL_PLAN, ProSettings(preset="fluid", target_fps=60), "w", TOOLS)
    assert plan.steps[1].count_ratio == pytest.approx(2.0)
    assert plan.steps[-1].args[plan.steps[-1].args.index("-framerate") + 1] == "60000/1001"


def test_bt601_forced_only_for_sd_sources():
    assert "in_color_matrix=bt601" in hd_scale_filter(1440, 1080, from_rgb=False, sd_source=True)
    assert "in_color_matrix" not in hd_scale_filter(1920, 1080, from_rgb=False, sd_source=False)
    hd = replace(SRC, width=1920, height=1080)
    vf = _vf(build_render_plan("ffmpeg", hd, "o.mp4", RenderOptions(), FULL_PLAN, ProSettings(aspect="16:9"),
                               "w").steps[0].args)
    assert "bt601" not in vf

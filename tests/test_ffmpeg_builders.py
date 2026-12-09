"""Tests des constructeurs de commandes FFmpeg, des parseurs et des filtres live."""

from __future__ import annotations

import numpy as np
import pytest

from fpv_studio.core.aspect import hd_size, sample_aspect
from fpv_studio.core.devices import parse_dshow_listing
from fpv_studio.core.dvr_command import RecordSpec, build_record_command
from fpv_studio.core.ffmpeg_locator import parse_encoder_names, parse_filter_names
from fpv_studio.core.ffmpeg_pipeline import (
    RenderOptions,
    build_render_plan,
    default_output_name,
    motion_filters,
    trimmed_duration,
)
from fpv_studio.core.ffmpeg_progress import ProgressParser, estimate_eta, format_duration
from fpv_studio.core.frame_ops import FilterConfig, FrameProcessor
from fpv_studio.core.media_probe import MediaInfo, parse_ffprobe_json, parse_rate

SRC = MediaInfo("C:/v/vol.mp4", 60.0, 50.0, 720, 576, True)


def test_aspect_helpers():
    assert str(sample_aspect("4:3", 720, 576)) == "16/15"
    assert hd_size("4:3", 720, 576) == (1440, 1080)
    assert hd_size("16:9", 720, 576) == (1920, 1080)


def test_record_command_native_with_audio_and_fragmented_mp4():
    cmd = build_record_command(RecordSpec("ffmpeg", "out.mp4", 720, 576, 50, audio_device="USB Audio"))
    assert cmd[cmd.index("-s") + 1] == "720x576"
    assert "audio=USB Audio" in cmd and "-shortest" in cmd
    assert "setsar=16/15" in cmd
    assert "+frag_keyframe+empty_moov+default_base_moof" in cmd
    assert cmd[-1] == "out.mp4"


def test_record_command_upscale_nvenc_mkv():
    cmd = build_record_command(RecordSpec("ffmpeg", "o.mkv", 720, 576, 60, container="mkv", resolution="1080p",
                                          encoder="h264_nvenc"))
    assert "scale=1440:1080:flags=bicubic,setsar=1" in cmd
    assert "h264_nvenc" in cmd and "-movflags" not in cmd and "-shortest" not in cmd


def test_trimmed_duration():
    assert trimmed_duration(RenderOptions(trim_start=10, trim_end=20), 60) == 10
    assert trimmed_duration(RenderOptions(trim_start=10), 60) == 50


def test_motion_filters_slowmo_order():
    chain = motion_filters(RenderOptions(slowmo=True, target_fps=120))
    assert chain[0] == "mpdecimate" and chain[1] == "setpts=2.0*PTS"
    assert chain[2].startswith("minterpolate=fps=120:")


def test_minterpolate_plan_single_pass():
    plan = build_render_plan("ffmpeg", SRC, "C:/v/out.mp4", RenderOptions(trim_start=5, trim_end=15), "C:/tmp/w")
    assert len(plan.steps) == 1
    args = plan.steps[0].args
    vf = args[args.index("-vf") + 1]
    assert vf.index("bwdif") < vf.index("hqdn3d") < vf.index("minterpolate") < vf.index("scale=1440:1080")
    assert args[args.index("-ss") + 1] == "5.000" and args[args.index("-t") + 1] == "10.000"
    assert "0:a:0?" in args and plan.output_duration_s == pytest.approx(10.0)


def test_stabilize_adds_detect_pass_and_slowmo_doubles_duration():
    plan = build_render_plan("ffmpeg", SRC, "o.mp4", RenderOptions(stabilize=True, slowmo=True), "w")
    assert [s.label.startswith("Analyse") for s in plan.steps] == [True, False]
    assert "vidstabtransform" in " ".join(plan.steps[1].args)
    assert "atempo=0.5" in plan.steps[1].args
    assert plan.output_duration_s == pytest.approx(120.0)


def test_rife_plan_three_steps():
    opts = RenderOptions(interp_backend="rife", target_fps=60, trim_end=10)
    plan = build_render_plan("ffmpeg", SRC, "o.mp4", opts, "w", "rife.exe", "rife-v4.6")
    assert [s.kind for s in plan.steps] == ["ffmpeg", "external", "ffmpeg"]
    assert plan.steps[1].progress_total == 600


def test_empty_trim_raises():
    with pytest.raises(ValueError):
        build_render_plan("ffmpeg", SRC, "o.mp4", RenderOptions(trim_start=70), "w")


def test_default_output_name():
    assert default_output_name("C:/v/vol.mp4", RenderOptions(slowmo=True)).endswith("vol_studio_60fps_1080p_ralenti.mp4")


def test_progress_parser_and_eta():
    parser = ProgressParser()
    assert parser.feed("out_time_us=5000000") is None
    parser.feed("speed=0.5x")
    update = parser.feed("progress=continue")
    assert update.out_time_s == 5.0 and update.speed == 0.5 and not update.done
    assert parser.feed("progress=end").done
    assert estimate_eta(10, 0.25) == pytest.approx(30)
    assert format_duration(3725) == "1:02:05" and format_duration(None) == "--:--"


def test_parse_dshow_listing_new_and_old_formats():
    new = ('[dshow @ 0] "USB2.0 PC CAMERA" (video)\n[dshow @ 0]   Alternative name "@device_pnp_x"\n'
           '[dshow @ 0] "Micro (USB Audio)" (audio)\n')
    old = ('[dshow @ 0] DirectShow video devices\n[dshow @ 0]  "AV TO USB2.0"\n'
           '[dshow @ 0] DirectShow audio devices\n[dshow @ 0]  "Digital Audio"\n')
    assert parse_dshow_listing(new) == (("USB2.0 PC CAMERA",), ("Micro (USB Audio)",))
    assert parse_dshow_listing(old) == (("AV TO USB2.0",), ("Digital Audio",))


def test_parse_ffmpeg_capabilities():
    filters = " TSC minterpolate      V->V       Motion interpolation.\n ... nlmeans  V->V  Non-local means\n"
    encoders = " V....D libx264              libx264 H.264\n V....D h264_nvenc   NVIDIA\n"
    assert {"minterpolate", "nlmeans"} <= parse_filter_names(filters)
    assert parse_encoder_names(encoders) == {"libx264", "h264_nvenc"}


def test_parse_ffprobe_json():
    payload = ('{"streams":[{"codec_type":"video","avg_frame_rate":"50/1","width":720,"height":576},'
               '{"codec_type":"audio"}],"format":{"duration":"12.5"}}')
    info = parse_ffprobe_json("x.mp4", payload)
    assert info == MediaInfo("x.mp4", 12.5, 50.0, 720, 576, True)
    assert parse_rate("30000/1001") == pytest.approx(29.97, abs=0.01)


def test_frame_processor_passthrough_and_filters():
    frame = np.random.default_rng(1).integers(0, 256, (576, 720, 3), dtype=np.uint8)
    processor = FrameProcessor()
    assert processor.process(frame, FilterConfig()) is frame
    cfg = FilterConfig(deinterlace=True, sharpen=True, clahe=True, denoise=True)
    out = processor.process(frame, cfg)
    assert out.shape == frame.shape and out.dtype == np.uint8 and out is not frame
    bob = processor.process(frame, FilterConfig(deinterlace=True, deinterlace_mode="bob"))
    assert bob.shape == frame.shape

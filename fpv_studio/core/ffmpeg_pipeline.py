"""Pipeline Studio post-vol : construction des passes FFmpeg (et RIFE optionnel).

Ordre des filtres (choisi pour la qualité ET la vitesse) :
  trim → désentrelacement (bwdif) → débruitage (hqdn3d/nlmeans) → stabilisation (vidstab)
  → suppression des doublons (mpdecimate) → ralenti (setpts) → interpolation (minterpolate)
  → upscale Lanczos 1080p → netteté (unsharp) → yuv420p
L'interpolation est faite AVANT l'upscale : 4x moins de pixels à estimer.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .aspect import hd_size
from .media_probe import MediaInfo

TRF_FILE = "transforms.trf"

DENOISE_PRESETS: dict[str, dict[str, str]] = {
    "hqdn3d": {"light": "hqdn3d=2:1.5:3:2.25", "medium": "hqdn3d=4:3:6:4.5", "strong": "hqdn3d=7:5:10:7.5"},
    "nlmeans": {"light": "nlmeans=s=1.5:p=7:r=9", "medium": "nlmeans=s=3:p=7:r=11", "strong": "nlmeans=s=5:p=7:r=15"},
}

INTERP_PRESETS: dict[str, str] = {
    "fast": "mi_mode=blend",
    "balanced": "mi_mode=mci:mc_mode=obmc:me_mode=bidir:me=epzs:search_param=32:vsbmc=0",
    "quality": "mi_mode=mci:mc_mode=aobmc:me_mode=bidir:me=epzs:search_param=64:vsbmc=1",
}


@dataclass(frozen=True)
class RenderOptions:
    trim_start: float = 0.0
    trim_end: float | None = None
    deinterlace: bool = True
    denoise: str = "hqdn3d"  # none | hqdn3d | nlmeans
    denoise_strength: str = "medium"  # light | medium | strong
    sharpen: bool = True
    stabilize: bool = False
    upscale_1080p: bool = True
    aspect: str = "4:3"
    interpolate: bool = True
    interp_backend: str = "minterpolate"  # minterpolate | rife
    interp_quality: str = "balanced"  # fast | balanced | quality
    target_fps: int = 60
    scene_threshold: float = 8.0
    dedup: bool = True
    slowmo: bool = False
    encoder: str = "libx264"
    crf: int = 18
    preset: str = "medium"
    keep_audio: bool = True


@dataclass(frozen=True)
class RenderStep:
    label: str
    kind: str  # "ffmpeg" | "external"
    args: tuple[str, ...]
    weight: float
    expected_duration_s: float = 0.0
    cwd: str | None = None
    progress_dir: str | None = None
    progress_total: int = 0


@dataclass(frozen=True)
class RenderPlan:
    steps: tuple[RenderStep, ...]
    output: str
    work_dir: str
    output_duration_s: float


# --------------------------------------------------------------------------- briques


def trimmed_duration(opts: RenderOptions, src_duration: float) -> float:
    end = opts.trim_end if opts.trim_end and opts.trim_end > opts.trim_start else src_duration
    return max(0.0, min(end, src_duration) - max(0.0, opts.trim_start))


def speed_factor(opts: RenderOptions) -> float:
    return 2.0 if opts.slowmo else 1.0


def input_args(src: str, opts: RenderOptions, duration: float) -> list[str]:
    args: list[str] = []
    if opts.trim_start > 0:
        args += ["-ss", f"{opts.trim_start:.3f}"]
    args += ["-t", f"{duration:.3f}", "-i", src]
    return args


def pre_filters(opts: RenderOptions) -> list[str]:
    chain: list[str] = []
    if opts.deinterlace:
        chain.append("bwdif=mode=send_frame:parity=auto:deint=all")
    if opts.denoise in DENOISE_PRESETS:
        chain.append(DENOISE_PRESETS[opts.denoise].get(opts.denoise_strength, DENOISE_PRESETS[opts.denoise]["medium"]))
    return chain


def stabilize_detect_filter() -> str:
    return f"vidstabdetect=shakiness=6:accuracy=15:result={TRF_FILE}"


def stabilize_transform_filter() -> str:
    return f"vidstabtransform=input={TRF_FILE}:smoothing=15:optzoom=1:interpol=bicubic"


def motion_filters(opts: RenderOptions) -> list[str]:
    chain: list[str] = []
    if opts.interpolate and opts.dedup:
        chain.append("mpdecimate")  # retire les images dupliquées par l'acquisition
    if opts.slowmo:
        chain.append("setpts=2.0*PTS")
    if opts.interpolate:
        preset = INTERP_PRESETS.get(opts.interp_quality, INTERP_PRESETS["balanced"])
        chain.append(f"minterpolate=fps={opts.target_fps}:{preset}:scd=fdiff:scd_threshold={opts.scene_threshold:g}")
    return chain


def finish_filters(opts: RenderOptions, src: MediaInfo) -> list[str]:
    chain: list[str] = []
    if opts.upscale_1080p:
        width, height = hd_size(opts.aspect, src.width, src.height)
        chain.append(f"scale={width}:{height}:flags=lanczos,setsar=1")
        sharpen = "unsharp=7:7:0.9:7:7:0.0"
    else:
        if opts.aspect in ("4:3", "16:9"):
            chain.append(f"setdar={opts.aspect.replace(':', '/')}")
        sharpen = "unsharp=5:5:0.7:5:5:0.0"
    if opts.sharpen:
        chain.append(sharpen)
    chain.append("format=yuv420p")
    return chain


def encoder_args(opts: RenderOptions, output: str) -> list[str]:
    crf = str(opts.crf)
    if opts.encoder == "h264_nvenc":
        args = ["-c:v", "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", str(opts.crf + 1), "-b:v", "0"]
    elif opts.encoder == "hevc_nvenc":
        args = ["-c:v", "hevc_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", str(opts.crf + 2), "-b:v", "0",
                "-tag:v", "hvc1"]
    elif opts.encoder == "h264_qsv":
        args = ["-c:v", "h264_qsv", "-global_quality", str(opts.crf + 2)]
    elif opts.encoder == "h264_amf":
        args = ["-c:v", "h264_amf", "-rc", "cqp", "-qp_i", crf, "-qp_p", str(opts.crf + 2)]
    else:
        args = ["-c:v", "libx264", "-preset", opts.preset, "-crf", crf]
    if output.lower().endswith(".mp4"):
        args += ["-movflags", "+faststart"]
    return args


def audio_args(opts: RenderOptions, has_audio: bool, input_index: int = 0) -> list[str]:
    if not (opts.keep_audio and has_audio):
        return ["-an"]
    args = ["-map", f"{input_index}:a:0?", "-c:a", "aac", "-b:a", "192k"]
    return args + (["-af", "atempo=0.5"] if opts.slowmo else [])


def progress_args() -> list[str]:
    return ["-progress", "pipe:1", "-nostats", "-loglevel", "error"]


def _join(chain: list[str]) -> str:
    return ",".join(chain) if chain else "null"


# --------------------------------------------------------------------------- plans


def _stabilize_step(ffmpeg: str, src: MediaInfo, opts: RenderOptions, duration: float, work_dir: str) -> RenderStep:
    vf = _join([*pre_filters(opts), stabilize_detect_filter()])
    args = [ffmpeg, "-hide_banner", "-y", *input_args(src.path, opts, duration), "-vf", vf, "-an",
            "-f", "null", "-", *progress_args()]
    return RenderStep("Analyse de stabilisation (passe 1)", "ffmpeg", tuple(args), 0.35, duration, cwd=work_dir)


def _minterpolate_plan(ffmpeg: str, src: MediaInfo, dst: str, opts: RenderOptions, work_dir: str) -> RenderPlan:
    duration = trimmed_duration(opts, src.duration_s)
    out_duration = duration * speed_factor(opts)
    steps: list[RenderStep] = []
    chain = pre_filters(opts)
    if opts.stabilize:
        steps.append(_stabilize_step(ffmpeg, src, opts, duration, work_dir))
        chain = [*chain, stabilize_transform_filter()]
    chain = [*chain, *motion_filters(opts), *finish_filters(opts, src)]
    args = [ffmpeg, "-hide_banner", "-y", *input_args(src.path, opts, duration), "-map", "0:v:0",
            "-vf", _join(chain), *audio_args(opts, src.has_audio), *encoder_args(opts, dst), *progress_args(), dst]
    label = "Rendu (interpolation + restauration)" if opts.interpolate else "Rendu (restauration)"
    steps.append(RenderStep(label, "ffmpeg", tuple(args), 1.0, out_duration, cwd=work_dir))
    return RenderPlan(tuple(steps), dst, work_dir, out_duration)


def _rife_plan(
    ffmpeg: str, src: MediaInfo, dst: str, opts: RenderOptions, work_dir: str, rife_exe: str, rife_model: str
) -> RenderPlan:
    duration = trimmed_duration(opts, src.duration_s)
    out_duration = duration * speed_factor(opts)
    fps = src.fps or 25.0
    frames_in, frames_out = Path(work_dir, "frames_in"), Path(work_dir, "frames_out")
    expected_in = max(2, round(duration * fps))
    expected_out = max(2, round(expected_in * opts.target_fps * speed_factor(opts) / fps))
    steps: list[RenderStep] = []
    chain = pre_filters(opts)
    if opts.stabilize:
        steps.append(_stabilize_step(ffmpeg, src, opts, duration, work_dir))
        chain = [*chain, stabilize_transform_filter()]
    extract = [ffmpeg, "-hide_banner", "-y", *input_args(src.path, opts, duration), "-map", "0:v:0",
               "-vf", _join([*chain, f"fps={fps:g}"]), "-an", *progress_args(), str(frames_in / "%08d.png")]
    steps.append(RenderStep("Extraction des images", "ffmpeg", tuple(extract), 0.15, duration, cwd=work_dir))
    rife = [rife_exe, "-i", str(frames_in), "-o", str(frames_out), "-n", str(expected_out), "-m", rife_model,
            "-f", "%08d.png"]
    steps.append(RenderStep("Génération de frames RIFE (GPU)", "external", tuple(rife), 0.6, cwd=work_dir,
                            progress_dir=str(frames_out), progress_total=expected_out))
    assemble = [ffmpeg, "-hide_banner", "-y", "-framerate", str(opts.target_fps), "-i", str(frames_out / "%08d.png")]
    if opts.keep_audio and src.has_audio:
        assemble += input_args(src.path, opts, duration)
    assemble += ["-map", "0:v:0", "-vf", _join(finish_filters(opts, src)), *audio_args(opts, src.has_audio, 1),
                 *encoder_args(opts, dst), "-shortest", *progress_args(), dst]
    steps.append(RenderStep("Assemblage final", "ffmpeg", tuple(assemble), 0.25, out_duration, cwd=work_dir))
    return RenderPlan(tuple(steps), dst, work_dir, out_duration)


def build_render_plan(
    ffmpeg: str,
    src: MediaInfo,
    dst: str,
    opts: RenderOptions,
    work_dir: str,
    rife_exe: str | None = None,
    rife_model: str | None = None,
) -> RenderPlan:
    if trimmed_duration(opts, src.duration_s) <= 0:
        raise ValueError("La découpe sélectionnée est vide (début ≥ fin).")
    use_rife = opts.interpolate and opts.interp_backend == "rife" and rife_exe and rife_model
    if use_rife:
        return _rife_plan(ffmpeg, src, dst, opts, work_dir, str(rife_exe), str(rife_model))
    return _minterpolate_plan(ffmpeg, src, dst, opts, work_dir)


def default_output_name(src_path: str, opts: RenderOptions) -> str:
    src = Path(src_path)
    tags = []
    if opts.interpolate:
        tags.append(f"{opts.target_fps}fps")
    if opts.upscale_1080p:
        tags.append("1080p")
    if opts.slowmo:
        tags.append("ralenti")
    suffix = "_".join(tags) or "restaure"
    return str(src.with_name(f"{src.stem}_studio_{suffix}.mp4"))

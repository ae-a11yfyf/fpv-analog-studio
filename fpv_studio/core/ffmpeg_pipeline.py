"""Pipeline Studio « Master Pro » : FFmpeg + RIFE + Real-ESRGAN, dosé par l'analyse.

Chaîne d'image (chaque maillon n'existe que si le plan de restauration le justifie) :
  trim → bwdif (si entrelacé) → débruitage temporel chroma + basses lumières (masqué)
  → balance des blancs → courbe tonale → vibrance sélective
  → [Real-ESRGAN ×2/×4 mélangé à Lanczos] → [RIFE + protection des coupures scdet]
  → Lanczos 1080p (BT.709) → CAS → x264 CRF 16 preset slow yuv420p

Plus aucun filtre destructeur : ni minterpolate (ghosting), ni mpdecimate, ni unsharp (halos).
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from .aspect import hd_size
from .media_probe import MediaInfo
from .restoration_plan import SR_MODELS, DenoiseParams, ProSettings, RestorationPlan

SCENES_FILE = "scenes.txt"
# hqdn3d interprète 0 comme « non défini » et applique alors 4.0 (flou spatial fort) :
# une valeur infime désactive réellement le lissage spatial de la luminance.
LUMA_SPATIAL_OFF = "0.01"
N_OUT = "{N_OUT}"  # remplacé à l'exécution : nb d'images réellement extraites × ratio
PNG_BYTES_PER_PIXEL = 1.6  # estimation moyenne d'un PNG 8 bits de vidéo naturelle


@dataclass(frozen=True)
class RenderOptions:
    trim_start: float = 0.0
    trim_end: float | None = None
    encoder: str = "libx264"
    crf: int = 16
    preset: str = "slow"
    keep_audio: bool = True


@dataclass(frozen=True)
class AiTools:
    rife_exe: str | None = None
    rife_model: str | None = None
    sr_exe: str | None = None
    sr_models: str | None = None

    @property
    def has_rife(self) -> bool:
        return bool(self.rife_exe and self.rife_model)

    @property
    def has_sr(self) -> bool:
        return bool(self.sr_exe and self.sr_models)


@dataclass(frozen=True)
class RenderStep:
    label: str
    kind: str  # "ffmpeg" | "external" | "python"
    args: tuple[str, ...]
    weight: float
    expected_duration_s: float = 0.0
    cwd: str | None = None
    progress_dir: str | None = None
    count_dir: str | None = None   # dossier dont le nb d'images × ratio donne N_OUT / la cible
    count_ratio: float = 1.0
    action: str | None = None      # étape Python (ex. "scene_repair")
    cleanup_dirs: tuple[str, ...] = ()  # images intermédiaires supprimées dès que l'étape a réussi


@dataclass(frozen=True)
class RenderPlan:
    steps: tuple[RenderStep, ...]
    output: str
    work_dir: str
    output_duration_s: float
    output_fps: float
    uses_rife: bool
    uses_sr: bool


# --------------------------------------------------------------------------- filtres


def trimmed_duration(opts: RenderOptions, src_duration: float) -> float:
    end = opts.trim_end if opts.trim_end and opts.trim_end > opts.trim_start else src_duration
    return max(0.0, min(end, src_duration) - max(0.0, opts.trim_start))


def input_args(src: str, opts: RenderOptions, duration: float) -> list[str]:
    seek = ["-ss", f"{opts.trim_start:.3f}"] if opts.trim_start > 0 else []
    return [*seek, "-t", f"{duration:.3f}", "-i", src]


def deinterlace_filter(plan: RestorationPlan) -> list[str]:
    return [f"bwdif=mode=send_frame:parity={plan.parity}:deint=all"] if plan.deinterlace else []


def denoise_graph(params: DenoiseParams) -> str:
    """hqdn3d temporel : chroma partout, luminance UNIQUEMENT dans les basses lumières (maskedmerge)."""
    span = params.shadow_none - params.shadow_full
    mask = f"lutyuv=y='clip(({params.shadow_none}-val)*255/{span},0,255)':u=255:v=255"
    return ("format=yuv420p,split=3[dn_base][dn_src][dn_mask];"
            f"[dn_src]hqdn3d={LUMA_SPATIAL_OFF}:{params.chroma_spatial:g}:{params.luma_temporal:g}:{params.chroma_temporal:g}[dn_clean];"
            f"[dn_mask]{mask}[dn_m];"
            "[dn_base][dn_clean][dn_m]maskedmerge")


def grade_filters(plan: RestorationPlan) -> list[str]:
    chain: list[str] = []
    if plan.wb_gains:
        red, green, blue = plan.wb_gains
        chain.append(f"colorchannelmixer=rr={red:g}:gg={green:g}:bb={blue:g}")
    if plan.levels:
        black, white = plan.levels
        chain.append(f"colorlevels=rimin={black:g}:gimin={black:g}:bimin={black:g}"
                     f":rimax={white:g}:gimax={white:g}:bimax={white:g}")
    if plan.curve:
        points = " ".join(f"{x:g}/{y:g}" for x, y in plan.curve)
        chain.append(f"curves=master='{points}'")
    if plan.vibrance >= 0.02:
        chain.append(f"vibrance=intensity={plan.vibrance:g}:rbal=1:gbal=0.5:bbal=1")
    return chain


def restore_filters(plan: RestorationPlan) -> list[str]:
    """Maillons appliqués à la résolution native (moins coûteux, avant toute IA)."""
    chain = deinterlace_filter(plan)
    if plan.denoise:
        chain.append(denoise_graph(plan.denoise))
    return [*chain, *grade_filters(plan)]


def rate(fps: float) -> str:
    """Cadence exacte pour FFmpeg (29,97 → 30000/1001) : aucune dérive d'arrondi."""
    return str(Fraction(fps).limit_denominator(1001))


def effective_target_fps(src_fps: float, target: int) -> float:
    """Aligne la cible sur un multiple exact de la source si elle en est à moins de 1 %
    (29,97 → 59,94 au lieu de 60) : une image sur N reste un original intact, sans dérive
    de phase qui rendrait chaque image interpolée."""
    if src_fps <= 0:
        return float(target)
    ratio = target / src_fps
    nearest = round(ratio)
    return src_fps * nearest if nearest >= 1 and abs(ratio - nearest) / ratio < 0.01 else float(target)


def hd_scale_filter(width: int, height: int, from_rgb: bool, sd_source: bool = True) -> str:
    if from_rgb:
        matrix = "out_color_matrix=bt709:out_range=tv"
    elif sd_source:  # analogique / SD non étiqueté : BT.601 → BT.709
        matrix = "in_color_matrix=bt601:out_color_matrix=bt709"
    else:  # source HD : matrice d'entrée lue dans les métadonnées
        matrix = "out_color_matrix=bt709"
    return f"scale={width}:{height}:flags=lanczos+accurate_rnd+full_chroma_int:{matrix},setsar=1"


def finish_filters(plan: RestorationPlan, scale: str | None) -> list[str]:
    chain = [scale] if scale else ["scale=out_color_matrix=bt709:out_range=tv"]
    return [*chain, f"cas=strength={plan.cas:g}", "format=yuv420p"]


def encoder_args(opts: RenderOptions, output: str) -> list[str]:
    if opts.encoder == "h264_nvenc":
        args = ["-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "vbr", "-cq", str(opts.crf), "-b:v", "0"]
    elif opts.encoder == "hevc_nvenc":
        args = ["-c:v", "hevc_nvenc", "-preset", "p7", "-rc", "vbr", "-cq", str(opts.crf), "-b:v", "0", "-tag:v", "hvc1"]
    else:
        args = ["-c:v", "libx264", "-preset", opts.preset, "-crf", str(opts.crf)]
    args += ["-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
             "-color_range", "tv"]
    return args + (["-movflags", "+faststart"] if output.lower().endswith(".mp4") else [])


def audio_args(opts: RenderOptions, has_audio: bool, slowmo: bool, input_index: int = 0) -> list[str]:
    if not (opts.keep_audio and has_audio):
        return ["-an"]
    args = ["-map", f"{input_index}:a:0?", "-c:a", "aac", "-b:a", "192k"]
    return args + (["-af", "atempo=0.5"] if slowmo else [])


def progress_args() -> list[str]:
    return ["-progress", "pipe:1", "-nostats", "-loglevel", "error"]


def _join(chain: list[str]) -> str:
    return ",".join(chain) if chain else "null"


# --------------------------------------------------------------------------- plans


def _ffmpeg_only_plan(ffmpeg: str, src: MediaInfo, dst: str, opts: RenderOptions, plan: RestorationPlan,
                      settings: ProSettings, work_dir: str) -> RenderPlan:
    duration = trimmed_duration(opts, src.duration_s)
    width, height = hd_size(settings.aspect, src.width, src.height)
    scale = hd_scale_filter(width, height, from_rgb=False, sd_source=src.height <= 576)
    chain = [*restore_filters(plan), *finish_filters(plan, scale)]
    args = [ffmpeg, "-hide_banner", "-y", *input_args(src.path, opts, duration), "-map", "0:v:0",
            "-vf", _join(chain), *audio_args(opts, src.has_audio, False), *encoder_args(opts, dst),
            *progress_args(), dst]
    step = RenderStep("Master Pro : restauration + étalonnage + 1080p", "ffmpeg", tuple(args), 1.0, duration,
                      cwd=work_dir)
    return RenderPlan((step,), dst, work_dir, duration, src.fps, False, False)


def _frames_plan(ffmpeg: str, src: MediaInfo, dst: str, opts: RenderOptions, plan: RestorationPlan,
                 settings: ProSettings, work_dir: str, tools: AiTools) -> RenderPlan:
    use_rife, use_sr = settings.wants_rife and tools.has_rife, settings.wants_sr and tools.has_sr
    duration = trimmed_duration(opts, src.duration_s)
    fps = src.fps or 25.0
    speed = 2.0 if (settings.slowmo and use_rife) else 1.0
    width, height = hd_size(settings.aspect, src.width, src.height)
    work = Path(work_dir)
    frames_in, frames_sr, frames_mix, frames_rife = (str(work / n) for n in ("frames_in", "frames_sr",
                                                                             "frames_mix", "frames_rife"))
    steps: list[RenderStep] = []

    extract_chain = [*restore_filters(plan), f"fps={rate(fps)}"]
    if use_rife:
        extract_chain += [f"scdet=threshold={plan.scdet_threshold:g}",
                          f"metadata=mode=print:key=lavfi.scd.time:file={SCENES_FILE}"]
    steps.append(RenderStep("Analyse adaptative + extraction des images", "ffmpeg", tuple(
        [ffmpeg, "-hide_banner", "-y", *input_args(src.path, opts, duration), "-map", "0:v:0",
         "-vf", _join(extract_chain), "-an", *progress_args(), str(Path(frames_in) / "%08d.png")]),
        0.12, duration, cwd=work_dir))

    base_dir, scaled = frames_in, False
    if use_sr:
        factor = SR_MODELS.get(settings.sr_model, 2)
        steps.append(RenderStep(f"Super-résolution IA ({settings.sr_model} ×{factor}, GPU)", "external", (
            str(tools.sr_exe), "-i", frames_in, "-o", frames_sr, "-n", settings.sr_model, "-s", str(factor),
            "-m", str(tools.sr_models), "-f", "png"), 0.6 if factor == 4 else 0.4, cwd=work_dir,
            progress_dir=frames_sr, count_dir=frames_in))
        scale = f"scale={width}:{height}:flags=lanczos+accurate_rnd+full_chroma_int"
        graph = (f"[0:v]{scale}[sr];[1:v]{scale}[ln];"
                 f"[sr][ln]blend=all_mode=normal:all_opacity={plan.sr_blend:g},format=rgb24")
        steps.append(RenderStep("Fusion IA + Lanczos (anti effet plastique)", "ffmpeg", (
            ffmpeg, "-hide_banner", "-y", "-framerate", rate(fps), "-i", str(Path(frames_sr) / "%08d.png"),
            "-framerate", rate(fps), "-i", str(Path(frames_in) / "%08d.png"), "-filter_complex", graph,
            *progress_args(), str(Path(frames_mix) / "%08d.png")), 0.08, duration, cwd=work_dir,
            cleanup_dirs=(frames_sr, frames_in)))
        base_dir, scaled = frames_mix, True

    final_dir, final_fps = base_dir, fps
    if use_rife:
        target_fps = effective_target_fps(fps, settings.target_fps)
        ratio = target_fps * speed / fps
        steps.append(RenderStep(f"Génération de frames IA RIFE → {target_fps:.4g} FPS (GPU)", "external", (
            str(tools.rife_exe), "-i", base_dir, "-o", frames_rife, "-n", N_OUT, "-m", str(tools.rife_model),
            "-f", "%08d.png"), 0.45 if use_sr else 0.3, cwd=work_dir, progress_dir=frames_rife,
            count_dir=base_dir, count_ratio=ratio))
        steps.append(RenderStep("Protection des coupures de scène", "python",
                                (base_dir, frames_rife, str(work / SCENES_FILE)), 0.02, action="scene_repair",
                                cleanup_dirs=(base_dir,)))
        final_dir, final_fps = frames_rife, target_fps

    out_duration = duration * speed
    scale_filter = None if scaled else hd_scale_filter(width, height, from_rgb=True)
    assemble = [ffmpeg, "-hide_banner", "-y", "-framerate", rate(final_fps), "-i", str(Path(final_dir) / "%08d.png")]
    has_audio = opts.keep_audio and src.has_audio
    if has_audio:
        assemble += input_args(src.path, opts, duration)
    assemble += ["-map", "0:v:0", "-vf", _join(finish_filters(plan, scale_filter)),
                 *audio_args(opts, src.has_audio, speed > 1, 1), *encoder_args(opts, dst)]
    assemble += (["-shortest"] if has_audio else []) + [*progress_args(), dst]
    steps.append(RenderStep("Encodage final x264 haute qualité", "ffmpeg", tuple(assemble), 0.15, out_duration,
                            cwd=work_dir))
    return RenderPlan(tuple(steps), dst, work_dir, out_duration, final_fps, use_rife, use_sr)


def build_render_plan(ffmpeg: str, src: MediaInfo, dst: str, opts: RenderOptions, plan: RestorationPlan,
                      settings: ProSettings, work_dir: str, tools: AiTools = AiTools()) -> RenderPlan:
    if trimmed_duration(opts, src.duration_s) <= 0:
        raise ValueError("La découpe sélectionnée est vide (début ≥ fin).")
    needs_frames = (settings.wants_rife and tools.has_rife) or (settings.wants_sr and tools.has_sr)
    if needs_frames:
        return _frames_plan(ffmpeg, src, dst, opts, plan, settings, work_dir, tools)
    return _ffmpeg_only_plan(ffmpeg, src, dst, opts, plan, settings, work_dir)


def estimate_temp_bytes(src: MediaInfo, opts: RenderOptions, settings: ProSettings, tools: AiTools) -> int:
    """Espace disque temporaire (images PNG) nécessaire au rendu, pour avertir l'utilisateur."""
    use_rife, use_sr = settings.wants_rife and tools.has_rife, settings.wants_sr and tools.has_sr
    if not (use_rife or use_sr):
        return 0
    frames = trimmed_duration(opts, src.duration_s) * (src.fps or 25.0)
    native = src.width * src.height
    width, height = hd_size(settings.aspect, src.width, src.height)
    hd = width * height
    total = frames * native
    if use_sr:
        factor = SR_MODELS.get(settings.sr_model, 2)
        total += frames * native * factor * factor + frames * hd
    if use_rife:
        speed = 2.0 if settings.slowmo else 1.0
        total += frames * settings.target_fps * speed / (src.fps or 25.0) * (hd if use_sr else native)
    return int(total * PNG_BYTES_PER_PIXEL)


def default_output_name(src_path: str, settings: ProSettings) -> str:
    src = Path(src_path)
    tags = {"master": "master_pro", "fluid": f"pro_{settings.target_fps}fps", "extreme": "extreme"}
    suffix = tags.get(settings.preset, "pro") + ("_ralenti" if settings.slowmo and settings.wants_rife else "")
    return str(src.with_name(f"{src.stem}_{suffix}.mp4"))

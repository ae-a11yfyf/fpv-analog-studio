"""Construction de la commande FFmpeg de l'enregistreur DVR (images brutes via stdin)."""

from __future__ import annotations

from dataclasses import dataclass

from .aspect import hd_size, sample_aspect


@dataclass(frozen=True)
class RecordSpec:
    ffmpeg: str
    output: str
    width: int
    height: int
    fps: int
    container: str = "mp4"
    resolution: str = "native"
    aspect: str = "4:3"
    bitrate_kbps: int = 8000
    encoder: str = "libx264"
    audio_device: str | None = None
    # -thread_queue_size n'est passé à l'entrée audio que si le FFmpeg installé l'accepte en entrée.
    input_thread_queue: bool = False


def _video_codec_args(spec: RecordSpec) -> list[str]:
    rate = f"{spec.bitrate_kbps}k"
    limits = ["-b:v", rate, "-maxrate", f"{int(spec.bitrate_kbps * 1.5)}k", "-bufsize", f"{spec.bitrate_kbps * 2}k"]
    gop = ["-g", str(spec.fps * 2)]
    if spec.encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", *limits, *gop, "-pix_fmt", "yuv420p"]
    if spec.encoder == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "faster", *limits, *gop, "-pix_fmt", "nv12"]
    if spec.encoder == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "speed", *limits, *gop, "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "veryfast", *limits, *gop, "-pix_fmt", "yuv420p"]


def _video_filter(spec: RecordSpec) -> str:
    if spec.resolution == "1080p":
        width, height = hd_size(spec.aspect, spec.width, spec.height)
        return f"scale={width}:{height}:flags=bicubic,setsar=1"
    sar = sample_aspect(spec.aspect, spec.width, spec.height)
    return f"setsar={sar.numerator}/{sar.denominator}"


def build_record_command(spec: RecordSpec) -> list[str]:
    """Ordre strict : options globales → [options d'entrée vidéo, -i pipe:0]
    → [options d'entrée audio, -i audio=…] → options de sortie → fichier."""
    cmd = [spec.ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    # Entrée 0 : images brutes sur stdin (pas de -thread_queue_size : inutile sur un pipe
    # et refusé en entrée par les FFmpeg récents).
    cmd += ["-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{spec.width}x{spec.height}",
            "-framerate", str(spec.fps), "-i", "pipe:0"]
    if spec.audio_device:
        # Entrée 1 : capture audio DirectShow, toutes ses options AVANT son -i.
        queue = ["-thread_queue_size", "1024"] if spec.input_thread_queue else []
        cmd += ["-f", "dshow", *queue, "-audio_buffer_size", "50", "-i", f"audio={spec.audio_device}"]
    cmd += ["-map", "0:v:0", "-vf", _video_filter(spec), *_video_codec_args(spec)]
    if spec.audio_device:
        # -shortest : l'entrée audio dshow ne se termine jamais d'elle-même ; FFmpeg doit
        # s'arrêter quand stdin (vidéo) est fermé, sinon la finalisation reste bloquée.
        cmd += ["-map", "1:a:0", "-c:a", "aac", "-b:a", "160k", "-af", "aresample=async=1", "-shortest"]
    if spec.container == "mp4":
        # MP4 fragmenté : le fichier reste lisible même si l'application est coupée net.
        cmd += ["-movflags", "+frag_keyframe+empty_moov+default_base_moof"]
    # Écriture disque à chaque paquet : taille affichée en temps réel et rien de perdu en cas de coupure.
    cmd += ["-flush_packets", "1"]
    cmd.append(spec.output)
    return cmd

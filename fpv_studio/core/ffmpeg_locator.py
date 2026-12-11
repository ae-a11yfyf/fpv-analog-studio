"""Localisation de FFmpeg sous Windows et détection de ses capacités (filtres / encodeurs).

Ordre de recherche :
1. chemin choisi par l'utilisateur dans l'application ;
2. `tools/ffmpeg/bin/ffmpeg.exe` à côté de l'exe (installé par scripts/get_ffmpeg.ps1) ;
3. `ffmpeg` présent dans le PATH (winget install Gyan.FFmpeg, choco, scoop…) ;
4. binaire embarqué par le paquet `imageio-ffmpeg` (secours).
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..paths import tools_dir
from .proc import run_hidden

log = logging.getLogger(__name__)

# Filtres indispensables au Studio Pro : un FFmpeg incomplet est signalé avant le rendu.
STUDIO_FILTERS = ("idet", "bwdif", "hqdn3d", "maskedmerge", "lutyuv", "colorchannelmixer", "colorlevels", "curves",
                  "vibrance", "cas", "scdet", "metadata", "blend")
HW_ENCODERS = ("h264_nvenc", "hevc_nvenc", "h264_qsv", "h264_amf")


@dataclass(frozen=True)
class FfmpegInfo:
    ffmpeg: str
    ffprobe: str | None
    version: str
    source: str
    filters: frozenset[str]
    encoders: frozenset[str]
    input_options: frozenset[str] = frozenset()

    def supports_input_option(self, name: str) -> bool:
        """Les options évoluent selon les versions : ex. -thread_queue_size est devenue
        « output-only » dans les builds FFmpeg master fin 2026."""
        return name in self.input_options

    def has_filter(self, name: str) -> bool:
        return name in self.filters

    @property
    def missing_studio_filters(self) -> tuple[str, ...]:
        return tuple(name for name in STUDIO_FILTERS if not self.has_filter(name))

    def has_encoder(self, name: str) -> bool:
        return name in self.encoders

    @property
    def video_encoders(self) -> tuple[str, ...]:
        return tuple(e for e in ("libx264", *HW_ENCODERS) if e in self.encoders)


def _candidates(custom_path: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if custom_path:
        found.append((custom_path, "personnalisé"))
    local = tools_dir() / "ffmpeg"
    for rel in ("bin/ffmpeg.exe", "ffmpeg.exe"):
        found.append((str(local / rel), "tools/ffmpeg"))
    on_path = shutil.which("ffmpeg")
    if on_path:
        found.append((on_path, "PATH"))
    try:
        import imageio_ffmpeg  # type: ignore[import-untyped]

        found.append((imageio_ffmpeg.get_ffmpeg_exe(), "imageio-ffmpeg"))
    except Exception:  # noqa: BLE001 - paquet optionnel
        pass
    return found


def parse_filter_names(output: str) -> frozenset[str]:
    """Extrait les noms de `ffmpeg -filters` (lignes ` TSC name  V->V  desc`)."""
    names = re.findall(r"^\s*[TSC.|]{2,3}\s+(\w+)\s+\S+->\S+", output, flags=re.MULTILINE)
    return frozenset(names)


def parse_encoder_names(output: str) -> frozenset[str]:
    """Extrait les noms de `ffmpeg -encoders` (lignes ` V....D libx264  desc`)."""
    names = re.findall(r"^\s*[VAS][F.][S.][X.][B.][D.]\s+(\S+)", output, flags=re.MULTILINE)
    return frozenset(names)


def parse_input_options(help_text: str) -> frozenset[str]:
    """Options applicables à une entrée, d'après les sections de `ffmpeg -h long`
    (« Per-file options (input and output) », « … (input-only) »…)."""
    names: set[str] = set()
    accepts_input = False
    for line in help_text.splitlines():
        header = re.match(r"^[A-Z][^-].*options.*:\s*$", line)
        if header:
            accepts_input = "input" in line.lower()
            continue
        option = re.match(r"^-(\w+)", line)
        if option and accepts_input:
            names.add(option.group(1))
    return frozenset(names)


def _ffprobe_next_to(ffmpeg: str) -> str | None:
    probe = Path(ffmpeg).with_name("ffprobe.exe" if ffmpeg.lower().endswith(".exe") else "ffprobe")
    if probe.exists():
        return str(probe)
    return shutil.which("ffprobe")


def probe_ffmpeg(path: str, source: str) -> FfmpegInfo | None:
    if not path or not Path(path).exists():
        return None
    try:
        version = run_hidden([path, "-hide_banner", "-version"], timeout=10).stdout.splitlines()
        filters = run_hidden([path, "-hide_banner", "-filters"], timeout=10).stdout
        encoders = run_hidden([path, "-hide_banner", "-encoders"], timeout=10).stdout
        long_help = run_hidden([path, "-hide_banner", "-h", "long"], timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("FFmpeg inutilisable (%s) : %s", path, exc)
        return None
    return FfmpegInfo(
        ffmpeg=path,
        ffprobe=_ffprobe_next_to(path),
        version=version[0] if version else "ffmpeg",
        source=source,
        filters=parse_filter_names(filters),
        encoders=parse_encoder_names(encoders),
        input_options=parse_input_options(long_help.stdout + long_help.stderr),
    )


def find_ffmpeg(custom_path: str = "") -> FfmpegInfo | None:
    for path, source in _candidates(custom_path):
        info = probe_ffmpeg(path, source)
        if info:
            log.info("FFmpeg trouvé (%s) : %s", source, path)
            return info
    log.warning("FFmpeg introuvable")
    return None

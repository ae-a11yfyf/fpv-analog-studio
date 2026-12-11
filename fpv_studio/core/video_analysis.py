"""Analyse automatique d'une vidéo avant rendu (mesures objectives, aucune décision ici).

- Entrelacement réel : filtre `idet` de FFmpeg (analyse des peignes, pas des drapeaux).
- Bruit : estimateur d'Immerkær sur une seule trame (insensible à l'entrelacement).
- Exposition : moyenne, percentiles 1 / 99 et part de pixels brûlés / bouchés.
- Couleur : saturation moyenne et dominante mesurée sur les blancs (« white patch »).
- Détail : énergie de gradient (dose la netteté CAS).
- Mouvement : différence moyenne entre deux images consécutives (seuil de coupure).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import cv2
import numpy as np

_IMMERKAER = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], dtype=np.float32)
_IDET_RE = re.compile(
    r"Multi frame detection:\s*TFF:\s*(\d+)\s*BFF:\s*(\d+)\s*Progressive:\s*(\d+)\s*Undetermined:\s*(\d+)")


@dataclass(frozen=True)
class InterlaceReport:
    tff: int = 0
    bff: int = 0
    progressive: int = 0
    undetermined: int = 0

    @property
    def interlaced_ratio(self) -> float:
        decided = self.tff + self.bff + self.progressive
        return (self.tff + self.bff) / decided if decided else 0.0

    @property
    def is_interlaced(self) -> bool:
        return self.tff + self.bff >= 10 and self.interlaced_ratio >= 0.3

    @property
    def parity(self) -> str:
        return "tff" if self.tff >= self.bff else "bff"


@dataclass(frozen=True)
class FrameStats:
    noise: float          # sigma du bruit (échelle 0-255)
    luma_mean: float      # 0..1
    luma_p1: float
    luma_p99: float
    clip_high: float      # part des pixels > 98 %
    clip_low: float       # part des pixels < 2 %
    saturation: float     # 0..1
    wb_gains: tuple[float, float, float] | None  # gains R, G, B ; None = aucune référence neutre
    detail: float         # énergie de gradient moyenne (0-255)


@dataclass(frozen=True)
class VideoAnalysis:
    interlace: InterlaceReport
    noise: float
    luma_mean: float
    luma_p1: float
    luma_p99: float
    clip_high: float
    clip_low: float
    saturation: float
    wb_gains: tuple[float, float, float]
    detail: float
    motion: float
    frames_sampled: int


def parse_idet(stderr: str) -> InterlaceReport:
    """Dernier bilan « Multi frame detection » de `ffmpeg -vf idet`."""
    matches = _IDET_RE.findall(stderr or "")
    if not matches:
        return InterlaceReport()
    tff, bff, progressive, undetermined = (int(v) for v in matches[-1])
    return InterlaceReport(tff, bff, progressive, undetermined)


def idet_command(ffmpeg: str, src: str, start: float, duration: float) -> list[str]:
    return [ffmpeg, "-hide_banner", "-nostats", "-ss", f"{max(0.0, start):.3f}", "-t", f"{duration:.3f}",
            "-i", src, "-map", "0:v:0", "-vf", "idet", "-an", "-f", "null", "-"]


def estimate_noise(gray: np.ndarray) -> float:
    """Sigma du bruit gaussien (Immerkær 1996) sur une trame (lignes paires)."""
    field = gray[0::2].astype(np.float32)
    height, width = field.shape
    if height < 3 or width < 3:
        return 0.0
    response = np.abs(cv2.filter2D(field, -1, _IMMERKAER))[1:-1, 1:-1]
    return float(np.sqrt(np.pi / 2.0) * response.sum() / (6.0 * (width - 2) * (height - 2)))


def cast_gains(frame: np.ndarray) -> tuple[float, float, float] | None:
    """Gains R, G, B estimés sur les hautes lumières peu colorées (« white patch »).

    Une dominante de caméra analogique se lit surtout dans les blancs (ciel, nuages).
    On prend les pixels lumineux mais non brûlés (percentiles 90 → 99,5 %) de chroma
    modérée. Sans référence fiable (≥ 1 % de l'image) → None : une scène d'herbe pure
    n'est jamais « corrigée » vers le magenta.
    """
    ycc = cv2.cvtColor(frame, cv2.COLOR_BGR2YCrCb).astype(np.float32)
    luma = ycc[..., 0]
    chroma = np.hypot(ycc[..., 1] - 128.0, ycc[..., 2] - 128.0)
    low, high = np.percentile(luma, 90), min(float(np.percentile(luma, 99.5)), 245.0)
    reference = (luma >= low) & (luma <= high) & (chroma <= 40.0)
    if reference.mean() < 0.01:
        return None
    blue, green, red = (float(frame[..., c][reference].mean()) for c in range(3))
    average = (red + green + blue) / 3.0
    return tuple(round(average / max(channel, 1.0), 4) for channel in (red, green, blue))  # type: ignore[return-value]


def frame_stats(frame: np.ndarray) -> FrameStats:
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    luma = gray.astype(np.float32) / 255.0
    p1, p99 = np.percentile(luma, (1, 99))
    gx = cv2.Sobel(gray[0::2], cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray[0::2], cv2.CV_32F, 0, 1, ksize=3)
    saturation = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)[..., 1].astype(np.float32) / 255.0
    return FrameStats(
        noise=estimate_noise(gray),
        luma_mean=float(luma.mean()),
        luma_p1=float(p1),
        luma_p99=float(p99),
        clip_high=float((luma > 0.98).mean()),
        clip_low=float((luma < 0.02).mean()),
        saturation=float(saturation.mean()),
        wb_gains=cast_gains(frame),
        detail=float(np.mean(np.abs(gx)) + np.mean(np.abs(gy))) / 8.0,
    )


def motion_between(previous: np.ndarray, current: np.ndarray) -> float:
    small = (160, 120)
    a = cv2.resize(cv2.cvtColor(previous, cv2.COLOR_BGR2GRAY), small, interpolation=cv2.INTER_AREA)
    b = cv2.resize(cv2.cvtColor(current, cv2.COLOR_BGR2GRAY), small, interpolation=cv2.INTER_AREA)
    return float(cv2.absdiff(a, b).mean())


def aggregate(interlace: InterlaceReport, stats: list[FrameStats], motions: list[float]) -> VideoAnalysis:
    """Médianes robustes (une image de neige analogique ne fausse pas le diagnostic)."""
    if not stats:
        raise ValueError("Aucune image exploitable pour l'analyse.")

    def med(values: list[float]) -> float:
        return float(np.median(values))

    # Balance des blancs : seules les images ayant une vraie référence neutre votent (≥ 25 % requis),
    # sinon les plans sans gris (herbe, fractale…) dilueraient la mesure vers « neutre ».
    references = [s.wb_gains for s in stats if s.wb_gains is not None]
    enough = len(references) >= max(2, round(0.25 * len(stats)))
    gains = tuple(med([g[c] for g in references]) for c in range(3)) if enough else (1.0, 1.0, 1.0)
    return VideoAnalysis(
        interlace=interlace,
        noise=med([s.noise for s in stats]),
        luma_mean=med([s.luma_mean for s in stats]),
        luma_p1=med([s.luma_p1 for s in stats]),
        luma_p99=med([s.luma_p99 for s in stats]),
        clip_high=med([s.clip_high for s in stats]),
        clip_low=med([s.clip_low for s in stats]),
        saturation=med([s.saturation for s in stats]),
        wb_gains=gains,  # type: ignore[arg-type]
        detail=med([s.detail for s in stats]),
        motion=float(np.percentile(motions, 75)) if motions else 0.0,
        frames_sampled=len(stats),
    )


def sample_times(start: float, end: float, count: int) -> list[float]:
    """Instants répartis uniformément (en évitant les toutes premières/dernières images)."""
    span = max(0.0, end - start)
    if span <= 0:
        return [start]
    return [start + span * (index + 0.5) / count for index in range(count)]

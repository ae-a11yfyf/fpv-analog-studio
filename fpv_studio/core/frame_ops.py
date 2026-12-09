"""Filtres vidéo temps réel (OpenCV). Chaque fonction renvoie une NOUVELLE image.

Budget visé : < 5 ms cumulés pour une image 720x576 sur un CPU récent.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from ..config import LiveSettings

_BLEND_KERNEL = np.array([[0.25], [0.5], [0.25]], dtype=np.float32)


@dataclass(frozen=True)
class FilterConfig:
    deinterlace: bool = False
    deinterlace_mode: str = "blend"
    sharpen: bool = False
    sharpen_amount: float = 0.8
    clahe: bool = False
    clahe_clip: float = 2.0
    denoise: bool = False

    @property
    def any_enabled(self) -> bool:
        return self.deinterlace or self.sharpen or self.clahe or self.denoise

    @classmethod
    def from_live(cls, live: LiveSettings) -> FilterConfig:
        return cls(
            deinterlace=live.deinterlace,
            deinterlace_mode=live.deinterlace_mode,
            sharpen=live.sharpen,
            sharpen_amount=live.sharpen_amount,
            clahe=live.clahe,
            clahe_clip=live.clahe_clip,
            denoise=live.denoise,
        )


def deinterlace_blend(frame: np.ndarray) -> np.ndarray:
    """Mélange vertical [1,2,1]/4 : supprime les stries en gardant toute la hauteur."""
    return cv2.filter2D(frame, -1, _BLEND_KERNEL)


def deinterlace_bob(frame: np.ndarray) -> np.ndarray:
    """Garde une seule trame (lignes paires) puis la ré-étire : zéro peigne, un peu moins net."""
    height, width = frame.shape[:2]
    return cv2.resize(frame[0::2], (width, height), interpolation=cv2.INTER_LINEAR)


def denoise_light(frame: np.ndarray) -> np.ndarray:
    return cv2.medianBlur(frame, 3)


@lru_cache(maxsize=16)
def _sharpen_gain_lut(amount: float, noise_floor: int) -> np.ndarray:
    """Gain par niveau de détail : 0 sous le bruit analogique, `amount` sur les vrais contours."""
    levels = np.arange(256, dtype=np.float32)
    ramp = np.clip((levels - noise_floor) / float(noise_floor * 3), 0.0, 1.0)
    return (ramp * ramp * (3 - 2 * ramp) * amount).astype(np.float32)


def sharpen_luma(luma: np.ndarray, amount: float, noise_floor: int = 3) -> np.ndarray:
    """Netteté adaptative d'un plan de luminance : contours renforcés, zones plates ignorées."""
    blur = cv2.GaussianBlur(luma, (0, 0), 1.1)
    gain = cv2.LUT(cv2.absdiff(luma, blur), _sharpen_gain_lut(round(amount, 2), noise_floor))
    detail = cv2.subtract(luma, blur, dtype=cv2.CV_32F)
    return cv2.add(luma, cv2.multiply(detail, gain), dtype=cv2.CV_8U)


def enhance_luma(frame: np.ndarray, clahe: cv2.CLAHE | None, sharpen_amount: float) -> np.ndarray:
    """CLAHE et/ou netteté en UNE seule conversion YCrCb (couleurs préservées, pas de franges)."""
    luma, cr, cb = cv2.split(cv2.cvtColor(frame, cv2.COLOR_BGR2YCrCb))
    if clahe is not None:
        luma = clahe.apply(luma)
    if sharpen_amount > 0:
        luma = sharpen_luma(luma, sharpen_amount)
    return cv2.cvtColor(cv2.merge((luma, cr, cb)), cv2.COLOR_YCrCb2BGR)


def adaptive_sharpen(frame: np.ndarray, amount: float) -> np.ndarray:
    return frame if amount <= 0 else enhance_luma(frame, None, amount)


def apply_clahe(frame: np.ndarray, clahe: cv2.CLAHE) -> np.ndarray:
    return enhance_luma(frame, clahe, 0.0)


class FrameProcessor:
    """Chaîne de filtres live. Sans filtre actif, l'image est renvoyée telle quelle (0 copie)."""

    def __init__(self) -> None:
        self._clahe_clip: float | None = None
        self._clahe: cv2.CLAHE | None = None

    def _get_clahe(self, clip: float) -> cv2.CLAHE:
        if self._clahe is None or self._clahe_clip != clip:
            self._clahe = cv2.createCLAHE(clipLimit=clip, tileGridSize=(8, 8))
            self._clahe_clip = clip
        return self._clahe

    def process(self, frame: np.ndarray, cfg: FilterConfig) -> np.ndarray:
        if not cfg.any_enabled:
            return frame
        out = frame
        if cfg.deinterlace:
            out = deinterlace_bob(out) if cfg.deinterlace_mode == "bob" else deinterlace_blend(out)
        if cfg.denoise:
            out = denoise_light(out)
        if cfg.clahe or (cfg.sharpen and cfg.sharpen_amount > 0):
            clahe = self._get_clahe(cfg.clahe_clip) if cfg.clahe else None
            out = enhance_luma(out, clahe, cfg.sharpen_amount if cfg.sharpen else 0.0)
        return out

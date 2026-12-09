"""Échantillonnage d'une couleur cible (porte / cerceau) et mesure de sa couverture à l'écran."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from ..config import Rect

ANALYSIS_WIDTH = 192  # analyse sur une image réduite : ~0,3 ms


@dataclass(frozen=True)
class ColorTarget:
    hue: int
    sat: int
    val: int
    hue_tolerance: int = 12
    sat_min: int = 70
    val_min: int = 50


def sample_hsv(frame: np.ndarray, nx: float, ny: float, radius: int = 4) -> tuple[int, int, int]:
    """Couleur HSV médiane autour d'un point normalisé (clic utilisateur)."""
    height, width = frame.shape[:2]
    cx = int(min(max(nx, 0.0), 1.0) * (width - 1))
    cy = int(min(max(ny, 0.0), 1.0) * (height - 1))
    patch = frame[max(0, cy - radius): cy + radius + 1, max(0, cx - radius): cx + radius + 1]
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    hue, sat, val = np.median(hsv, axis=0)
    return int(hue), int(sat), int(val)


def color_mask(hsv: np.ndarray, target: ColorTarget) -> np.ndarray:
    """Masque binaire de la couleur cible, avec gestion du rebouclage de teinte (rouge)."""
    low_h = target.hue - target.hue_tolerance
    high_h = target.hue + target.hue_tolerance
    lower_sv = (target.sat_min, target.val_min)
    ranges = [(max(low_h, 0), min(high_h, 179))]
    if low_h < 0:
        ranges.append((180 + low_h, 179))
    if high_h > 179:
        ranges.append((0, high_h - 180))
    mask = np.zeros(hsv.shape[:2], dtype=np.uint8)
    for lo, hi in ranges:
        part = cv2.inRange(hsv, np.array([lo, *lower_sv], np.uint8), np.array([hi, 255, 255], np.uint8))
        mask = cv2.bitwise_or(mask, part)
    return mask


def crop_normalized(frame: np.ndarray, rect: Rect | None) -> np.ndarray:
    if rect is None:
        return frame
    height, width = frame.shape[:2]
    x, y, w, h = rect
    x0, y0 = int(x * width), int(y * height)
    x1, y1 = max(x0 + 1, int((x + w) * width)), max(y0 + 1, int((y + h) * height))
    return frame[y0:y1, x0:x1]


def color_coverage(frame: np.ndarray, target: ColorTarget, zone: Rect | None = None) -> float:
    """Part (0..1) des pixels de la zone qui correspondent à la couleur cible."""
    region = crop_normalized(frame, zone)
    if region.size == 0:
        return 0.0
    height, width = region.shape[:2]
    if width > ANALYSIS_WIDTH:
        scale = ANALYSIS_WIDTH / width
        region = cv2.resize(region, (ANALYSIS_WIDTH, max(1, int(height * scale))), interpolation=cv2.INTER_AREA)
    mask = color_mask(cv2.cvtColor(region, cv2.COLOR_BGR2HSV), target)
    return float(cv2.countNonZero(mask)) / float(mask.size)

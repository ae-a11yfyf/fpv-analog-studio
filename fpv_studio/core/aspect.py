"""Gestion du format d'image analogique (pixels non carrés PAL/NTSC)."""

from __future__ import annotations

from fractions import Fraction

ASPECTS = {"4:3": Fraction(4, 3), "16:9": Fraction(16, 9)}


def display_aspect(aspect: str, width: int, height: int) -> Fraction:
    return ASPECTS.get(aspect, Fraction(width, max(1, height)))


def sample_aspect(aspect: str, width: int, height: int) -> Fraction:
    """SAR à appliquer pour qu'une image 720x576 s'affiche en 4:3 (16/15) ou 16:9 (64/45)."""
    sar = display_aspect(aspect, width, height) / Fraction(width, max(1, height))
    return sar.limit_denominator(1000)


def hd_size(aspect: str, width: int, height: int, target_height: int = 1080) -> tuple[int, int]:
    ratio = display_aspect(aspect, width, height)
    target_width = int(round(target_height * ratio / 2)) * 2
    return target_width, target_height

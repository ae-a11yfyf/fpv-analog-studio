"""Détection neige analogique / absence de signal + hystérésis temporelle (Auto-REC).

Principe : un signal analogique réel est limité en bande passante horizontale (image
"douce"), alors que la neige est un bruit pixel par pixel. On mesure l'énergie de la
dérivée seconde horizontale sur une ligne sur quatre (insensible à l'entrelacement).
Coût : ~0,2 ms pour une image 720x576.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np


class SignalState(str, Enum):
    VALID = "valid"
    SNOW = "snow"
    NO_SIGNAL = "no_signal"


@dataclass(frozen=True)
class SignalMetrics:
    noise: float
    contrast: float


def measure_signal(frame: np.ndarray) -> SignalMetrics:
    luma = frame[::4, :, 1] if frame.ndim == 3 else frame[::4]
    rows = luma.astype(np.int16)
    second_diff = np.abs(2 * rows[:, 1:-1] - rows[:, :-2] - rows[:, 2:])
    return SignalMetrics(noise=float(second_diff.mean()) / 2.0, contrast=float(luma.std()))


def classify_signal(metrics: SignalMetrics, snow_threshold: float, flat_threshold: float = 3.0) -> SignalState:
    if metrics.contrast < flat_threshold:
        return SignalState.NO_SIGNAL  # écran bleu/noir uniforme du récepteur
    if metrics.noise >= snow_threshold:
        return SignalState.SNOW
    return SignalState.VALID


class SignalTracker:
    """Stabilise l'état "signal valide" : acquisition rapide, perte tolérante (micro-coupures)."""

    def __init__(self, acquire_s: float = 0.4, release_s: float = 3.0) -> None:
        self._acquire_s = acquire_s
        self._release_s = release_s
        self._stable = False
        self._pending_since: float | None = None

    @property
    def stable(self) -> bool:
        return self._stable

    def set_release(self, seconds: float) -> None:
        self._release_s = max(0.1, seconds)

    def update(self, valid: bool, now: float) -> bool:
        if valid == self._stable:
            self._pending_since = None
            return self._stable
        if self._pending_since is None:
            self._pending_since = now
        delay = self._acquire_s if valid else self._release_s
        if now - self._pending_since >= delay:
            self._stable = valid
            self._pending_since = None
        return self._stable

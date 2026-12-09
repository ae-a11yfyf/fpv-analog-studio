"""Chronométrage de tours par détection visuelle de passage de porte.

La caméra est sur le drone : une porte de couleur vive grossit dans l'image à
l'approche (couverture > seuil d'entrée) puis disparaît d'un coup au passage
(couverture < seuil de sortie). Ce front descendant marque le passage.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Lap:
    number: int
    time_s: float
    at: float


@dataclass(frozen=True)
class GateEvent:
    kind: str  # "start" | "lap" | "ignored"
    at: float
    lap: Lap | None = None
    is_best: bool = False


class GateDetector:
    """Machine à 2 états avec hystérésis (entrée/sortie) et confirmation sur N images."""

    def __init__(self, enter_threshold: float, exit_threshold: float, confirm_frames: int = 2) -> None:
        self._enter = enter_threshold
        self._exit = min(exit_threshold, enter_threshold * 0.9)
        self._confirm = max(1, confirm_frames)
        self._inside = False
        self._hits = 0

    @property
    def inside(self) -> bool:
        return self._inside

    def update(self, coverage: float) -> bool:
        """Renvoie True à l'instant où la porte vient d'être franchie."""
        if not self._inside:
            self._hits = self._hits + 1 if coverage >= self._enter else 0
            if self._hits >= self._confirm:
                self._inside = True
                self._hits = 0
            return False
        if coverage <= self._exit:
            self._inside = False
            return True
        return False


class LapTimer:
    def __init__(self, min_lap_s: float = 4.0) -> None:
        self._min_lap_s = min_lap_s
        self._last_gate: float | None = None
        self._laps: tuple[Lap, ...] = ()

    def set_min_lap(self, seconds: float) -> None:
        self._min_lap_s = seconds

    @property
    def laps(self) -> tuple[Lap, ...]:
        return self._laps

    @property
    def running(self) -> bool:
        return self._last_gate is not None

    @property
    def best(self) -> Lap | None:
        return min(self._laps, key=lambda lap: lap.time_s) if self._laps else None

    def current_elapsed(self, now: float) -> float:
        return 0.0 if self._last_gate is None else max(0.0, now - self._last_gate)

    def reset(self) -> None:
        self._last_gate = None
        self._laps = ()

    def gate(self, now: float) -> GateEvent:
        if self._last_gate is None:
            self._last_gate = now
            return GateEvent("start", now)
        elapsed = now - self._last_gate
        if elapsed < self._min_lap_s:
            return GateEvent("ignored", now)
        previous_best = self.best
        lap = Lap(len(self._laps) + 1, elapsed, now)
        self._laps = (*self._laps, lap)
        self._last_gate = now
        is_best = previous_best is None or lap.time_s < previous_best.time_s
        return GateEvent("lap", now, lap, is_best)


def format_lap_time(seconds: float) -> str:
    """Format affichage au centième : 1:02.37 ou 12.45."""
    minutes, rest = divmod(max(0.0, seconds), 60)
    return f"{int(minutes)}:{rest:05.2f}" if minutes else f"{rest:.2f}"


def spoken_lap_time(seconds: float) -> str:
    """Format destiné à la synthèse vocale française."""
    minutes, rest = divmod(max(0.0, seconds), 60)
    whole, cents = int(rest), int(round((rest - int(rest)) * 100)) % 100
    prefix = f"{int(minutes)} minute{'s' if minutes >= 2 else ''} " if minutes else ""
    return f"{prefix}{whole} secondes {cents:02d}"

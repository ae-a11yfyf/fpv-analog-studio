"""Lissage des lectures OCR de tension, détection du nombre de cellules et alertes."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from statistics import median

MAX_CELL_V = 4.36  # LiHV pleine charge + marge
_VOLTAGE_RE = re.compile(r"(\d{1,2})\s*[.,]\s*(\d{1,2})")


@dataclass(frozen=True)
class VoltageReading:
    at: float
    pack_v: float
    cell_v: float
    cells: int


@dataclass(frozen=True)
class AlertEvent:
    at: float
    cell_v: float
    message: str


def parse_voltage(text: str) -> float | None:
    """Extrait la première valeur décimale plausible d'un texte OCR (ex. 'B16.4V' -> 16.4)."""
    match = _VOLTAGE_RE.search(text or "")
    if not match:
        return None
    value = float(f"{match.group(1)}.{match.group(2)}")
    return value if 0.5 <= value <= 60.0 else None


def infer_cells(pack_v: float) -> int:
    return max(1, math.ceil(pack_v / MAX_CELL_V))


def french_volts(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


class VoltageMonitor:
    """Filtre médian + rejet des valeurs aberrantes + alerte soutenue avec temporisation.

    - `cell_count = 0` : le nombre de cellules est verrouillé sur la première lecture
      (batterie pleine au décollage), évitant une mauvaise estimation en fin de vol.
    - L'alerte n'est émise que si la tension reste sous le seuil `sustain_s` secondes
      (ignore les chutes momentanées lors des gaz à fond).
    """

    def __init__(
        self,
        critical_cell_v: float,
        cell_count: int = 0,
        sustain_s: float = 2.0,
        cooldown_s: float = 15.0,
        window: int = 5,
    ) -> None:
        self._critical = critical_cell_v
        self._fixed_cells = cell_count
        self._sustain_s = sustain_s
        self._cooldown_s = cooldown_s
        self._window_size = window
        self._window: tuple[float, ...] = ()
        self._cells = cell_count or 0
        self._rejected = 0
        self._below_since: float | None = None
        self._last_alert: float | None = None

    @property
    def cells(self) -> int:
        return self._cells

    def _accept(self, pack_v: float) -> bool:
        if not self._window:
            return True
        tolerance = 0.6 * max(1, self._cells)
        if abs(pack_v - median(self._window)) <= tolerance:
            self._rejected = 0
            return True
        self._rejected += 1
        if self._rejected >= self._window_size:  # nouvelle batterie / nouveau niveau stable
            self._window = ()
            self._cells = self._fixed_cells
            self._rejected = 0
            return True
        return False

    def update(self, pack_v: float, now: float) -> tuple[VoltageReading | None, AlertEvent | None]:
        if not self._accept(pack_v):
            return None, None
        if not self._cells or pack_v > self._cells * MAX_CELL_V + 0.2:
            self._cells = self._fixed_cells or infer_cells(pack_v)
        self._window = (*self._window, pack_v)[-self._window_size:]
        smoothed = median(self._window)
        reading = VoltageReading(now, smoothed, smoothed / self._cells, self._cells)
        return reading, self._check_alert(reading, now)

    def _check_alert(self, reading: VoltageReading, now: float) -> AlertEvent | None:
        if reading.cell_v >= self._critical:
            self._below_since = None
            return None
        if self._below_since is None:
            self._below_since = now
            return None
        sustained = now - self._below_since >= self._sustain_s
        cooled = self._last_alert is None or now - self._last_alert >= self._cooldown_s
        if not (sustained and cooled):
            return None
        self._last_alert = now
        message = f"Batterie critique, {french_volts(reading.cell_v)} volts par cellule. Atterrissez."
        return AlertEvent(now, reading.cell_v, message)

"""Analyse de la sortie `-progress pipe:1` de FFmpeg et estimation du temps restant."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProgressUpdate:
    out_time_s: float | None
    speed: float | None
    done: bool


class ProgressParser:
    """Accumule les paires clé=valeur ; émet une mise à jour à chaque ligne `progress=`."""

    def __init__(self) -> None:
        self._values: dict[str, str] = {}

    def feed(self, line: str) -> ProgressUpdate | None:
        key, sep, value = line.strip().partition("=")
        if not sep:
            return None
        if key != "progress":
            self._values = {**self._values, key: value.strip()}
            return None
        update = ProgressUpdate(self._out_time(), self._speed(), value.strip() == "end")
        self._values = {}
        return update

    def _out_time(self) -> float | None:
        for key in ("out_time_us", "out_time_ms"):  # les deux sont en microsecondes
            raw = self._values.get(key)
            if raw and raw.lstrip("-").isdigit():
                return max(0.0, int(raw) / 1_000_000)
        return None

    def _speed(self) -> float | None:
        raw = self._values.get("speed", "").rstrip("x").strip()
        try:
            return float(raw)
        except ValueError:
            return None


def estimate_eta(elapsed_s: float, fraction: float) -> float | None:
    if fraction <= 0.01 or elapsed_s <= 0.5:
        return None
    return max(0.0, elapsed_s / fraction * (1.0 - fraction))


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "--:--"
    total = int(round(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"

"""Paramètres applicatifs immuables (dataclasses figées) + persistance JSON validée."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field, fields, is_dataclass, replace
from pathlib import Path
from typing import Any

from .paths import user_data_dir

log = logging.getLogger(__name__)

Rect = tuple[float, float, float, float]  # x, y, w, h normalisés (0..1)

CHOICES: dict[str, tuple[Any, ...]] = {
    "standard": ("PAL", "NTSC"),
    "aspect": ("4:3", "16:9", "source"),
    "deinterlace_mode": ("blend", "bob"),
    "container": ("mp4", "mkv"),
    "resolution": ("native", "1080p"),
    "fps": (50, 60),
    "encoder": ("libx264", "h264_nvenc", "h264_qsv", "h264_amf"),
}

RANGES: dict[str, tuple[float, float]] = {
    "sharpen_amount": (0.0, 3.0),
    "clahe_clip": (0.5, 6.0),
    "bitrate_kbps": (1000, 60000),
    "auto_rec_grace_s": (0.5, 30.0),
    "snow_threshold": (5.0, 80.0),
    "interval_ms": (100, 5000),
    "critical_cell_v": (2.8, 4.2),
    "cell_count": (0, 8),
    "hue_tolerance": (2, 40),
    "sat_min": (0, 255),
    "val_min": (0, 255),
    "enter_threshold": (0.01, 0.95),
    "exit_threshold": (0.0, 0.9),
    "min_lap_s": (0.5, 600.0),
    "tts_rate": (-5, 5),
}

OPTIONAL_TUPLES: dict[str, int] = {"roi": 4, "zone": 4, "target_hsv": 3}


@dataclass(frozen=True)
class LiveSettings:
    device_index: int = 0
    device_name: str = ""
    standard: str = "PAL"
    aspect: str = "4:3"
    smooth_scaling: bool = True
    deinterlace: bool = False
    deinterlace_mode: str = "blend"
    sharpen: bool = False
    sharpen_amount: float = 0.8
    clahe: bool = False
    clahe_clip: float = 2.0
    denoise: bool = False


@dataclass(frozen=True)
class DvrSettings:
    output_dir: str = ""
    container: str = "mp4"
    resolution: str = "native"
    fps: int = 50
    bitrate_kbps: int = 8000
    encoder: str = "libx264"
    record_audio: bool = False
    audio_device: str = ""
    dual_stream: bool = False
    auto_rec: bool = False
    auto_rec_grace_s: float = 3.0
    anti_snow: bool = True
    snow_threshold: float = 22.0


@dataclass(frozen=True)
class OcrSettings:
    enabled: bool = False
    roi: Rect | None = None
    interval_ms: int = 500
    critical_cell_v: float = 3.4
    cell_count: int = 0  # 0 = détection automatique
    tesseract_path: str = ""
    voice_alert: bool = True


@dataclass(frozen=True)
class RaceSettings:
    enabled: bool = False
    target_hsv: tuple[int, int, int] | None = None
    hue_tolerance: int = 12
    sat_min: int = 70
    val_min: int = 50
    zone: Rect | None = None
    enter_threshold: float = 0.20
    exit_threshold: float = 0.06
    min_lap_s: float = 4.0
    announce: bool = True


@dataclass(frozen=True)
class StudioSettings:
    imported_files: tuple[str, ...] = ()
    export_dir: str = ""


@dataclass(frozen=True)
class AppSettings:
    live: LiveSettings = field(default_factory=LiveSettings)
    dvr: DvrSettings = field(default_factory=DvrSettings)
    ocr: OcrSettings = field(default_factory=OcrSettings)
    race: RaceSettings = field(default_factory=RaceSettings)
    studio: StudioSettings = field(default_factory=StudioSettings)
    ffmpeg_path: str = ""
    tts_enabled: bool = True
    tts_rate: int = 1
    guide_expanded: bool = False


# --------------------------------------------------------------------------- validation


def _coerce_optional_tuple(name: str, value: Any) -> tuple | None:
    size = OPTIONAL_TUPLES[name]
    if not isinstance(value, (list, tuple)) or len(value) != size:
        return None
    try:
        if name == "target_hsv":
            return tuple(int(v) for v in value)
        rect = tuple(min(1.0, max(0.0, float(v))) for v in value)
        return rect if rect[2] > 0.005 and rect[3] > 0.005 else None
    except (TypeError, ValueError):
        return None


def _coerce(name: str, default: Any, value: Any) -> Any:
    """Convertit `value` vers le type de `default`, ou renvoie `default` si invalide."""
    if name in OPTIONAL_TUPLES:
        return _coerce_optional_tuple(name, value)
    try:
        if isinstance(default, bool):
            return value if isinstance(value, bool) else default
        if isinstance(default, int):
            result: Any = int(value)
        elif isinstance(default, float):
            result = float(value)
        elif isinstance(default, str):
            result = str(value)
        elif isinstance(default, tuple):
            result = tuple(str(v) for v in value)
        else:
            return default
    except (TypeError, ValueError):
        return default
    if name in CHOICES and result not in CHOICES[name]:
        return default
    if name in RANGES:
        low, high = RANGES[name]
        result = type(result)(min(high, max(low, result)))
    return result


def _build(cls: type, data: Any) -> Any:
    defaults = cls()
    if not isinstance(data, dict):
        return defaults
    values: dict[str, Any] = {}
    for f in fields(cls):
        default = getattr(defaults, f.name)
        if f.name not in data:
            continue
        raw = data[f.name]
        values[f.name] = _build(type(default), raw) if is_dataclass(default) else _coerce(f.name, default, raw)
    return replace(defaults, **values)


def settings_from_dict(data: Any) -> AppSettings:
    return _build(AppSettings, data)


def validated(section: Any) -> Any:
    """Re-valide une section modifiée par l'UI (bornes, choix autorisés)."""
    return _build(type(section), asdict(section))


# --------------------------------------------------------------------------- persistance


class SettingsStore:
    """Détient les paramètres courants ; chaque modification produit un nouvel objet."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or (user_data_dir() / "settings.json")
        self._settings = self._load()

    @property
    def settings(self) -> AppSettings:
        return self._settings

    def update(self, **changes: Any) -> AppSettings:
        cleaned = {k: validated(v) if is_dataclass(v) else v for k, v in changes.items()}
        self._settings = settings_from_dict(asdict(replace(self._settings, **cleaned)))
        return self._settings

    def _load(self) -> AppSettings:
        if not self._path.exists():
            return AppSettings()
        try:
            return settings_from_dict(json.loads(self._path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Paramètres illisibles (%s), valeurs par défaut utilisées", exc)
            return AppSettings()

    def save(self) -> None:
        tmp = self._path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(asdict(self._settings), indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError as exc:
            log.error("Impossible d'enregistrer les paramètres : %s", exc)

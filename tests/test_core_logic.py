"""Tests unitaires : configuration, détection de signal, chrono, tension, couleur."""

from __future__ import annotations

import json

import cv2
import numpy as np
import pytest

from fpv_studio.config import AppSettings, SettingsStore, settings_from_dict
from fpv_studio.core.color_tracker import ColorTarget, color_coverage, sample_hsv
from fpv_studio.core.lap_timer import (
    GateDetector,
    LapTimer,
    format_lap_time,
    spoken_lap_time,
)
from fpv_studio.core.signal_detector import (
    SignalState,
    SignalTracker,
    classify_signal,
    measure_signal,
)
from fpv_studio.core.voltage_monitor import VoltageMonitor, infer_cells, parse_voltage


# ----------------------------------------------------------------------------- config
def test_settings_defaults_when_payload_invalid():
    assert settings_from_dict("garbage") == AppSettings()


def test_settings_clamps_and_rejects_bad_values():
    data = {"live": {"standard": "SECAM", "sharpen_amount": 99}, "dvr": {"fps": 30, "bitrate_kbps": 5}}
    settings = settings_from_dict(data)
    assert settings.live.standard == "PAL"
    assert settings.live.sharpen_amount == 3.0
    assert settings.dvr.fps == 50
    assert settings.dvr.bitrate_kbps == 1000


def test_settings_optional_tuples():
    settings = settings_from_dict({"ocr": {"roi": [0.1, 0.2, 0.3, 0.1]}, "race": {"target_hsv": [5, 200, 200]}})
    assert settings.ocr.roi == (0.1, 0.2, 0.3, 0.1)
    assert settings.race.target_hsv == (5, 200, 200)
    assert settings_from_dict({"ocr": {"roi": [1, 2]}}).ocr.roi is None


def test_settings_store_roundtrip(tmp_path):
    store = SettingsStore(tmp_path / "s.json")
    original = store.settings
    from dataclasses import replace

    updated = store.update(live=replace(store.settings.live, sharpen=True), tts_enabled=False)
    assert original.live.sharpen is False  # l'ancien objet n'est pas muté
    store.save()
    reloaded = SettingsStore(tmp_path / "s.json").settings
    assert reloaded == updated
    assert json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))["tts_enabled"] is False


# ----------------------------------------------------------------------------- signal
def _smooth_frame() -> np.ndarray:
    gradient = np.tile(np.linspace(0, 255, 720, dtype=np.uint8), (576, 1))
    frame = cv2.merge((gradient, np.flipud(gradient), gradient))
    return cv2.GaussianBlur(frame, (0, 0), 2)


def test_snow_is_detected_and_valid_image_is_not():
    rng = np.random.default_rng(0)
    snow = rng.integers(0, 256, (576, 720, 3), dtype=np.uint8)
    assert classify_signal(measure_signal(snow), 22) is SignalState.SNOW
    assert classify_signal(measure_signal(_smooth_frame()), 22) is SignalState.VALID


def test_uniform_blue_screen_is_no_signal():
    blue = np.zeros((576, 720, 3), dtype=np.uint8)
    blue[..., 0] = 200
    assert classify_signal(measure_signal(blue), 22) is SignalState.NO_SIGNAL


def test_signal_tracker_hysteresis():
    tracker = SignalTracker(acquire_s=0.4, release_s=2.0)
    assert tracker.update(True, 0.0) is False
    assert tracker.update(True, 0.5) is True
    assert tracker.update(False, 1.0) is True  # micro-coupure tolérée
    assert tracker.update(True, 1.5) is True
    assert tracker.update(False, 2.0) is True
    assert tracker.update(False, 4.1) is False


# ----------------------------------------------------------------------------- lap timer
def test_gate_detector_triggers_on_exit_after_confirmed_entry():
    detector = GateDetector(enter_threshold=0.2, exit_threshold=0.05, confirm_frames=2)
    sequence = [0.0, 0.1, 0.25, 0.3, 0.4, 0.2, 0.02]
    events = [detector.update(c) for c in sequence]
    assert events == [False, False, False, False, False, False, True]


def test_gate_detector_ignores_single_frame_spike():
    detector = GateDetector(0.2, 0.05, confirm_frames=2)
    assert not any(detector.update(c) for c in (0.5, 0.0, 0.0))


def test_lap_timer_start_laps_best_and_min_lap():
    timer = LapTimer(min_lap_s=3.0)
    assert timer.gate(10.0).kind == "start"
    assert timer.gate(11.0).kind == "ignored"
    first = timer.gate(20.5)
    assert first.kind == "lap" and first.lap.time_s == pytest.approx(10.5) and first.is_best
    second = timer.gate(29.0)
    assert second.lap.number == 2 and second.is_best
    third = timer.gate(40.0)
    assert not third.is_best
    assert timer.best.time_s == pytest.approx(8.5)


def test_lap_formats():
    assert format_lap_time(12.345) == "12.35" or format_lap_time(12.345) == "12.34"
    assert format_lap_time(62.5) == "1:02.50"
    assert spoken_lap_time(12.45) == "12 secondes 45"


# ----------------------------------------------------------------------------- tension
@pytest.mark.parametrize("text,expected", [("16.4V", 16.4), ("B 3,72V", 3.72), ("V", None), ("99.9", None)])
def test_parse_voltage(text, expected):
    assert parse_voltage(text) == expected


def test_infer_cells():
    assert infer_cells(3.8) == 1
    assert infer_cells(16.8) == 4
    assert infer_cells(25.2) == 6


def test_voltage_monitor_alert_requires_sustain_and_cooldown():
    monitor = VoltageMonitor(critical_cell_v=3.4, sustain_s=2.0, cooldown_s=10.0, window=1)
    assert monitor.update(16.4, 0.0)[0].cells == 4
    alerts = [monitor.update(13.2, t)[1] for t in (1.0, 2.0, 3.5, 5.0, 14.0)]
    assert alerts[0] is None and alerts[1] is None
    assert alerts[2] is not None and "3,30" in alerts[2].message
    assert alerts[3] is None
    assert alerts[4] is not None


def test_voltage_monitor_rejects_outliers():
    monitor = VoltageMonitor(critical_cell_v=3.4, window=5)
    for t in range(3):
        monitor.update(16.0, float(t))
    reading, _ = monitor.update(1.6, 4.0)  # OCR a raté le point décimal
    assert reading is None


# ----------------------------------------------------------------------------- couleur
def test_red_color_coverage_with_hue_wraparound():
    frame = np.full((100, 200, 3), 128, dtype=np.uint8)
    frame[:, :100] = (30, 30, 220)  # rouge (BGR)
    hsv = sample_hsv(frame, 0.2, 0.5)
    target = ColorTarget(*hsv, hue_tolerance=10)
    assert color_coverage(frame, target) == pytest.approx(0.5, abs=0.03)
    assert color_coverage(frame, target, zone=(0.5, 0.0, 0.5, 1.0)) == pytest.approx(0.0, abs=0.01)

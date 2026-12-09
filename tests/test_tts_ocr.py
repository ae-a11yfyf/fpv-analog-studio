"""Tests du service vocal (moteur factice) et du pré-traitement OCR."""

from __future__ import annotations

import threading
import time

import cv2
import numpy as np

from fpv_studio.core import tts as tts_module
from fpv_studio.core.voltage_ocr import TesseractReader, find_tesseract, preprocess_osd


def _service_with_fake_speaker(monkeypatch, delay: float = 0.0):
    spoken: list[str] = []
    gate = threading.Event()

    def fake_factory(_rate):
        def speak(text):
            gate.wait(delay)
            spoken.append(text)
        return speak

    monkeypatch.setattr(tts_module.TtsService, "_create_speaker", lambda self: fake_factory(0))
    return tts_module.TtsService(enabled=True), spoken, gate


def _wait_for(predicate, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end and not predicate():
        time.sleep(0.02)


def test_tts_speaks_in_order(monkeypatch):
    service, spoken, _ = _service_with_fake_speaker(monkeypatch)
    service.speak("Top départ !")
    service.speak("Tour 1")
    _wait_for(lambda: len(spoken) == 2)
    assert spoken == ["Top départ !", "Tour 1"]
    service.stop()


def test_tts_disabled_is_silent(monkeypatch):
    service, spoken, _ = _service_with_fake_speaker(monkeypatch)
    service.set_enabled(False)
    service.speak("rien")
    time.sleep(0.2)
    assert spoken == []
    service.stop()


def test_tts_urgent_drops_backlog(monkeypatch):
    service, spoken, gate = _service_with_fake_speaker(monkeypatch, delay=5.0)
    service.speak("en cours")
    time.sleep(0.1)  # le premier message est en train d'être "prononcé"
    for index in range(6):  # file pleine : les excédents sont ignorés sans bloquer
        service.speak(f"tour {index}")
    service.speak("BATTERIE CRITIQUE", urgent=True)
    gate.set()
    _wait_for(lambda: "BATTERIE CRITIQUE" in spoken)
    assert spoken[0] == "en cours" and spoken[1] == "BATTERIE CRITIQUE"
    service.stop()


def test_preprocess_osd_produces_dark_text_on_white():
    region = np.zeros((30, 90, 3), dtype=np.uint8)
    cv2.putText(region, "16.4V", (2, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    binary = preprocess_osd(region)
    assert binary.shape == (30 * 3 + 24, 90 * 3 + 24)
    assert set(np.unique(binary)) <= {0, 255}
    assert np.mean(binary) > 127  # fond majoritairement blanc


def test_tesseract_lookup_and_unavailable_reader(tmp_path, monkeypatch):
    fake = tmp_path / "tesseract.exe"
    fake.write_bytes(b"")
    assert find_tesseract(str(fake)) == str(fake)
    monkeypatch.setattr("fpv_studio.core.voltage_ocr.find_tesseract", lambda _p="": None)
    reader = TesseractReader()
    assert not reader.available
    assert "Tesseract" in reader.unavailable_reason
    assert reader.read_text(np.zeros((10, 10, 3), np.uint8)) == ""

"""Annonces vocales Windows dans un thread dédié (jamais bloquant pour la vidéo).

Moteurs essayés dans l'ordre : SAPI5 via pywin32 (le plus fiable, voix française
choisie si disponible) → pyttsx3 → PowerShell System.Speech.
"""

from __future__ import annotations

import logging
import os
import queue
import threading
from collections.abc import Callable

from .proc import run_hidden

log = logging.getLogger(__name__)

Speaker = Callable[[str], None]
FRENCH_LCID = "40c"


def _sapi_speaker(rate: int) -> Speaker:
    import pythoncom  # type: ignore[import-untyped]
    import win32com.client  # type: ignore[import-untyped]

    pythoncom.CoInitialize()
    voice = win32com.client.Dispatch("SAPI.SpVoice")
    for candidate in voice.GetVoices():
        language = str(candidate.GetAttribute("Language") or "").lower()
        if FRENCH_LCID in language.split(";") or "french" in candidate.GetDescription().lower():
            voice.Voice = candidate
            break
    voice.Rate = rate
    return lambda text: voice.Speak(text)


def _pyttsx3_speaker(rate: int) -> Speaker:
    import pyttsx3  # type: ignore[import-untyped]

    engine = pyttsx3.init()
    for candidate in engine.getProperty("voices"):
        if "french" in (candidate.name or "").lower() or "fr" in str(candidate.languages).lower():
            engine.setProperty("voice", candidate.id)
            break
    engine.setProperty("rate", 180 + rate * 15)

    def speak(text: str) -> None:
        engine.say(text)
        engine.runAndWait()

    return speak


def _powershell_speaker(rate: int) -> Speaker:
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        f"$s.Rate = {int(rate)}; $s.Speak($env:FPV_TTS_TEXT)"
    )

    def speak(text: str) -> None:
        os.environ["FPV_TTS_TEXT"] = text  # texte transmis par variable d'env : pas d'injection
        run_hidden(["powershell", "-NoProfile", "-Command", script], timeout=30)

    return speak


class TtsService:
    def __init__(self, enabled: bool = True, rate: int = 1) -> None:
        self._enabled = enabled
        self._rate = rate
        self._queue: queue.Queue[str | None] = queue.Queue(maxsize=4)
        self._thread = threading.Thread(target=self._run, name="tts", daemon=True)
        self._thread.start()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled

    def speak(self, text: str, urgent: bool = False) -> None:
        if not self._enabled or not text:
            return
        if urgent:
            self._drain()
        try:
            self._queue.put_nowait(text)
        except queue.Full:
            log.debug("File TTS pleine, annonce ignorée : %s", text)

    def stop(self) -> None:
        self._drain()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass

    def _drain(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return

    def _create_speaker(self) -> Speaker | None:
        for factory in (_sapi_speaker, _pyttsx3_speaker, _powershell_speaker):
            try:
                speaker = factory(self._rate)
                log.info("Synthèse vocale : %s", factory.__name__)
                return speaker
            except Exception as exc:  # noqa: BLE001 - on essaie le moteur suivant
                log.info("Moteur TTS %s indisponible : %s", factory.__name__, exc)
        return None

    def _run(self) -> None:
        speaker = self._create_speaker()
        while True:
            text = self._queue.get()
            if text is None:
                return
            if speaker is None:
                continue
            try:
                speaker(text)
            except Exception as exc:  # noqa: BLE001
                log.warning("Annonce vocale échouée : %s", exc)

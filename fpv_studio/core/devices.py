"""Énumération des périphériques DirectShow (cartes d'acquisition UVC, entrées audio).

Les noms proviennent de `ffmpeg -list_devices true -f dshow -i dummy`. L'ordre DirectShow
est le même que celui utilisé par OpenCV avec le backend CAP_DSHOW, ce qui permet
d'associer index OpenCV ↔ nom lisible.
"""

from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass

from .proc import run_hidden

log = logging.getLogger(__name__)

TEST_PATTERN_INDEX = -1


@dataclass(frozen=True)
class Device:
    index: int
    name: str
    kind: str  # "video" | "audio"

    @property
    def label(self) -> str:
        return f"[{self.index}] {self.name}" if self.index >= 0 else self.name


TEST_PATTERN = Device(TEST_PATTERN_INDEX, "Mire de test (simulation, sans matériel)", "video")


def parse_dshow_listing(output: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Analyse la sortie stderr de FFmpeg (ancien et nouveau format)."""
    video: list[str] = []
    audio: list[str] = []
    section: str | None = None
    for line in output.splitlines():
        if "Alternative name" in line:
            continue
        if "DirectShow video devices" in line:
            section = "video"
            continue
        if "DirectShow audio devices" in line:
            section = "audio"
            continue
        tagged = re.search(r'"([^"]+)"\s+\((video|audio|none)\)', line)
        if tagged:
            name, kind = tagged.groups()
            if kind == "video":
                video.append(name)
            elif kind == "audio":
                audio.append(name)
            continue
        plain = re.search(r'\]\s+"([^"]+)"\s*$', line)
        if plain and section:
            (video if section == "video" else audio).append(plain.group(1))
    return tuple(video), tuple(audio)


def list_dshow_devices(ffmpeg: str | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if not ffmpeg:
        return (), ()
    try:
        result = run_hidden([ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"], timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Énumération DirectShow impossible : %s", exc)
        return (), ()
    return parse_dshow_listing(result.stderr)


def probe_opencv_indices(max_index: int = 6) -> tuple[int, ...]:
    """Secours sans FFmpeg : teste les index OpenCV un par un."""
    import cv2

    working: list[int] = []
    for idx in range(max_index):
        cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
        try:
            if cap.isOpened():
                working.append(idx)
        finally:
            cap.release()
    return tuple(working)


def enumerate_video_devices(ffmpeg: str | None) -> tuple[Device, ...]:
    names, _ = list_dshow_devices(ffmpeg)
    if names:
        devices = tuple(Device(i, n, "video") for i, n in enumerate(names))
    else:
        devices = tuple(Device(i, f"Périphérique vidéo {i}", "video") for i in probe_opencv_indices())
    return (*devices, TEST_PATTERN)


def enumerate_audio_devices(ffmpeg: str | None) -> tuple[Device, ...]:
    _, names = list_dshow_devices(ffmpeg)
    return tuple(Device(i, n, "audio") for i, n in enumerate(names))

"""Analyse automatique en arrière-plan : idet (FFmpeg) + échantillonnage d'images (OpenCV)."""

from __future__ import annotations

import logging
import subprocess

import cv2
from PyQt6.QtCore import QThread, pyqtSignal

from ..core.proc import run_hidden
from ..core.signal_detector import SignalState, classify_signal, measure_signal
from ..core.video_analysis import (
    InterlaceReport,
    VideoAnalysis,
    aggregate,
    frame_stats,
    idet_command,
    motion_between,
    parse_idet,
    sample_times,
)

log = logging.getLogger(__name__)

SAMPLE_COUNT = 24
IDET_MAX_S = 20.0
SNOW_THRESHOLD = 22.0


def analyze_video(ffmpeg: str | None, path: str, start: float, end: float) -> VideoAnalysis:
    interlace = InterlaceReport()
    if ffmpeg:
        window = min(IDET_MAX_S, max(0.5, end - start))
        idet_start = start + max(0.0, (end - start - window) / 2)
        try:
            interlace = parse_idet(run_hidden(idet_command(ffmpeg, path, idet_start, window), timeout=180).stderr)
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("idet impossible : %s", exc)
    stats, motions = [], []
    cap = cv2.VideoCapture(path)
    try:
        for t in sample_times(start, end, SAMPLE_COUNT):
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok_a, first = cap.read()
            ok_b, second = cap.read()
            if not ok_a or first is None:
                continue
            if classify_signal(measure_signal(first), SNOW_THRESHOLD) is not SignalState.VALID:
                continue  # neige / écran bleu : ne doit pas fausser le diagnostic
            stats.append(frame_stats(first))
            if ok_b and second is not None:
                motions.append(motion_between(first, second))
    finally:
        cap.release()
    return aggregate(interlace, stats, motions)


class AnalysisJob(QThread):
    succeeded = pyqtSignal(object)  # VideoAnalysis
    failed = pyqtSignal(str)

    def __init__(self, ffmpeg: str | None, path: str, start: float, end: float) -> None:
        super().__init__()
        self._args = (ffmpeg, path, start, end)

    def run(self) -> None:
        try:
            self.succeeded.emit(analyze_video(*self._args))
        except Exception as exc:  # noqa: BLE001 - une exception non gérée dans un QThread fermerait l'appli
            log.exception("Analyse échouée")
            self.failed.emit(f"Analyse impossible : {exc}")

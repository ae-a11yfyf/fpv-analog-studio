"""Lecture des métadonnées vidéo (ffprobe, sinon OpenCV)."""

from __future__ import annotations

import json
import logging
import subprocess
from dataclasses import dataclass
from fractions import Fraction

from .proc import run_hidden

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class MediaInfo:
    path: str
    duration_s: float
    fps: float
    width: int
    height: int
    has_audio: bool


def parse_rate(rate: str | None) -> float:
    if not rate or rate in ("0/0", "0"):
        return 0.0
    try:
        return float(Fraction(rate))
    except (ValueError, ZeroDivisionError):
        return 0.0


def parse_ffprobe_json(path: str, payload: str) -> MediaInfo | None:
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return None
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        return None
    fps = parse_rate(video.get("avg_frame_rate")) or parse_rate(video.get("r_frame_rate")) or 25.0
    duration = float(data.get("format", {}).get("duration") or video.get("duration") or 0.0)
    return MediaInfo(
        path=path,
        duration_s=duration,
        fps=fps,
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
    )


def _probe_with_opencv(path: str) -> MediaInfo | None:
    import cv2

    cap = cv2.VideoCapture(path)
    try:
        if not cap.isOpened():
            return None
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
        return MediaInfo(
            path=path,
            duration_s=frames / fps if fps else 0.0,
            fps=fps,
            width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
            height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            has_audio=False,
        )
    finally:
        cap.release()


def probe_media(path: str, ffprobe: str | None) -> MediaInfo | None:
    if ffprobe:
        try:
            result = run_hidden(
                [ffprobe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path], timeout=20
            )
            info = parse_ffprobe_json(path, result.stdout)
            if info:
                return info
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("ffprobe a échoué sur %s : %s", path, exc)
    return _probe_with_opencv(path)

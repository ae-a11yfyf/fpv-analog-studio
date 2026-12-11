"""Détection des outils IA GPU installés par scripts/get_ai_tools.ps1 (rife, realesrgan)."""

from __future__ import annotations

import shutil
from pathlib import Path

from ..core.ffmpeg_pipeline import AiTools
from ..paths import tools_dir

RIFE_MODEL_PREFERENCE = ("rife-v4.6", "rife-v4.15-lite", "rife-v4.15", "rife-v4")


def _find_exe(folder: Path, name: str) -> Path | None:
    exe = folder / name
    if exe.exists():
        return exe
    on_path = shutil.which(name)
    return Path(on_path) if on_path else None


def find_rife() -> tuple[str, str] | None:
    exe = _find_exe(tools_dir() / "rife", "rife-ncnn-vulkan.exe")
    if exe is None:
        return None
    for model in RIFE_MODEL_PREFERENCE:  # -n (nb d'images libre) exige un modèle v4
        if (exe.parent / model).is_dir():
            return str(exe), str(exe.parent / model)
    return None


def find_realesrgan() -> tuple[str, str] | None:
    exe = _find_exe(tools_dir() / "realesrgan", "realesrgan-ncnn-vulkan.exe")
    if exe is None or not (exe.parent / "models").is_dir():
        return None
    return str(exe), str(exe.parent / "models")


def detect_ai_tools() -> AiTools:
    rife, sr = find_rife(), find_realesrgan()
    return AiTools(
        rife_exe=rife[0] if rife else None,
        rife_model=rife[1] if rife else None,
        sr_exe=sr[0] if sr else None,
        sr_models=sr[1] if sr else None,
    )

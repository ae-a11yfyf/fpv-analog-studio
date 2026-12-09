"""Détection optionnelle de RIFE (rife-ncnn-vulkan, interpolation IA sur GPU Vulkan)."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from ..paths import tools_dir


@dataclass(frozen=True)
class RifeInstall:
    exe: str
    model_dir: str


def find_rife() -> RifeInstall | None:
    roots = [tools_dir() / "rife"]
    on_path = shutil.which("rife-ncnn-vulkan")
    if on_path:
        roots.append(Path(on_path).parent)
    for root in roots:
        exe = root / "rife-ncnn-vulkan.exe"
        if not exe.exists():
            continue
        models = sorted((p for p in root.glob("rife-v4*") if p.is_dir()), reverse=True)
        if models:
            return RifeInstall(str(exe), str(models[0]))
    return None

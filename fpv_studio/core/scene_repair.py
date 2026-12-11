"""Protection des coupures de scène après RIFE.

`rife-ncnn-vulkan -n N` produit l'image i (0-based) entre les sources
sx = floor(i·count/N) et sx+1, au temps fx = partie fractionnaire (calcul en float32,
reproduit ici à l'identique). Une image générée « à cheval » sur une coupure détectée
par `scdet` (changement de plan, parasite analogique) est remplacée par la source la
plus proche : aucune image fantôme mélangeant deux plans. Les images à fx = 0 sont
recopiées depuis la source : les originaux restent strictement intacts.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import numpy as np

_FRAME_RE = re.compile(r"^frame:(\d+)\b")


@dataclass(frozen=True)
class RifeSample:
    source: int   # indice 0-based de la première source
    t: float      # instant d'interpolation entre source et source+1


def rife_mapping(count: int, numframe: int) -> tuple[RifeSample, ...]:
    """Reproduction exacte de la boucle de rife-ncnn-vulkan (src/main.cpp)."""
    if count < 2 or numframe < 1:
        return ()
    scale = count / numframe
    samples = []
    for i in range(numframe):
        fx = np.float32(i * scale)
        sx = int(np.floor(fx))
        frac = float(fx - np.float32(sx))
        if sx < 0:
            sx, frac = 0, 0.0
        if sx >= count - 1:
            sx, frac = count - 2, 1.0
        samples.append(RifeSample(sx, frac))
    return tuple(samples)


def parse_scene_cuts(text: str) -> frozenset[int]:
    """Indices 0-based des PREMIÈRES images de chaque nouveau plan (sortie metadata de scdet)."""
    cuts = set()
    lines = text.splitlines()
    for index, line in enumerate(lines):
        match = _FRAME_RE.match(line.strip())
        if match and index + 1 < len(lines) and "lavfi.scd.time" in lines[index + 1]:
            cuts.add(int(match.group(1)))
    return frozenset(cuts)


@dataclass(frozen=True)
class RepairDecision:
    output_index: int
    source_index: int  # source à recopier à la place de l'image générée


def plan_repairs(samples: tuple[RifeSample, ...], cuts: frozenset[int]) -> tuple[RepairDecision, ...]:
    decisions = []
    for index, sample in enumerate(samples):
        if sample.t <= 1e-6:
            decisions.append(RepairDecision(index, sample.source))  # original exact
        elif sample.t >= 1.0 - 1e-6:
            decisions.append(RepairDecision(index, sample.source + 1))
        elif sample.source + 1 in cuts:  # l'intervalle traverse une coupure
            nearest = sample.source if sample.t < 0.5 else sample.source + 1
            decisions.append(RepairDecision(index, nearest))
    return tuple(decisions)


def repair_scene_cuts(frames_in: str, frames_out: str, scenes_file: str) -> int:
    """Applique les remplacements ; renvoie le nombre d'images générées écartées (coupures)."""
    sources = sorted(Path(frames_in).glob("*.png"))
    outputs = sorted(Path(frames_out).glob("*.png"))
    scenes = Path(scenes_file)
    cuts = parse_scene_cuts(scenes.read_text(encoding="utf-8", errors="replace")) if scenes.exists() else frozenset()
    samples = rife_mapping(len(sources), len(outputs))
    decisions = plan_repairs(samples, cuts)
    for decision in decisions:
        shutil.copyfile(sources[decision.source_index], outputs[decision.output_index])
    return sum(1 for d in decisions if 1e-6 < samples[d.output_index].t < 1.0 - 1e-6)

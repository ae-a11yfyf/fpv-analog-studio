"""Résolution des chemins, en mode source comme en exécutable PyInstaller (onedir)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "FPV Analog Studio"
APP_SLUG = "FPVAnalogStudio"
VIDEO_EXTENSIONS = (".mp4", ".mkv", ".mov", ".avi", ".ts", ".m4v")


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    """Dossier de l'exécutable (frozen) ou racine du projet (source)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundle_root() -> Path:
    """Dossier des données embarquées par PyInstaller (_internal) ou racine projet."""
    return Path(getattr(sys, "_MEIPASS", app_root()))


def assets_dir() -> Path:
    return bundle_root() / "assets"


def tools_dir() -> Path:
    """Dossier `tools/` à côté de l'exe : ffmpeg, tesseract, rife (optionnels)."""
    return app_root() / "tools"


def user_data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    path = Path(base) / APP_SLUG
    path.mkdir(parents=True, exist_ok=True)
    return path


def render_temp_dir() -> Path:
    """Images temporaires du Studio : stockage LOCAL (jamais dans le profil itinérant)."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
    path = Path(base) / APP_SLUG / "render_tmp"
    path.mkdir(parents=True, exist_ok=True)
    return path


def purge_render_temp() -> int:
    """Au démarrage : supprime les images laissées par un rendu interrompu (crash, coupure)."""
    import shutil

    removed = 0
    for leftover in render_temp_dir().iterdir():
        shutil.rmtree(leftover, ignore_errors=True)
        removed += 1
    return removed


def default_videos_dir() -> Path:
    path = Path.home() / "Videos" / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_dir(path: str | Path) -> Path:
    resolved = Path(path).expanduser()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved

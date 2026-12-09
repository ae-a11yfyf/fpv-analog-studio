"""OCR léger de la tension affichée dans l'OSD Betaflight (Tesseract via pytesseract).

Seule la petite zone choisie par l'utilisateur est analysée, en liste blanche de
caractères (chiffres, point, V) et en mode « une ligne » : ~30-80 ms par lecture,
exécutée dans un thread dédié → aucun impact sur l'affichage live.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

import cv2
import numpy as np

from ..paths import tools_dir

log = logging.getLogger(__name__)

TESSERACT_CONFIG = "--psm 7 -c tessedit_char_whitelist=0123456789.V"


def find_tesseract(custom_path: str = "") -> str | None:
    candidates = [
        custom_path,
        str(tools_dir() / "tesseract" / "tesseract.exe"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tesseract-OCR", "tesseract.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR", "tesseract.exe"),
        shutil.which("tesseract") or "",
    ]
    return next((c for c in candidates if c and Path(c).exists()), None)


def preprocess_osd(region: np.ndarray, scale: int = 3) -> np.ndarray:
    """Texte OSD blanc à contour noir → texte noir sur fond blanc, agrandi et binarisé."""
    gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY) if region.ndim == 3 else region
    big = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    big = cv2.GaussianBlur(big, (3, 3), 0)
    _, binary = cv2.threshold(big, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    if np.mean(binary) < 127:  # majorité sombre → le texte est clair : on inverse
        binary = cv2.bitwise_not(binary)
    return cv2.copyMakeBorder(binary, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)


class TesseractReader:
    def __init__(self, custom_path: str = "") -> None:
        self._exe = find_tesseract(custom_path)
        self._module = None
        if self._exe:
            try:
                import pytesseract  # type: ignore[import-untyped]

                pytesseract.pytesseract.tesseract_cmd = self._exe
                self._module = pytesseract
            except ImportError:
                log.warning("pytesseract non installé")

    @property
    def available(self) -> bool:
        return self._module is not None

    @property
    def unavailable_reason(self) -> str:
        if not self._exe:
            return "Tesseract introuvable (winget install UB-Mannheim.TesseractOCR)"
        return "Module pytesseract manquant (pip install pytesseract)"

    def read_text(self, region: np.ndarray) -> str:
        if not self._module or region.size == 0:
            return ""
        try:
            return self._module.image_to_string(preprocess_osd(region), config=TESSERACT_CONFIG).strip()
        except Exception as exc:  # noqa: BLE001 - erreurs Tesseract variées, non bloquantes
            log.debug("Lecture OCR échouée : %s", exc)
            return ""

"""Configuration du journal applicatif (fichier tournant dans %APPDATA%)."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from .paths import user_data_dir


def setup_logging(level: int = logging.INFO) -> None:
    log_file = user_data_dir() / "app.log"
    handler = RotatingFileHandler(log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(level)
    root.addHandler(handler)
    console = logging.StreamHandler()
    console.setLevel(logging.WARNING)
    root.addHandler(console)

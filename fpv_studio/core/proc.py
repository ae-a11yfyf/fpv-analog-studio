"""Lancement de sous-processus sans fenêtre console (indispensable dans l'exe windowed)."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence
from typing import Any

CREATE_NO_WINDOW = 0x08000000


def _creation_flags() -> int:
    return CREATE_NO_WINDOW if sys.platform == "win32" else 0


def run_hidden(args: Sequence[str], timeout: float = 20.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(args),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        creationflags=_creation_flags(),
        check=False,
    )


def popen_hidden(args: Sequence[str], **kwargs: Any) -> subprocess.Popen:
    kwargs.setdefault("creationflags", _creation_flags())
    return subprocess.Popen(list(args), **kwargs)

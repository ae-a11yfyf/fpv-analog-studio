"""Retrait sûr des QThread : on ne libère JAMAIS un thread encore actif.

Qt interrompt le processus (« QThread: Destroyed while thread is still running ») si
l'objet Python d'un thread en cours est collecté. Un thread qui ne s'arrête pas dans
le délai imparti (ouverture DirectShow lente, Tesseract, fichier OneDrive en ligne…)
est donc conservé ici jusqu'à son signal `finished`.
"""

from __future__ import annotations

import time

from PyQt6.QtCore import QThread

_retiring: set[QThread] = set()


def stop_or_retire(thread: QThread, timeout_ms: int = 3000) -> None:
    if thread.wait(timeout_ms) or not thread.isRunning():
        return
    _retiring.add(thread)
    thread.finished.connect(lambda t=thread: _retiring.discard(t))


def wait_all_retired(timeout_s: float = 15.0) -> None:
    deadline = time.perf_counter() + timeout_s
    for thread in tuple(_retiring):
        remaining_ms = int(max(0.0, deadline - time.perf_counter()) * 1000)
        if thread.wait(max(100, remaining_ms)):
            _retiring.discard(thread)

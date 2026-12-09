"""Exécution d'un plan de rendu en arrière-plan (QThread) avec progression globale et ETA."""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal

from ..core.ffmpeg_pipeline import RenderPlan, RenderStep
from ..core.ffmpeg_progress import ProgressParser, estimate_eta
from ..core.proc import popen_hidden

log = logging.getLogger(__name__)


class RenderCancelled(Exception):
    pass


class RenderJob(QThread):
    progress = pyqtSignal(float, object, str)  # fraction globale, ETA (s|None), libellé
    log_line = pyqtSignal(str)
    succeeded = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, plan: RenderPlan) -> None:
        super().__init__()
        self._plan = plan
        self._cancel = threading.Event()
        self._proc_lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._started = 0.0

    def cancel(self) -> None:
        with self._proc_lock:  # évite d'annuler le processus précédent pendant un changement d'étape
            self._cancel.set()
            proc = self._proc
            if proc and proc.poll() is None:
                proc.kill()

    def run(self) -> None:
        Path(self._plan.work_dir).mkdir(parents=True, exist_ok=True)
        for sub in ("frames_in", "frames_out"):
            Path(self._plan.work_dir, sub).mkdir(exist_ok=True)
        total_weight = sum(step.weight for step in self._plan.steps) or 1.0
        done_weight = 0.0
        self._started = time.perf_counter()
        try:
            for step in self._plan.steps:
                self.log_line.emit(f"▶ {step.label}")
                self._run_step(step, done_weight / total_weight, step.weight / total_weight)
                done_weight += step.weight
            self.progress.emit(1.0, 0.0, "Terminé")
            self.succeeded.emit(self._plan.output)
        except RenderCancelled:
            self.failed.emit("Rendu annulé.")
            Path(self._plan.output).unlink(missing_ok=True)
        except (OSError, RuntimeError) as exc:
            log.exception("Rendu échoué")
            self.failed.emit(str(exc))
        finally:
            shutil.rmtree(self._plan.work_dir, ignore_errors=True)

    def _emit(self, base: float, span: float, local: float, label: str) -> None:
        fraction = min(1.0, base + span * max(0.0, min(1.0, local)))
        self.progress.emit(fraction, estimate_eta(time.perf_counter() - self._started, fraction), label)

    def _run_step(self, step: RenderStep, base: float, span: float) -> None:
        errors: deque[str] = deque(maxlen=25)
        # stdout n'est lu que pour FFmpeg (-progress) ; un outil externe bavard bloquerait sur un pipe plein.
        stdout = subprocess.PIPE if step.kind == "ffmpeg" else subprocess.DEVNULL
        with self._proc_lock:
            if self._cancel.is_set():
                raise RenderCancelled
            self._proc = popen_hidden(step.args, cwd=step.cwd, stdin=subprocess.DEVNULL, stdout=stdout,
                                      stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        threading.Thread(target=self._drain, args=(self._proc, errors), daemon=True).start()
        if step.kind == "ffmpeg":
            self._follow_ffmpeg(step, base, span)
        else:
            self._follow_external(step, base, span)
        code = self._proc.wait()
        if self._cancel.is_set():
            raise RenderCancelled
        if code != 0:
            detail = "\n".join(errors) or f"code de sortie {code}"
            raise RuntimeError(f"Échec de l'étape « {step.label} » :\n{detail[-2000:]}")

    def _drain(self, proc: subprocess.Popen, errors: deque[str]) -> None:
        assert proc.stderr is not None
        for line in iter(proc.stderr.readline, ""):
            text = line.strip()
            if text:
                errors.append(text)
                self.log_line.emit(text)

    def _follow_ffmpeg(self, step: RenderStep, base: float, span: float) -> None:
        assert self._proc and self._proc.stdout
        parser = ProgressParser()
        for line in iter(self._proc.stdout.readline, ""):
            update = parser.feed(line)
            if update is None:
                continue
            if update.done:
                self._emit(base, span, 1.0, step.label)
            elif update.out_time_s is not None and step.expected_duration_s > 0:
                speed = f" — {update.speed:.2f}x" if update.speed else ""
                self._emit(base, span, update.out_time_s / step.expected_duration_s, f"{step.label}{speed}")

    def _follow_external(self, step: RenderStep, base: float, span: float) -> None:
        assert self._proc
        folder = Path(step.progress_dir) if step.progress_dir else None
        while self._proc.poll() is None:
            if folder and step.progress_total:
                count = sum(1 for _ in folder.glob("*.png"))
                self._emit(base, span, count / step.progress_total, f"{step.label} — {count}/{step.progress_total}")
            time.sleep(0.5)

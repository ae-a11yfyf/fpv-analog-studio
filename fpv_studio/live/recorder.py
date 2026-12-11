"""Enregistreur DVR multithreadé : cadenceur à FPS fixe → FFmpeg (stdin rawvideo).

- Le thread de capture ne fait que déposer une référence (`push`) : coût ~0.
- Le cadenceur écrit exactement `fps` images/s (duplique si la carte est plus lente,
  rattrape si l'encodeur a pris du retard) → durée exacte et audio synchronisé.
- Anti-neige : une image classée neige/sans signal est remplacée par la dernière
  image valide (le fichier ne contient jamais de neige saturée).
"""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path

import cv2
import numpy as np
from PyQt6.QtCore import QObject, pyqtSignal

from ..core.dvr_command import RecordSpec, build_record_command
from ..core.proc import popen_hidden
from ..core.signal_detector import SignalState
from .capture_worker import FramePacket

log = logging.getLogger(__name__)


class FfmpegStream:
    def __init__(self, spec: RecordSpec) -> None:
        self.spec = spec
        self._errors: deque[str] = deque(maxlen=30)
        self._proc = popen_hidden(build_record_command(spec), stdin=subprocess.PIPE,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        threading.Thread(target=self._drain_stderr, name="ffmpeg-stderr", daemon=True).start()

    def _drain_stderr(self) -> None:
        assert self._proc.stderr is not None
        for raw in iter(self._proc.stderr.readline, b""):
            self._errors.append(raw.decode("utf-8", "replace").strip())

    @property
    def error_tail(self) -> str:
        return "\n".join(line for line in self._errors if line)[-1500:]

    def write(self, frame: np.ndarray) -> None:
        if frame.shape[1] != self.spec.width or frame.shape[0] != self.spec.height:
            frame = cv2.resize(frame, (self.spec.width, self.spec.height), interpolation=cv2.INTER_LINEAR)
        assert self._proc.stdin is not None
        self._proc.stdin.write(memoryview(np.ascontiguousarray(frame)).cast("B"))

    def kill(self) -> None:
        if self._proc.poll() is None:
            self._proc.kill()

    def close(self, timeout: float = 20.0) -> int:
        try:
            if self._proc.stdin:
                self._proc.stdin.close()
        except OSError:
            pass
        try:
            return self._proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            return -1


@dataclass(frozen=True)
class RecordingPlan:
    main: RecordSpec
    raw: RecordSpec | None
    anti_snow: bool


class _Session:
    """État propre à UN enregistrement : un arrêt/redémarrage rapide ne mélange jamais deux sessions."""

    def __init__(self, plan: RecordingPlan, streams: tuple[FfmpegStream, ...]) -> None:
        self.plan = plan
        self.streams = streams
        self.stop = threading.Event()
        self.started_at = time.perf_counter()
        self.frames = 0
        self.thread: threading.Thread | None = None


class Recorder(QObject):
    recording_changed = pyqtSignal(bool)
    error = pyqtSignal(str)
    finalized = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self._latest: FramePacket | None = None
        self._lock = threading.Lock()
        self._session: _Session | None = None
        self._finalizers: set[threading.Thread] = set()

    # -- état
    @property
    def recording(self) -> bool:
        return self._session is not None

    @property
    def elapsed_s(self) -> float:
        session = self._session
        return time.perf_counter() - session.started_at if session else 0.0

    @property
    def frames_written(self) -> int:
        session = self._session
        return session.frames if session else 0

    @property
    def output_paths(self) -> tuple[str, ...]:
        session = self._session
        return tuple(s.spec.output for s in session.streams) if session else ()

    def bytes_on_disk(self) -> int:
        total = 0
        for path in self.output_paths:
            try:
                total += Path(path).stat().st_size
            except OSError:
                pass
        return total

    # -- API
    def push(self, packet: FramePacket) -> None:
        self._latest = packet

    def start(self, plan: RecordingPlan) -> None:
        with self._lock:
            if self._session is not None:
                return
            specs = (plan.main,) if plan.raw is None else (plan.main, replace(plan.raw, audio_device=None))
            streams: list[FfmpegStream] = []
            try:
                for spec in specs:
                    streams.append(FfmpegStream(spec))
            except OSError as exc:
                for stream in streams:
                    stream.kill()
                raise RuntimeError(f"Impossible de lancer FFmpeg : {exc}") from exc
            session = _Session(plan, tuple(streams))
            session.thread = threading.Thread(target=self._pace_loop, args=(session,), name="dvr-pacer", daemon=True)
            self._session = session
            session.thread.start()
        self.recording_changed.emit(True)
        log.info("Enregistrement démarré : %s", self.output_paths)

    def stop(self) -> None:
        """Non bloquant : la finalisation (vidage FFmpeg) se fait dans un thread séparé."""
        self._end_session(None)

    def wait_finalized(self, timeout: float = 25.0) -> None:
        """Appelé à la fermeture : garantit qu'aucun FFmpeg ne reste orphelin."""
        deadline = time.perf_counter() + timeout
        for thread in tuple(self._finalizers):
            thread.join(max(0.1, deadline - time.perf_counter()))

    def _end_session(self, expected: _Session | None) -> None:
        with self._lock:  # stop() peut venir de l'UI ou du cadenceur (erreur d'écriture)
            session = self._session
            if session is None or (expected is not None and session is not expected):
                return
            session.stop.set()
            self._session = None
            finalizer = threading.Thread(target=self._finalize, args=(session,), name="dvr-finalize", daemon=True)
            self._finalizers.add(finalizer)
        self.recording_changed.emit(False)
        finalizer.start()

    def _finalize(self, session: _Session) -> None:
        try:
            if session.thread:
                session.thread.join(timeout=5)
                if session.thread.is_alive():  # bloqué dans stdin.write : on débloque en tuant FFmpeg
                    for stream in session.streams:
                        stream.kill()
                    session.thread.join(timeout=5)
            codes = [stream.close() for stream in session.streams]
            failed = [s for s, code in zip(session.streams, codes, strict=True) if code not in (0, 255)]
            if failed:
                self.error.emit(f"FFmpeg a signalé une erreur à la finalisation :\n{failed[0].error_tail}")
            self.finalized.emit(session.streams[0].spec.output if session.streams else "")
            log.info("Enregistrement finalisé (codes %s)", codes)
        finally:
            self._finalizers.discard(threading.current_thread())

    # -- cadenceur
    def _pace_loop(self, session: _Session) -> None:
        period = 1.0 / session.plan.main.fps
        next_tick = time.perf_counter()
        last_good: FramePacket | None = None
        while not session.stop.is_set():
            now = time.perf_counter()
            if now < next_tick:
                time.sleep(min(next_tick - now, 0.004))
                continue
            packet = self._latest
            if packet is not None:
                if packet.state is SignalState.VALID or not session.plan.anti_snow:
                    last_good = packet
                if not self._write(session, last_good or packet):
                    return
            next_tick += period
            if time.perf_counter() - next_tick > 1.0:  # retard énorme : on recale l'horloge
                next_tick = time.perf_counter()

    def _write(self, session: _Session, packet: FramePacket) -> bool:
        try:
            session.streams[0].write(packet.processed)
            if len(session.streams) > 1:
                session.streams[1].write(packet.raw)
            session.frames += 1
            return True
        except (OSError, ValueError) as exc:
            if session.stop.is_set():
                return False  # arrêt demandé pendant l'écriture : pas une erreur
            log.error("Écriture DVR impossible : %s", exc)
            self.error.emit(f"L'encodeur FFmpeg s'est arrêté : {exc}\n{session.streams[0].error_tail}")
            self._end_session(session)
            return False

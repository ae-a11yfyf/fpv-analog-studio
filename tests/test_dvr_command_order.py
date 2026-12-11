"""Non-régression : ordre exact des arguments de la commande FFmpeg du DVR.

Bug corrigé : `-thread_queue_size` est devenue une option « output-only » dans les builds
FFmpeg master (fin 2026) ; placée avant `-i pipe:0` elle faisait échouer l'enregistrement
(« cannot be applied to input url pipe:0 »).
"""

from __future__ import annotations

import pytest

from fpv_studio.core.dvr_command import RecordSpec, build_record_command
from fpv_studio.core.ffmpeg_locator import find_ffmpeg, parse_input_options
from fpv_studio.core.proc import run_hidden

HEAD = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
VIDEO_INPUT = ["-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "720x576", "-framerate", "50", "-i", "pipe:0"]
VIDEO_OUTPUT = ["-map", "0:v:0", "-vf", "setsar=16/15", "-c:v", "libx264", "-preset", "veryfast",
                "-b:v", "8000k", "-maxrate", "12000k", "-bufsize", "16000k", "-g", "100", "-pix_fmt", "yuv420p"]
AUDIO_OUTPUT = ["-map", "1:a:0", "-c:a", "aac", "-b:a", "160k", "-af", "aresample=async=1", "-shortest"]
MP4_FLAGS = ["-movflags", "+frag_keyframe+empty_moov+default_base_moof", "-flush_packets", "1"]


def _spec(**changes) -> RecordSpec:
    return RecordSpec(**{"ffmpeg": "ffmpeg", "output": "out.mp4", "width": 720, "height": 576, "fps": 50,
                         **changes})


def test_exact_order_video_only():
    assert build_record_command(_spec()) == [*HEAD, *VIDEO_INPUT, *VIDEO_OUTPUT, *MP4_FLAGS, "out.mp4"]


def test_exact_order_with_audio_and_input_queue_supported():
    cmd = build_record_command(_spec(audio_device="Micro USB", input_thread_queue=True))
    audio_input = ["-f", "dshow", "-thread_queue_size", "1024", "-audio_buffer_size", "50", "-i", "audio=Micro USB"]
    assert cmd == [*HEAD, *VIDEO_INPUT, *audio_input, *VIDEO_OUTPUT, *AUDIO_OUTPUT, *MP4_FLAGS, "out.mp4"]


def test_exact_order_with_audio_when_input_queue_unsupported():
    cmd = build_record_command(_spec(audio_device="Micro USB", input_thread_queue=False))
    audio_input = ["-f", "dshow", "-audio_buffer_size", "50", "-i", "audio=Micro USB"]
    assert cmd == [*HEAD, *VIDEO_INPUT, *audio_input, *VIDEO_OUTPUT, *AUDIO_OUTPUT, *MP4_FLAGS, "out.mp4"]


@pytest.mark.parametrize("audio", [None, "Micro USB"])
@pytest.mark.parametrize("queue", [True, False])
def test_input_options_always_precede_their_input(audio, queue):
    cmd = build_record_command(_spec(audio_device=audio, input_thread_queue=queue))
    input_positions = [i for i, arg in enumerate(cmd) if arg == "-i"]
    last_input = input_positions[-1]
    assert cmd[input_positions[0] + 1] == "pipe:0"  # la vidéo est toujours l'entrée 0
    assert cmd.index("-map") > last_input  # aucune option de sortie avant la dernière entrée
    input_flags = ("-thread_queue_size", "-f", "-framerate", "-audio_buffer_size", "-pix_fmt")
    for position, arg in enumerate(cmd):
        if arg in input_flags and position < last_input:
            assert any(i > position for i in input_positions), f"{arg} sans -i à suivre"
    assert "-thread_queue_size" not in cmd[: input_positions[0]]  # jamais sur le pipe vidéo


MASTER_HELP = """Advanced per-file options (input and output):
-bitexact           bitexact mode
Advanced per-file options (input-only):
-itsoffset offset   set the input ts offset
Per-file options (output-only):
-t duration         stop transcoding after specified duration
Advanced per-file options (output-only):
-thread_queue_size  set the maximum number of queued packets per stream on the muxer
"""

STABLE_HELP = """Advanced per-file options (input and output):
-bitexact           bitexact mode
-thread_queue_size  set the maximum number of queued packets from the demuxer
Per-file options (output-only):
-t duration         stop transcoding after specified duration
"""


def test_parse_input_options_detects_output_only_thread_queue():
    assert "thread_queue_size" not in parse_input_options(MASTER_HELP)
    assert {"bitexact", "itsoffset"} <= parse_input_options(MASTER_HELP)
    assert "thread_queue_size" in parse_input_options(STABLE_HELP)
    assert "t" not in parse_input_options(STABLE_HELP)


FFMPEG = find_ffmpeg()


@pytest.mark.skipif(FFMPEG is None, reason="FFmpeg indisponible")
def test_installed_ffmpeg_accepts_generated_audio_command(tmp_path):
    """Le FFmpeg réellement installé ne doit jamais rejeter nos options d'entrée.

    Le périphérique audio est volontairement inexistant : FFmpeg échoue à l'ouverture du
    périphérique, ce qui prouve que l'analyse des options (étape précédente) a réussi.
    """
    queue = FFMPEG.supports_input_option("thread_queue_size")
    spec = RecordSpec(FFMPEG.ffmpeg, str(tmp_path / "o.mkv"), 720, 576, 50, container="mkv",
                      audio_device="__peripherique_inexistant__", input_thread_queue=queue)
    result = run_hidden(build_record_command(spec), timeout=30)
    assert "cannot be applied to input url" not in result.stderr
    assert "Error parsing options" not in result.stderr

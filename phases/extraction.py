"""
phases/extraction.py — Phase 0: Audio Extraction.

Extracts the audio track from a video file into a high-quality
mono PCM WAV at the configured sample rate (16 kHz by default).
"""

from __future__ import annotations

import logging
from pathlib import Path

import ffmpeg  # ffmpeg-python

from config import AUDIO_CHANNELS, AUDIO_CODEC, SAMPLE_RATE

logger = logging.getLogger(__name__)


def extract_audio(
    video_path: Path,
    output_wav: Path,
    sample_rate: int = SAMPLE_RATE,
) -> Path:
    """
    Extract audio from *video_path* and write a WAV to *output_wav*.

    Parameters
    ----------
    video_path : Path
        Absolute path to the source ``.mp4`` file.
    output_wav : Path
        Destination path for the extracted ``.wav``.
    sample_rate : int
        Target sample rate (default 16 000 Hz).

    Returns
    -------
    Path
        The *output_wav* path (for chaining convenience).

    Raises
    ------
    FileNotFoundError
        If *video_path* does not exist.
    RuntimeError
        If ffmpeg exits with a non-zero return code.
    """
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    output_wav.parent.mkdir(parents=True, exist_ok=True)

    logger.info(
        "Phase 0 — extracting audio: %s → %s  (sr=%d, mono, %s)",
        video_path.name,
        output_wav.name,
        sample_rate,
        AUDIO_CODEC,
    )

    try:
        (
            ffmpeg
            .input(str(video_path))
            .output(
                str(output_wav),
                ar=sample_rate,
                ac=AUDIO_CHANNELS,
                acodec=AUDIO_CODEC,
            )
            .overwrite_output()
            .run(capture_stdout=True, capture_stderr=True)
        )
    except ffmpeg.Error as exc:
        stderr_text = exc.stderr.decode("utf-8", errors="replace") if exc.stderr else ""
        logger.error("ffmpeg failed:\n%s", stderr_text)
        raise RuntimeError(
            f"Audio extraction failed for {video_path.name}"
        ) from exc

    size_mb = output_wav.stat().st_size / (1024 * 1024)
    logger.info(
        "Phase 0 — extraction complete: %s (%.2f MB)",
        output_wav.name,
        size_mb,
    )
    return output_wav

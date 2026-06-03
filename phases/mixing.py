"""
phases/mixing.py — Phase 5b: Audio Mixing & Video Muxing.

1. Creates a per-sample gain envelope that *ducks* the background
   audio to 85 % amplitude whenever speech is active, with smooth
   50 ms crossfades to avoid clicks.

2. Overlays all time-aligned TTS segments on top of the ducked
   background.

3. Muxes the final mixed audio back with the original video frames
   using ffmpeg-python (``vcodec='copy'`` — no re-encoding of video).
"""

from __future__ import annotations

import logging
from pathlib import Path

import ffmpeg  # ffmpeg-python
import librosa
import numpy as np
import soundfile as sf

from config import (
    BACKGROUND_DUCK_FACTOR,
    DUCK_CROSSFADE_MS,
    SAMPLE_RATE,
)
from models import AlignedSegment

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# Ducking envelope
# ------------------------------------------------------------------


def create_speech_envelope(
    segments: list[AlignedSegment],
    total_duration: float,
    sr: int = SAMPLE_RATE,
    crossfade_ms: int = DUCK_CROSSFADE_MS,
    duck_factor: float = BACKGROUND_DUCK_FACTOR,
) -> np.ndarray:
    """
    Build a per-sample gain envelope for the background track.

    - During silence the gain is ``1.0``.
    - During speech the gain drops to *duck_factor* (default 0.85).
    - Transitions ramp linearly over *crossfade_ms*.

    Returns an array of shape ``(total_samples,)`` with dtype float32.
    """
    total_samples = int(total_duration * sr)
    envelope = np.ones(total_samples, dtype=np.float32)
    fade_samples = int((crossfade_ms / 1000.0) * sr)

    for seg in segments:
        start_sample = int(seg.start_time * sr)
        end_sample = int(seg.end_time * sr)

        # Clamp to buffer bounds
        start_sample = max(0, start_sample)
        end_sample = min(total_samples, end_sample)

        # Set the core region to the ducked level
        envelope[start_sample:end_sample] = duck_factor

        # Fade-in ramp: 1.0 → duck_factor  (before speech starts)
        fade_in_start = max(0, start_sample - fade_samples)
        if fade_in_start < start_sample:
            ramp = np.linspace(1.0, duck_factor, start_sample - fade_in_start)
            envelope[fade_in_start:start_sample] = np.minimum(
                envelope[fade_in_start:start_sample], ramp
            )

        # Fade-out ramp: duck_factor → 1.0  (after speech ends)
        fade_out_end = min(total_samples, end_sample + fade_samples)
        if end_sample < fade_out_end:
            ramp = np.linspace(duck_factor, 1.0, fade_out_end - end_sample)
            envelope[end_sample:fade_out_end] = np.minimum(
                envelope[end_sample:fade_out_end], ramp
            )

    return envelope


# ------------------------------------------------------------------
# Audio mixing
# ------------------------------------------------------------------


def mix_final_audio(
    background_path: Path,
    aligned_segments: list[AlignedSegment],
    output_path: Path,
    sr: int = SAMPLE_RATE,
) -> Path:
    """
    Mix the ducked background with all aligned TTS segments.

    Parameters
    ----------
    background_path : Path
        The isolated background/ambient track from Phase 1.
    aligned_segments : list[AlignedSegment]
        Time-stretched TTS segments from Phase 5a.
    output_path : Path
        Destination for the final mixed WAV.
    sr : int
        Sample rate.

    Returns
    -------
    Path
        *output_path*.
    """
    # Load background
    bg, bg_sr = librosa.load(str(background_path), sr=sr, mono=True)
    total_duration = len(bg) / sr
    total_samples = len(bg)

    logger.info(
        "Phase 5b — mixing: background=%.2fs, %d speech segments",
        total_duration,
        len(aligned_segments),
    )

    # 1. Build ducking envelope and apply to background
    envelope = create_speech_envelope(
        segments=aligned_segments,
        total_duration=total_duration,
        sr=sr,
    )
    bg_ducked = bg * envelope

    # 2. Overlay TTS segments onto a speech track
    speech_track = np.zeros(total_samples, dtype=np.float32)
    overlap_count = np.zeros(total_samples, dtype=np.float32)

    for seg in aligned_segments:
        y_seg, _ = librosa.load(
            str(seg.aligned_audio_path), sr=sr, mono=True,
        )

        start_sample = int(seg.start_time * sr)
        end_sample = start_sample + len(y_seg)

        # Clamp to track bounds
        if start_sample >= total_samples:
            logger.warning(
                "Segment starts beyond track end (%.2fs > %.2fs) — skipping",
                seg.start_time,
                total_duration,
            )
            continue

        if end_sample > total_samples:
            y_seg = y_seg[: total_samples - start_sample]
            end_sample = total_samples

        speech_track[start_sample:end_sample] += y_seg
        overlap_count[start_sample:end_sample] += 1.0

    # Handle overlapping speech by normalising amplitude in overlap regions
    overlap_mask = overlap_count > 1.0
    if np.any(overlap_mask):
        overlap_regions = int(np.sum(overlap_mask))
        logger.info(
            "Phase 5b — %d samples have overlapping speech; "
            "applying gain reduction (0.7× per overlap layer)",
            overlap_regions,
        )
        # Scale overlapping regions: each layer contributes 0.7× its amplitude
        speech_track[overlap_mask] *= 0.7 / overlap_count[overlap_mask]

    # 3. Mix background + speech
    mixed = bg_ducked + speech_track

    # 4. Peak-normalise to prevent clipping (target -1 dBFS)
    peak = np.max(np.abs(mixed))
    if peak > 0:
        target_peak = 10 ** (-1.0 / 20.0)  # -1 dBFS ≈ 0.891
        mixed = mixed * (target_peak / peak)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_path), mixed, sr)

    logger.info(
        "Phase 5b — mixed audio written: %s (%.2f MB)",
        output_path.name,
        output_path.stat().st_size / (1024 * 1024),
    )
    return output_path


# ------------------------------------------------------------------
# Video muxing
# ------------------------------------------------------------------


def mux_audio_video(
    video_path: Path,
    audio_path: Path,
    output_path: Path,
) -> Path:
    """
    Replace the audio in *video_path* with *audio_path* and write
    the result to *output_path*.  Video is copied without re-encoding
    (``vcodec='copy'``); audio is encoded as AAC.

    Returns
    -------
    Path
        *output_path*.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    logger.info(
        "Phase 5b — muxing: video=%s + audio=%s → %s",
        video_path.name,
        audio_path.name,
        output_path.name,
    )

    video_stream = ffmpeg.input(str(video_path)).video
    audio_stream = ffmpeg.input(str(audio_path)).audio

    try:
        (
            ffmpeg
            .output(
                video_stream,
                audio_stream,
                str(output_path),
                vcodec="copy",
                acodec="aac",
                audio_bitrate="192k",
            )
            .overwrite_output()
            .run(capture_stdout=True, capture_stderr=True)
        )
    except ffmpeg.Error as exc:
        stderr_text = (
            exc.stderr.decode("utf-8", errors="replace")
            if exc.stderr
            else ""
        )
        logger.error("ffmpeg mux failed:\n%s", stderr_text)
        raise RuntimeError(
            f"Video muxing failed for {video_path.name}"
        ) from exc

    size_mb = output_path.stat().st_size / (1024 * 1024)
    logger.info(
        "Phase 5b — muxing complete: %s (%.2f MB)",
        output_path.name,
        size_mb,
    )
    return output_path

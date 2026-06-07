"""
phases/alignment.py — Phase 5a: Audio Alignment (WSOLA time-stretching).

Forces each TTS-generated audio segment to fit exactly within its
original diarized time window ``[start_time, end_time]`` using
high-quality WSOLA-based time-stretching via ``pyrubberband``.

Overlapping speech is handled by mixing overlapping segments with
a reduced gain to prevent clipping.
"""

from __future__ import annotations

import logging
from pathlib import Path

import librosa
import numpy as np
import pyrubberband
import soundfile as sf

from config import SAMPLE_RATE
from models import AlignedSegment, TTSSegment

logger = logging.getLogger(__name__)


def time_stretch_to_fit(
    audio_path: Path,
    target_duration: float,
    output_path: Path,
    sr: int = SAMPLE_RATE,
) -> Path:
    """
    Time-stretch the audio at *audio_path* so its duration matches
    *target_duration* seconds exactly.

    Parameters
    ----------
    audio_path : Path
        Source TTS WAV file.
    target_duration : float
        Desired duration in seconds.
    output_path : Path
        Destination for the stretched WAV.
    sr : int
        Sample rate to use.

    Returns
    -------
    Path
        *output_path* (for chaining).
    """
    y, orig_sr = librosa.load(str(audio_path), sr=sr, mono=True)
    current_duration = len(y) / sr

    if current_duration <= 0:
        logger.warning(
            "Empty audio in %s — writing silence for %.3fs",
            audio_path.name,
            target_duration,
        )
        y_stretched = np.zeros(int(target_duration * sr), dtype=np.float32)
    elif abs(current_duration - target_duration) < 0.01:
        # Already close enough — no stretching needed
        y_stretched = y
    else:
        # pyrubberband.time_stretch expects a *rate* argument:
        #   rate > 1.0 → faster (shorter output)
        #   rate < 1.0 → slower (longer output)
        rate = current_duration / target_duration

        # Clamp extreme stretch ratios to prevent audio artefacts
        rate = max(0.3, min(rate, 3.0))

        logger.debug(
            "Stretching %s: %.3fs -> %.3fs  (rate=%.3f)",
            audio_path.name,
            current_duration,
            target_duration,
            rate,
        )

        y_stretched = pyrubberband.time_stretch(y, sr, rate)

    # Trim or pad to exactly the target length in samples
    target_samples = int(target_duration * sr)

    if len(y_stretched) > target_samples:
        y_stretched = y_stretched[:target_samples]
    elif len(y_stretched) < target_samples:
        pad = np.zeros(target_samples - len(y_stretched), dtype=np.float32)
        y_stretched = np.concatenate([y_stretched, pad])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_path), y_stretched, sr)

    return output_path


def align_all_segments(
    tts_segments: list[TTSSegment],
    output_dir: Path,
    sr: int = SAMPLE_RATE,
) -> list[AlignedSegment]:
    """
    Time-stretch every TTS segment to fit its diarized time window.

    Parameters
    ----------
    tts_segments : list[TTSSegment]
        TTS outputs from Phase 4.
    output_dir : Path
        Directory for the aligned WAV files.
    sr : int
        Sample rate.

    Returns
    -------
    list[AlignedSegment]
        Aligned segment metadata with paths to stretched audio.
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    aligned: list[AlignedSegment] = []

    for idx, seg in enumerate(tts_segments):
        target_duration = seg.duration
        out_path = output_dir / f"aligned_{idx:04d}.wav"

        # Load original TTS audio to measure its natural duration
        y_orig, _ = librosa.load(str(seg.audio_path), sr=sr, mono=True)
        original_tts_duration = len(y_orig) / sr

        time_stretch_to_fit(
            audio_path=seg.audio_path,
            target_duration=target_duration,
            output_path=out_path,
            sr=sr,
        )

        stretch_ratio = (
            original_tts_duration / target_duration
            if target_duration > 0
            else 1.0
        )

        aligned.append(
            AlignedSegment(
                speaker_id=seg.speaker_id,
                aligned_audio_path=out_path,
                start_time=seg.start_time,
                end_time=seg.end_time,
                original_tts_duration=original_tts_duration,
                stretch_ratio=stretch_ratio,
            )
        )

        logger.debug(
            "  aligned[%d] %s: %.2fs TTS -> %.2fs window (ratio=%.2f)",
            idx,
            seg.speaker_id,
            original_tts_duration,
            target_duration,
            stretch_ratio,
        )

    logger.info(
        "Phase 5a — aligned %d segments to their diarized windows.",
        len(aligned),
    )
    return aligned

"""
phases/separation.py — Phase 1: Source Separation.

Uses the ``demucs`` CLI (via subprocess) to split audio into
vocal and background (non-vocal) stems.  This preserves ambient
sounds (breathing, laughing, music) on a separate track.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

# demucs writes outputs under: <output_dir>/<model_name>/<stem_name>/vocals.wav
_DEMUCS_MODEL: str = "htdemucs"


def separate_vocals(
    audio_path: Path,
    output_dir: Path,
) -> tuple[Path, Path]:
    """
    Split *audio_path* into vocal and background stems using demucs.

    Parameters
    ----------
    audio_path : Path
        Path to the source WAV (e.g. ``original_audio.wav``).
    output_dir : Path
        Working directory where stem files will be written.

    Returns
    -------
    tuple[Path, Path]
        ``(vocals_path, background_path)`` — both guaranteed to exist.

    Raises
    ------
    FileNotFoundError
        If *audio_path* does not exist.
    RuntimeError
        If demucs returns a non-zero exit code.
    """
    if not audio_path.exists():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    output_dir.mkdir(parents=True, exist_ok=True)

    logger.info(
        "Phase 1 — separating vocals with demucs (%s): %s",
        _DEMUCS_MODEL,
        audio_path.name,
    )

    # --two-stems vocals  → produces only "vocals" and "no_vocals" stems
    cmd: list[str] = [
        sys.executable, "-m", "demucs",
        "--two-stems", "vocals",
        "--out", str(output_dir),
        "--name", _DEMUCS_MODEL,
        str(audio_path),
    ]

    logger.debug("Running: %s", " ".join(cmd))

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        logger.error("demucs stderr:\n%s", result.stderr)
        raise RuntimeError(
            f"demucs exited with code {result.returncode} "
            f"for {audio_path.name}"
        )

    if result.stdout:
        logger.debug("demucs stdout:\n%s", result.stdout)

    # Locate the demucs output stems.
    # demucs writes:  <output_dir>/<model_name>/<input_stem>/vocals.wav
    #                 <output_dir>/<model_name>/<input_stem>/no_vocals.wav
    stem_name = audio_path.stem  # e.g. "original_audio"
    demucs_out = output_dir / _DEMUCS_MODEL / stem_name

    raw_vocals = demucs_out / "vocals.wav"
    raw_background = demucs_out / "no_vocals.wav"

    if not raw_vocals.exists() or not raw_background.exists():
        # Some demucs versions use different directory layouts — scan for them
        logger.warning(
            "Expected stems not found at %s; scanning %s",
            demucs_out,
            output_dir,
        )
        raw_vocals = _find_stem(output_dir, "vocals.wav")
        raw_background = _find_stem(output_dir, "no_vocals.wav")

    # Copy to clean, predictable paths in the working directory
    vocals_path = output_dir / "vocals.wav"
    background_path = output_dir / "background.wav"

    shutil.copy2(raw_vocals, vocals_path)
    shutil.copy2(raw_background, background_path)

    logger.info(
        "Phase 1 — separation complete: vocals=%.2f MB, background=%.2f MB",
        vocals_path.stat().st_size / (1024 * 1024),
        background_path.stat().st_size / (1024 * 1024),
    )

    return vocals_path, background_path


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------

def _find_stem(search_root: Path, filename: str) -> Path:
    """Recursively locate *filename* under *search_root*."""
    matches = list(search_root.rglob(filename))
    if not matches:
        raise FileNotFoundError(
            f"Could not find {filename} under {search_root}"
        )
    if len(matches) > 1:
        logger.warning(
            "Multiple matches for %s — using first: %s",
            filename,
            matches[0],
        )
    return matches[0]

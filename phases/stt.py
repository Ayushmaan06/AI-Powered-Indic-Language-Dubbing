"""
phases/stt.py — Phase 2: Diarized Speech-to-Text (Sarvam AI).

Uses the **synchronous** ``SarvamAI`` Python SDK to submit a batch
STT job with ``saaras:v3``, ``mode="codemix"``, and speaker
diarization enabled.  The diarized transcript is parsed into a list
of :class:`SpeakerSegment` objects carrying exact time boundaries.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from sarvamai import SarvamAI

from config import (
    NUM_SPEAKERS,
    SARVAM_API_KEY,
    SARVAM_STT_LANGUAGE_CODE,
    SARVAM_STT_MODE,
    SARVAM_STT_MODEL,
)
from models import SpeakerSegment

logger = logging.getLogger(__name__)


def transcribe_diarized(
    vocals_path: Path,
    output_dir: Path,
) -> list[SpeakerSegment]:
    """
    Submit *vocals_path* to Sarvam Batch STT with diarization and
    return the parsed speaker segments.

    Parameters
    ----------
    vocals_path : Path
        Path to the isolated vocals WAV file.
    output_dir : Path
        Directory where the downloaded JSON result will be stored.

    Returns
    -------
    list[SpeakerSegment]
        Chronologically ordered speaker segments with timestamps.

    Raises
    ------
    ValueError
        If the API key is missing or empty.
    RuntimeError
        If the batch job fails or the diarized transcript is absent.
    """
    if not SARVAM_API_KEY:
        raise ValueError(
            "SARVAM_API_KEY is not set.  "
            "Export it as an environment variable before running the pipeline."
        )

    if not vocals_path.exists():
        raise FileNotFoundError(f"Vocals file not found: {vocals_path}")

    output_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # 1. Create the batch STT job
    # ------------------------------------------------------------------
    logger.info(
        "Phase 2 — creating STT job: model=%s, mode=%s, lang=%s, "
        "diarization=True, speakers=%d",
        SARVAM_STT_MODEL,
        SARVAM_STT_MODE,
        SARVAM_STT_LANGUAGE_CODE,
        NUM_SPEAKERS,
    )

    client = SarvamAI(api_subscription_key=SARVAM_API_KEY)

    job = client.speech_to_text_job.create_job(
        model=SARVAM_STT_MODEL,
        mode=SARVAM_STT_MODE,
        language_code=SARVAM_STT_LANGUAGE_CODE,
        with_diarization=True,
        num_speakers=NUM_SPEAKERS,
    )

    logger.info("Phase 2 — STT job created.  Uploading %s …", vocals_path.name)

    # ------------------------------------------------------------------
    # 2. Upload, start, wait
    # ------------------------------------------------------------------
    job.upload_files(file_paths=[str(vocals_path)])
    logger.info("Phase 2 — upload complete.  Starting job …")

    job.start()
    logger.info("Phase 2 — job started.  Waiting for completion …")

    job.wait_until_complete()
    logger.info("Phase 2 — job completed.")

    # ------------------------------------------------------------------
    # 3. Check file-level results
    # ------------------------------------------------------------------
    file_results: dict = job.get_file_results()

    successful = file_results.get("successful", [])
    failed = file_results.get("failed", [])

    for f in successful:
        logger.info("  ✓ %s", f.get("file_name", "unknown"))
    for f in failed:
        logger.error(
            "  ✗ %s — %s",
            f.get("file_name", "unknown"),
            f.get("error_message", "no detail"),
        )

    if not successful:
        raise RuntimeError(
            "STT job produced no successful results.  "
            f"Failed files: {failed}"
        )

    # ------------------------------------------------------------------
    # 4. Download the output JSON(s)
    # ------------------------------------------------------------------
    stt_output_dir = output_dir / "stt_output"
    stt_output_dir.mkdir(parents=True, exist_ok=True)

    job.download_outputs(output_dir=str(stt_output_dir))
    logger.info("Phase 2 — downloaded outputs to %s", stt_output_dir)

    # ------------------------------------------------------------------
    # 5. Parse the diarized transcript
    # ------------------------------------------------------------------
    # Sarvam writes "0.json" for the first uploaded file.
    json_path = stt_output_dir / "0.json"
    if not json_path.exists():
        # Fallback: find any .json file in the output dir
        json_files = list(stt_output_dir.glob("*.json"))
        if not json_files:
            raise RuntimeError(
                f"No JSON output found in {stt_output_dir}"
            )
        json_path = json_files[0]
        logger.warning("Expected 0.json not found, using %s", json_path.name)

    return _parse_diarized_json(json_path)


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------


def _parse_diarized_json(json_path: Path) -> list[SpeakerSegment]:
    """
    Parse the Sarvam STT output JSON and extract diarized segments.

    Expected structure (from Sarvam docs)::

        {
          "transcript": "...",
          "diarized_transcript": {
            "entries": [
              {
                "transcript": "Hello ...",
                "start_time_seconds": 0.01,
                "end_time_seconds": 2.5,
                "speaker_id": "0"
              },
              ...
            ]
          },
          "language_code": "hi-IN"
        }
    """
    logger.debug("Parsing diarized transcript from %s", json_path)

    with open(json_path, "r", encoding="utf-8") as fh:
        data: dict = json.load(fh)

    # Log the full transcript for debugging
    full_transcript = data.get("transcript", "")
    logger.debug("Full transcript: %s", full_transcript[:200])

    diarized = data.get("diarized_transcript")
    if diarized is None:
        raise RuntimeError(
            f"Key 'diarized_transcript' missing in {json_path.name}.  "
            "Was with_diarization=True set when creating the job?"
        )

    entries: list[dict] = diarized.get("entries", [])
    if not entries:
        raise RuntimeError(
            f"'diarized_transcript.entries' is empty in {json_path.name}"
        )

    segments: list[SpeakerSegment] = []
    for idx, entry in enumerate(entries):
        transcript = entry.get("transcript", "").strip()
        start = float(entry.get("start_time_seconds", 0.0))
        end = float(entry.get("end_time_seconds", 0.0))
        speaker = str(entry.get("speaker_id", "0"))

        if not transcript:
            logger.warning("Segment %d has empty transcript — skipping", idx)
            continue

        if end <= start:
            logger.warning(
                "Segment %d has invalid timing (%.3f → %.3f) — skipping",
                idx, start, end,
            )
            continue

        segments.append(
            SpeakerSegment(
                speaker_id=speaker,
                transcript=transcript,
                start_time=start,
                end_time=end,
            )
        )

    # Sort by start time for deterministic ordering
    segments.sort(key=lambda s: s.start_time)

    logger.info(
        "Phase 2 — parsed %d segments from %d entries (%d speakers)",
        len(segments),
        len(entries),
        len({s.speaker_id for s in segments}),
    )

    # Log a preview
    for seg in segments[:5]:
        logger.debug(
            "  [%s] %.2f–%.2f: %s",
            seg.speaker_id,
            seg.start_time,
            seg.end_time,
            seg.transcript[:60],
        )
    if len(segments) > 5:
        logger.debug("  … and %d more segments", len(segments) - 5)

    return segments

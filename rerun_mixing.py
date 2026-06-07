"""
rerun_mixing.py — Re-run ONLY Phase 5 (alignment + mixing + muxing).

Uses the existing cached TTS segments and background audio to produce
a new dubbed video.  No API calls are made.

Usage:
    python rerun_mixing.py
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

from config import (
    INPUT_DIR,
    LANG_FILE,
    OUTPUT_DIR,
    PROCESSING_DIR,
    SAMPLE_RATE,
    configure_logging,
)
from models import AlignedSegment, TTSSegment
from phases.alignment import align_all_segments
from phases.mixing import mix_final_audio, mux_audio_video

logger = logging.getLogger(__name__)


def main() -> None:
    configure_logging()

    logger.info(
        "╔══════════════════════════════════════════════════════════╗\n"
        "║       RE-RUN MIXING ONLY  (Phase 5)                    ║\n"
        "╚══════════════════════════════════════════════════════════╝"
    )

    # --- Discover video and language ---
    videos = sorted(INPUT_DIR.glob("*.mp4"))
    if not videos:
        logger.error("No .mp4 files found in %s", INPUT_DIR)
        sys.exit(1)

    languages = [
        line.strip().lower()
        for line in LANG_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not languages:
        logger.error("No languages found in %s", LANG_FILE)
        sys.exit(1)

    for video_path in videos:
        video_stem = video_path.stem
        work_dir = PROCESSING_DIR / video_stem

        for lang_name in languages:
            lang_work_dir = work_dir / lang_name

            # Load cached TTS segments
            tts_cache = lang_work_dir / "tts_segments.json"
            if not tts_cache.exists():
                logger.error(
                    "No cached TTS segments at %s — cannot re-run mixing. "
                    "Run the full pipeline first.",
                    tts_cache,
                )
                continue

            data = json.loads(tts_cache.read_text(encoding="utf-8"))
            tts_segments = []
            all_ok = True
            for d in data:
                audio_path = Path(d["audio_path"])
                if not audio_path.exists():
                    logger.error("Missing TTS file: %s", audio_path)
                    all_ok = False
                    continue
                tts_segments.append(
                    TTSSegment(
                        speaker_id=d["speaker_id"],
                        translated_text=d["translated_text"],
                        audio_path=audio_path,
                        start_time=d["start_time"],
                        end_time=d["end_time"],
                    )
                )
            if not all_ok or not tts_segments:
                logger.error("Incomplete TTS cache — skipping %s/%s", video_stem, lang_name)
                continue

            # Background audio
            background_path = work_dir / "separated" / "background.wav"
            if not background_path.exists():
                logger.error("Missing background audio: %s", background_path)
                continue

            logger.info(
                "─" * 60 + "\n"
                "  Re-running Phase 5 for: %s → %s\n" +
                "─" * 60,
                video_stem,
                lang_name,
            )

            t0 = time.perf_counter()

            # 5a: Alignment (re-stretch)
            aligned_dir = lang_work_dir / "aligned"
            aligned_segments = align_all_segments(
                tts_segments=tts_segments,
                output_dir=aligned_dir,
                sr=SAMPLE_RATE,
            )

            # 5b: Mix (with warmth processing)
            mixed_audio = lang_work_dir / "mixed_audio.wav"
            mix_final_audio(
                background_path=background_path,
                aligned_segments=aligned_segments,
                output_path=mixed_audio,
                sr=SAMPLE_RATE,
            )

            # 5c: Mux video
            output_filename = f"{video_stem}_{lang_name}.mp4"
            output_video = OUTPUT_DIR / output_filename

            # Remove old output to allow overwrite
            if output_video.exists():
                output_video.unlink()
                logger.info("  Removed old output: %s", output_video.name)

            mux_audio_video(
                video_path=video_path,
                audio_path=mixed_audio,
                output_path=output_video,
            )

            elapsed = time.perf_counter() - t0
            logger.info(
                "  [OK] Done in %.1fs -> %s",
                elapsed,
                output_video,
            )

    logger.info("Re-mix complete!")


if __name__ == "__main__":
    main()

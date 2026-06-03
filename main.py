"""
main.py — CLI entry point for the dubbing pipeline.

Discovers all ``.mp4`` files in ``input_videos/``, reads target
languages from ``lang.txt``, and runs :class:`DubbingPipeline` for
each video.  Failures are isolated per-video so that one broken file
does not prevent the rest from being processed.
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

from config import (
    INPUT_DIR,
    LANG_FILE,
    LANGUAGE_REGISTRY,
    OUTPUT_DIR,
    PROCESSING_DIR,
    configure_logging,
)
from pipeline import DubbingPipeline

logger = logging.getLogger(__name__)


def load_target_languages(lang_file: Path) -> list[str]:
    """
    Read target languages from *lang_file* (one per line).

    Blank lines and lines starting with ``#`` are ignored.
    Each name is validated against the language registry.

    Returns
    -------
    list[str]
        Validated, lower-cased language names.

    Raises
    ------
    FileNotFoundError
        If *lang_file* does not exist.
    ValueError
        If no valid languages are found.
    """
    if not lang_file.exists():
        raise FileNotFoundError(
            f"Language file not found: {lang_file}\n"
            "Create a lang.txt with one target language per line."
        )

    raw_lines = lang_file.read_text(encoding="utf-8").splitlines()
    languages: list[str] = []

    for line in raw_lines:
        name = line.strip().lower()
        if not name or name.startswith("#"):
            continue

        if name not in LANGUAGE_REGISTRY:
            logger.warning(
                "Unknown language '%s' in %s — skipping.  "
                "Available: %s",
                name,
                lang_file.name,
                ", ".join(sorted(LANGUAGE_REGISTRY.keys())),
            )
            continue

        languages.append(name)

    if not languages:
        raise ValueError(
            f"No valid languages found in {lang_file}.  "
            f"Available: {', '.join(sorted(LANGUAGE_REGISTRY.keys()))}"
        )

    return languages


def discover_videos(input_dir: Path) -> list[Path]:
    """
    Find all ``.mp4`` files in *input_dir* (non-recursive).

    Returns
    -------
    list[Path]
        Sorted list of video paths.

    Raises
    ------
    FileNotFoundError
        If *input_dir* does not exist or contains no ``.mp4`` files.
    """
    if not input_dir.exists():
        raise FileNotFoundError(
            f"Input directory not found: {input_dir}\n"
            "Create it and place your .mp4 files inside."
        )

    videos = sorted(input_dir.glob("*.mp4"))

    if not videos:
        raise FileNotFoundError(
            f"No .mp4 files found in {input_dir}"
        )

    return videos


def main() -> None:
    """Batch-process all videos in the input directory."""
    configure_logging()

    logger.info(
        "╔══════════════════════════════════════════════════════════╗\n"
        "║           YOGA VIDEO DUBBING PIPELINE                   ║\n"
        "╚══════════════════════════════════════════════════════════╝"
    )

    # ------------------------------------------------------------------
    # 1. Load configuration
    # ------------------------------------------------------------------
    target_languages = load_target_languages(LANG_FILE)
    logger.info("Target languages: %s", ", ".join(target_languages))

    videos = discover_videos(INPUT_DIR)
    logger.info("Found %d video(s) to process.", len(videos))

    # ------------------------------------------------------------------
    # 2. Process each video
    # ------------------------------------------------------------------
    batch_start = time.perf_counter()
    results: dict[str, str] = {}  # video_name → status

    for idx, video_path in enumerate(videos, start=1):
        logger.info(
            "\n\n▶ Video %d/%d: %s",
            idx,
            len(videos),
            video_path.name,
        )

        work_dir = PROCESSING_DIR / video_path.stem

        try:
            pipeline = DubbingPipeline(
                video_path=video_path,
                work_dir=work_dir,
                output_dir=OUTPUT_DIR,
                target_languages=target_languages,
            )

            outputs = pipeline.run()

            if len(outputs) == len(target_languages):
                results[video_path.name] = f"✓ {len(outputs)} output(s)"
            elif len(outputs) > 0:
                results[video_path.name] = (
                    f"⚠ {len(outputs)}/{len(target_languages)} output(s) "
                    f"(partial)"
                )
            else:
                results[video_path.name] = "✗ FAILED (0 outputs)"

        except Exception:
            logger.exception(
                "Pipeline failed for %s",
                video_path.name,
            )
            results[video_path.name] = "✗ FAILED"

    # ------------------------------------------------------------------
    # 3. Summary
    # ------------------------------------------------------------------
    batch_elapsed = time.perf_counter() - batch_start

    logger.info(
        "\n\n"
        "╔══════════════════════════════════════════════════════════╗\n"
        "║                   BATCH SUMMARY                         ║\n"
        "╚══════════════════════════════════════════════════════════╝"
    )
    for name, status in results.items():
        logger.info("  %-40s  %s", name, status)
    logger.info("  Total elapsed: %.1fs", batch_elapsed)

    # Exit code: 0 if all fully succeeded, 1 if any failed or partial
    failed = sum(1 for s in results.values() if "FAILED" in s or "partial" in s)
    if failed:
        logger.error("%d video(s) failed or had partial outputs.", failed)
        sys.exit(1)

    logger.info("All %d video(s) processed successfully.", len(results))
    sys.exit(0)


if __name__ == "__main__":
    main()

"""
pipeline.py — DubbingPipeline orchestrator.

Encapsulates the full 5-phase dubbing workflow for a single video.
Phases 0–2 run once (extraction, separation, STT); Phases 3–5 run
once per target language so that a single video can produce multiple
dubbed outputs.

**Phase caching**: every phase checks for existing output files and
skips re-execution if they are present.  This is critical because
the Sarvam STT/TTS API calls are expensive and should not be repeated.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from config import (
    LANGUAGE_REGISTRY,
    SAMPLE_RATE,
)
from models import (
    AlignedSegment,
    SpeakerSegment,
    TranslatedSegment,
    TTSSegment,
)
from phases.extraction import extract_audio
from phases.separation import separate_vocals
from phases.stt import transcribe_diarized, _parse_diarized_json
from phases.translation import translate_segments
from phases.tts import synthesize_all_segments
from phases.alignment import align_all_segments
from phases.mixing import mix_final_audio, mux_audio_video

logger = logging.getLogger(__name__)


class DubbingPipeline:
    """
    End-to-end dubbing pipeline for a single video file.

    Every phase checks for cached outputs before running.  If the
    intermediate files already exist on disk, the phase is skipped
    entirely — saving both time and API costs.

    Usage::

        pipeline = DubbingPipeline(
            video_path=Path("input_videos/yoga.mp4"),
            work_dir=Path("processing/yoga"),
            output_dir=Path("output_videos"),
            target_languages=["bengali"],
        )
        outputs = pipeline.run()
    """

    def __init__(
        self,
        video_path: Path,
        work_dir: Path,
        output_dir: Path,
        target_languages: list[str],
    ) -> None:
        self.video_path = video_path
        self.work_dir = work_dir
        self.output_dir = output_dir
        self.target_languages = target_languages

        self._video_stem = video_path.stem

        # Ensure working directories exist
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def run(self) -> list[Path]:
        """
        Execute the full dubbing pipeline.

        Returns
        -------
        list[Path]
            Paths to the dubbed output ``.mp4`` files (one per language).
        """
        pipeline_start = time.perf_counter()

        logger.info(
            "=" * 72 + "\n"
            "  PIPELINE START: %s\n"
            "  Languages: %s\n" +
            "=" * 72,
            self.video_path.name,
            ", ".join(self.target_languages),
        )

        # ──────────────────────────────────────────────────────────────
        # Phases 0–2: run ONCE per video (with caching)
        # ──────────────────────────────────────────────────────────────
        audio_path = self._phase0_extract()
        vocals_path, background_path = self._phase1_separate(audio_path)
        segments = self._phase2_stt(vocals_path)

        # ──────────────────────────────────────────────────────────────
        # Phases 3–5: run PER TARGET LANGUAGE (with caching)
        # ──────────────────────────────────────────────────────────────
        outputs: list[Path] = []

        for lang_name in self.target_languages:
            lang_start = time.perf_counter()

            lang_info = LANGUAGE_REGISTRY.get(lang_name.lower())
            if lang_info is None:
                logger.error(
                    "Unknown language '%s' — skipping.  "
                    "Available: %s",
                    lang_name,
                    ", ".join(sorted(LANGUAGE_REGISTRY.keys())),
                )
                continue

            flores_code = lang_info["flores"]
            sarvam_code = lang_info["sarvam_tts"]

            logger.info(
                "─" * 60 + "\n"
                "  Language: %s (flores=%s, sarvam=%s)\n" +
                "─" * 60,
                lang_name,
                flores_code,
                sarvam_code,
            )

            lang_work_dir = self.work_dir / lang_name

            # Check if the final output already exists
            output_filename = f"{self._video_stem}_{lang_name}.mp4"
            output_video = self.output_dir / output_filename

            if output_video.exists():
                logger.info(
                    "  ⏩ CACHED: %s already exists — skipping all phases",
                    output_video.name,
                )
                outputs.append(output_video)
                continue

            try:
                translated = self._phase3_translate(
                    segments, flores_code, lang_name, lang_work_dir,
                )
                tts_segments = self._phase4_tts(
                    translated, sarvam_code, lang_work_dir,
                )
                output_video = self._phase5_align_and_mix(
                    tts_segments, background_path, lang_work_dir, lang_name,
                )
                outputs.append(output_video)

                lang_elapsed = time.perf_counter() - lang_start
                logger.info(
                    "  ✓ %s dubbed in %.1fs → %s",
                    lang_name,
                    lang_elapsed,
                    output_video.name,
                )

            except Exception:
                logger.exception(
                    "  ✗ %s dubbing failed for language '%s'",
                    self._video_stem,
                    lang_name,
                )
                # Continue with the next language instead of aborting
                continue

        total_elapsed = time.perf_counter() - pipeline_start
        logger.info(
            "=" * 72 + "\n"
            "  PIPELINE COMPLETE: %s\n"
            "  Total time: %.1fs | Outputs: %d/%d\n" +
            "=" * 72,
            self.video_path.name,
            total_elapsed,
            len(outputs),
            len(self.target_languages),
        )

        return outputs

    # ------------------------------------------------------------------
    # Phase methods (all with caching)
    # ------------------------------------------------------------------

    def _phase0_extract(self) -> Path:
        """Phase 0: Extract audio from video.  Cached on disk."""
        output_wav = self.work_dir / "original_audio.wav"

        if output_wav.exists():
            logger.info(
                "Phase 0 ⏩ CACHED: %s already exists — skipping extraction",
                output_wav.name,
            )
            return output_wav

        t0 = time.perf_counter()
        result = extract_audio(
            video_path=self.video_path,
            output_wav=output_wav,
        )
        logger.info("Phase 0 elapsed: %.1fs", time.perf_counter() - t0)
        return result

    def _phase1_separate(self, audio_path: Path) -> tuple[Path, Path]:
        """Phase 1: Source separation.  Cached on disk."""
        separation_dir = self.work_dir / "separated"
        vocals_path = separation_dir / "vocals.wav"
        background_path = separation_dir / "background.wav"

        if vocals_path.exists() and background_path.exists():
            logger.info(
                "Phase 1 ⏩ CACHED: vocals.wav & background.wav "
                "already exist — skipping demucs",
            )
            return vocals_path, background_path

        t0 = time.perf_counter()
        vocals, background = separate_vocals(
            audio_path=audio_path,
            output_dir=separation_dir,
        )
        logger.info("Phase 1 elapsed: %.1fs", time.perf_counter() - t0)
        return vocals, background

    def _phase2_stt(self, vocals_path: Path) -> list[SpeakerSegment]:
        """Phase 2: Diarized STT.  Cached via the downloaded JSON."""
        stt_dir = self.work_dir / "stt"
        stt_output_dir = stt_dir / "stt_output"

        # Check for cached STT JSON output
        cached_json = self._find_stt_json(stt_output_dir)
        if cached_json is not None:
            logger.info(
                "Phase 2 ⏩ CACHED: STT output found at %s "
                "— skipping Sarvam API call (saves ₹₹₹)",
                cached_json.name,
            )
            segments = _parse_diarized_json(cached_json)
            logger.info(
                "Phase 2 — loaded %d cached segments from %s",
                len(segments),
                cached_json.name,
            )
            return segments

        t0 = time.perf_counter()
        segments = transcribe_diarized(
            vocals_path=vocals_path,
            output_dir=stt_dir,
        )
        logger.info(
            "Phase 2 elapsed: %.1fs — %d segments",
            time.perf_counter() - t0,
            len(segments),
        )
        return segments

    def _phase3_translate(
        self,
        segments: list[SpeakerSegment],
        tgt_lang_flores: str,
        lang_name: str,
        lang_work_dir: Path,
    ) -> list[TranslatedSegment]:
        """Phase 3: Translation.  Cached via JSON checkpoint."""
        cache_file = lang_work_dir / "translated_segments.json"

        if cache_file.exists():
            logger.info(
                "Phase 3 ⏩ CACHED: translations found at %s "
                "— skipping IndicTrans2",
                cache_file.name,
            )
            return self._load_translated_cache(cache_file)

        t0 = time.perf_counter()
        translated = translate_segments(
            segments=segments,
            tgt_lang_flores=tgt_lang_flores,
        )

        # Save cache for future runs
        self._save_translated_cache(translated, cache_file)

        logger.info(
            "Phase 3 elapsed: %.1fs — %d segments → %s",
            time.perf_counter() - t0,
            len(translated),
            lang_name,
        )
        return translated

    def _phase4_tts(
        self,
        segments: list[TranslatedSegment],
        tgt_lang_sarvam: str,
        lang_work_dir: Path,
    ) -> list[TTSSegment]:
        """Phase 4: TTS.  Cached by checking if all WAV files exist."""
        tts_dir = lang_work_dir / "tts"
        cache_file = lang_work_dir / "tts_segments.json"

        if cache_file.exists():
            cached = self._load_tts_cache(cache_file)
            if cached is not None:
                logger.info(
                    "Phase 4 ⏩ CACHED: %d TTS WAVs found "
                    "— skipping Sarvam TTS API (saves ₹₹₹)",
                    len(cached),
                )
                return cached

        t0 = time.perf_counter()
        tts_segments = synthesize_all_segments(
            segments=segments,
            tgt_lang_sarvam=tgt_lang_sarvam,
            tts_dir=tts_dir,
        )

        # Save cache metadata
        self._save_tts_cache(tts_segments, cache_file)

        logger.info(
            "Phase 4 elapsed: %.1fs — %d segments synthesised",
            time.perf_counter() - t0,
            len(tts_segments),
        )
        return tts_segments

    def _phase5_align_and_mix(
        self,
        tts_segments: list[TTSSegment],
        background_path: Path,
        lang_work_dir: Path,
        lang_name: str,
    ) -> Path:
        """Phase 5: Alignment, mixing, and video muxing."""
        t0 = time.perf_counter()

        # 5a: Time-stretch each TTS segment to fit its window
        aligned_dir = lang_work_dir / "aligned"
        aligned_segments = align_all_segments(
            tts_segments=tts_segments,
            output_dir=aligned_dir,
            sr=SAMPLE_RATE,
        )

        # 5b: Mix background + aligned speech
        mixed_audio = lang_work_dir / "mixed_audio.wav"
        mix_final_audio(
            background_path=background_path,
            aligned_segments=aligned_segments,
            output_path=mixed_audio,
            sr=SAMPLE_RATE,
        )

        # 5c: Mux mixed audio with original video frames
        output_filename = f"{self._video_stem}_{lang_name}.mp4"
        output_video = self.output_dir / output_filename

        mux_audio_video(
            video_path=self.video_path,
            audio_path=mixed_audio,
            output_path=output_video,
        )

        logger.info(
            "Phase 5 elapsed: %.1fs",
            time.perf_counter() - t0,
        )
        return output_video

    # ------------------------------------------------------------------
    # Cache helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _find_stt_json(stt_output_dir: Path) -> Path | None:
        """Find the STT output JSON if it exists."""
        if not stt_output_dir.exists():
            return None

        # Try the standard name first
        for candidate in ("0.json", "vocals.wav.json"):
            path = stt_output_dir / candidate
            if path.exists():
                return path

        # Fallback: any .json in the directory
        json_files = list(stt_output_dir.glob("*.json"))
        return json_files[0] if json_files else None

    @staticmethod
    def _save_translated_cache(
        segments: list[TranslatedSegment],
        cache_file: Path,
    ) -> None:
        """Persist translated segments as JSON for caching."""
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        data = [
            {
                "speaker_id": seg.speaker_id,
                "original_text": seg.original_text,
                "translated_text": seg.translated_text,
                "target_lang": seg.target_lang,
                "start_time": seg.start_time,
                "end_time": seg.end_time,
            }
            for seg in segments
        ]
        cache_file.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.debug("Saved translation cache: %s", cache_file)

    @staticmethod
    def _load_translated_cache(cache_file: Path) -> list[TranslatedSegment]:
        """Load translated segments from a JSON cache file."""
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        return [
            TranslatedSegment(
                speaker_id=d["speaker_id"],
                original_text=d["original_text"],
                translated_text=d["translated_text"],
                target_lang=d["target_lang"],
                start_time=d["start_time"],
                end_time=d["end_time"],
            )
            for d in data
        ]

    @staticmethod
    def _save_tts_cache(
        segments: list[TTSSegment],
        cache_file: Path,
    ) -> None:
        """Persist TTS segment metadata as JSON for caching."""
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        data = [
            {
                "speaker_id": seg.speaker_id,
                "translated_text": seg.translated_text,
                "audio_path": str(seg.audio_path),
                "start_time": seg.start_time,
                "end_time": seg.end_time,
            }
            for seg in segments
        ]
        cache_file.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.debug("Saved TTS cache: %s", cache_file)

    @staticmethod
    def _load_tts_cache(cache_file: Path) -> list[TTSSegment] | None:
        """
        Load TTS segment metadata from cache.

        Returns ``None`` if any referenced WAV file is missing
        (indicating an incomplete previous run).
        """
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        segments: list[TTSSegment] = []

        for d in data:
            audio_path = Path(d["audio_path"])
            if not audio_path.exists():
                logger.warning(
                    "TTS cache references missing file: %s — re-running TTS",
                    audio_path,
                )
                return None
            segments.append(
                TTSSegment(
                    speaker_id=d["speaker_id"],
                    translated_text=d["translated_text"],
                    audio_path=audio_path,
                    start_time=d["start_time"],
                    end_time=d["end_time"],
                )
            )

        return segments

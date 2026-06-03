"""
models.py — Shared data models for the dubbing pipeline.

Each pipeline phase consumes and produces typed segment objects so that
data flows cleanly between phases with no stringly-typed dictionaries.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True, slots=True)
class SpeakerSegment:
    """Phase 2 output — a single diarized speech segment from STT."""

    speaker_id: str
    transcript: str
    start_time: float   # seconds
    end_time: float     # seconds

    @property
    def duration(self) -> float:
        return self.end_time - self.start_time


@dataclass(frozen=True, slots=True)
class TranslatedSegment:
    """Phase 3 output — a speaker segment with translated text."""

    speaker_id: str
    original_text: str
    translated_text: str
    target_lang: str        # FLORES code, e.g. "ben_Beng"
    start_time: float
    end_time: float

    @property
    def duration(self) -> float:
        return self.end_time - self.start_time


@dataclass(frozen=True, slots=True)
class TTSSegment:
    """Phase 4 output — a translated segment with synthesised audio."""

    speaker_id: str
    translated_text: str
    audio_path: Path
    start_time: float
    end_time: float

    @property
    def duration(self) -> float:
        return self.end_time - self.start_time


@dataclass(slots=True)
class AlignedSegment:
    """Phase 5a output — a TTS segment time-stretched to fit its window."""

    speaker_id: str
    aligned_audio_path: Path
    start_time: float
    end_time: float
    original_tts_duration: float
    stretch_ratio: float = field(default=1.0)

    @property
    def duration(self) -> float:
        return self.end_time - self.start_time

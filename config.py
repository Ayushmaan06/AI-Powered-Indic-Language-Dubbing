"""
config.py — Central configuration for the dubbing pipeline.

All API keys are read from environment variables.
Language mappings translate human-readable names (used in lang.txt)
to the codes required by IndicTrans2 and Sarvam TTS.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Directories
# ---------------------------------------------------------------------------
PROJECT_ROOT: Path = Path(__file__).resolve().parent
INPUT_DIR: Path = PROJECT_ROOT / "input_videos"
OUTPUT_DIR: Path = PROJECT_ROOT / "output_videos"
PROCESSING_DIR: Path = PROJECT_ROOT / "processing"
LANG_FILE: Path = PROJECT_ROOT / "lang.txt"

# ---------------------------------------------------------------------------
# Sarvam AI
# ---------------------------------------------------------------------------
SARVAM_API_KEY: str = os.environ.get("SARVAM_API_KEY", "")
SARVAM_STT_MODEL: str = "saaras:v3"
SARVAM_STT_MODE: str = "codemix"
SARVAM_STT_LANGUAGE_CODE: str = "hi-IN"
SARVAM_TTS_MODEL: str = "bulbul:v3"
NUM_SPEAKERS: int = 2

# ---------------------------------------------------------------------------
# Audio
# ---------------------------------------------------------------------------
SAMPLE_RATE: int = 16_000          # 16 kHz — required by Sarvam PCM uploads
AUDIO_CHANNELS: int = 1            # mono
AUDIO_CODEC: str = "pcm_s16le"     # signed 16-bit little-endian PCM

# ---------------------------------------------------------------------------
# Background ducking
# ---------------------------------------------------------------------------
BACKGROUND_DUCK_FACTOR: float = 0.85   # 85 % amplitude during speech
DUCK_CROSSFADE_MS: int = 50            # crossfade ramp in milliseconds

# ---------------------------------------------------------------------------
# STT polling
# ---------------------------------------------------------------------------
STT_POLL_INTERVAL_S: int = 10
STT_TIMEOUT_S: int = 600               # 10 minutes

# ---------------------------------------------------------------------------
# TTS rate-limiting
# ---------------------------------------------------------------------------
TTS_INTER_CALL_DELAY_S: float = 1.0    # seconds between TTS API calls
TTS_MAX_RETRIES: int = 3
TTS_RETRY_BACKOFF_BASE: float = 2.0    # exponential backoff multiplier
TTS_MAX_CHARS: int = 2000              # bulbul:v3 character limit

# ---------------------------------------------------------------------------
# IndicTrans2
# ---------------------------------------------------------------------------
INDICTRANS_MODEL_NAME: str = "ai4bharat/indictrans2-indic-indic-dist-320M"
INDICTRANS_SRC_LANG: str = "hin_Deva"  # source is always Hindi (Devanagari)
INDICTRANS_NUM_BEAMS: int = 5
INDICTRANS_MAX_LENGTH: int = 256

# ---------------------------------------------------------------------------
# Speaker → Sarvam voice mapping  (speaker_id from diarization → TTS voice)
# ---------------------------------------------------------------------------
SPEAKER_VOICE_MAP: dict[str, str] = {
    "0": "shubh",     
    "1": "shubh",    
}
DEFAULT_VOICE: str = "shubh"

# ---------------------------------------------------------------------------
# Language registry
# ---------------------------------------------------------------------------
# Maps the human-readable name used in lang.txt → codes for each subsystem.
#
#   flores    : FLORES-200 code for IndicTrans2
#   sarvam_tts: language_code for Sarvam TTS API
#
LANGUAGE_REGISTRY: dict[str, dict[str, str]] = {
    "bengali":    {"flores": "ben_Beng", "sarvam_tts": "bn-IN"},
    "hindi":      {"flores": "hin_Deva", "sarvam_tts": "hi-IN"},
    "tamil":      {"flores": "tam_Taml", "sarvam_tts": "ta-IN"},
    "telugu":     {"flores": "tel_Telu", "sarvam_tts": "te-IN"},
    "kannada":    {"flores": "kan_Knda", "sarvam_tts": "kn-IN"},
    "malayalam":  {"flores": "mal_Mlym", "sarvam_tts": "ml-IN"},
    "marathi":    {"flores": "mar_Deva", "sarvam_tts": "mr-IN"},
    "gujarati":   {"flores": "guj_Gujr", "sarvam_tts": "gu-IN"},
    "punjabi":    {"flores": "pan_Guru", "sarvam_tts": "pa-IN"},
    "odia":       {"flores": "ory_Orya", "sarvam_tts": "od-IN"},
    "english":    {"flores": "eng_Latn", "sarvam_tts": "en-IN"},
}

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_FORMAT: str = (
    "%(asctime)s | %(levelname)-8s | %(name)-24s | %(message)s"
)
LOG_DATE_FORMAT: str = "%Y-%m-%d %H:%M:%S"
LOG_LEVEL: int = logging.DEBUG


def configure_logging() -> None:
    """Set up root logger with a consistent format and stream handler."""
    root = logging.getLogger()
    root.setLevel(LOG_LEVEL)

    # Avoid duplicate handlers when called multiple times
    if not root.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setLevel(LOG_LEVEL)
        formatter = logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
        handler.setFormatter(formatter)
        root.addHandler(handler)

    # Silence noisy third-party loggers
    for noisy in ("urllib3", "httpx", "httpcore", "numba", "matplotlib"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

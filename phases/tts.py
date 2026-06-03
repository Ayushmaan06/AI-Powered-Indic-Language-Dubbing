"""
phases/tts.py — Phase 4: Text-to-Speech (Sarvam AI, bulbul:v2).

Converts translated text segments into speech audio using the Sarvam
TTS REST API via the synchronous ``SarvamAI`` SDK.  Each segment is
synthesised with a voice mapped from the diarized ``speaker_id``.

Rate limiting, retries with exponential backoff, and text chunking
(for segments exceeding the 1 500-character bulbul:v2 limit) are
handled automatically.
"""

from __future__ import annotations

import base64
import logging
import time
from pathlib import Path

from sarvamai import SarvamAI

from config import (
    SAMPLE_RATE,
    SARVAM_API_KEY,
    SARVAM_TTS_MODEL,
    SPEAKER_VOICE_MAP,
    DEFAULT_VOICE,
    TTS_INTER_CALL_DELAY_S,
    TTS_MAX_CHARS,
    TTS_MAX_RETRIES,
    TTS_RETRY_BACKOFF_BASE,
)
from models import TranslatedSegment, TTSSegment

logger = logging.getLogger(__name__)


def synthesize_segment(
    segment: TranslatedSegment,
    tgt_lang_sarvam: str,
    output_path: Path,
    client: SarvamAI,
) -> TTSSegment:
    """
    Synthesise speech for a single translated segment.

    Parameters
    ----------
    segment : TranslatedSegment
        The segment carrying the translated text to speak.
    tgt_lang_sarvam : str
        Sarvam TTS language code (e.g. ``"bn-IN"``).
    output_path : Path
        Destination ``.wav`` file for the synthesised audio.
    client : SarvamAI
        Pre-initialised Sarvam SDK client (reused across calls).

    Returns
    -------
    TTSSegment
        Metadata including the path to the generated WAV.
    """
    text = segment.translated_text.strip()
    if not text:
        raise ValueError(
            f"Empty translated text for segment "
            f"[{segment.start_time:.2f}–{segment.end_time:.2f}]"
        )

    voice = SPEAKER_VOICE_MAP.get(segment.speaker_id, DEFAULT_VOICE)

    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Handle text longer than the bulbul:v2 character limit by chunking
    if len(text) <= TTS_MAX_CHARS:
        wav_bytes = _call_tts_with_retry(
            client=client,
            text=text,
            lang=tgt_lang_sarvam,
            voice=voice,
        )
    else:
        logger.info(
            "Segment text is %d chars (limit %d) — chunking",
            len(text), TTS_MAX_CHARS,
        )
        wav_bytes = _synthesize_chunked(
            client=client,
            text=text,
            lang=tgt_lang_sarvam,
            voice=voice,
        )

    with open(output_path, "wb") as fh:
        fh.write(wav_bytes)

    logger.debug(
        "  TTS → %s  (%s, %.1f KB)",
        output_path.name,
        voice,
        len(wav_bytes) / 1024,
    )

    return TTSSegment(
        speaker_id=segment.speaker_id,
        translated_text=segment.translated_text,
        audio_path=output_path,
        start_time=segment.start_time,
        end_time=segment.end_time,
    )


def synthesize_all_segments(
    segments: list[TranslatedSegment],
    tgt_lang_sarvam: str,
    tts_dir: Path,
) -> list[TTSSegment]:
    """
    Synthesise audio for every translated segment.

    Parameters
    ----------
    segments : list[TranslatedSegment]
        All segments to synthesise.
    tgt_lang_sarvam : str
        Sarvam TTS language code.
    tts_dir : Path
        Directory to write individual ``.wav`` files.

    Returns
    -------
    list[TTSSegment]
        One ``TTSSegment`` per input, in the same order.
    """
    if not SARVAM_API_KEY:
        raise ValueError(
            "SARVAM_API_KEY is not set.  "
            "Export it as an environment variable before running the pipeline."
        )

    tts_dir.mkdir(parents=True, exist_ok=True)

    client = SarvamAI(api_subscription_key=SARVAM_API_KEY)

    logger.info(
        "Phase 4 — synthesising %d segment(s) with %s (lang=%s)",
        len(segments),
        SARVAM_TTS_MODEL,
        tgt_lang_sarvam,
    )

    results: list[TTSSegment] = []
    for idx, seg in enumerate(segments):
        out_file = tts_dir / f"tts_{idx:04d}.wav"

        tts_seg = synthesize_segment(
            segment=seg,
            tgt_lang_sarvam=tgt_lang_sarvam,
            output_path=out_file,
            client=client,
        )
        results.append(tts_seg)

        # Rate-limit: pause between API calls to avoid HTTP 429
        if idx < len(segments) - 1:
            time.sleep(TTS_INTER_CALL_DELAY_S)

    logger.info("Phase 4 — TTS synthesis complete for %d segments.", len(results))
    return results


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------


def _call_tts_with_retry(
    client: SarvamAI,
    text: str,
    lang: str,
    voice: str,
) -> bytes:
    """
    Call the Sarvam TTS API with exponential-backoff retries.

    Returns raw WAV bytes.
    """
    last_exc: Exception | None = None

    for attempt in range(1, TTS_MAX_RETRIES + 1):
        try:
            response = client.text_to_speech.convert(
                text=text,
                target_language_code=lang,
                model=SARVAM_TTS_MODEL,
                speaker=voice,
                speech_sample_rate=SAMPLE_RATE,
            )

            # response.audios is a list of base64-encoded WAV strings
            combined_b64 = "".join(response.audios)
            return base64.b64decode(combined_b64)

        except Exception as exc:
            last_exc = exc
            wait = TTS_RETRY_BACKOFF_BASE ** attempt
            logger.warning(
                "TTS call failed (attempt %d/%d): %s — retrying in %.1fs",
                attempt,
                TTS_MAX_RETRIES,
                exc,
                wait,
            )
            time.sleep(wait)

    raise RuntimeError(
        f"TTS failed after {TTS_MAX_RETRIES} attempts: {last_exc}"
    ) from last_exc


def _synthesize_chunked(
    client: SarvamAI,
    text: str,
    lang: str,
    voice: str,
) -> bytes:
    """
    Split *text* into chunks ≤ ``TTS_MAX_CHARS``, synthesise each,
    and concatenate the raw PCM data.

    Note: This performs a naive sentence-boundary split.  WAV headers
    are stripped from all but the first chunk so that the concatenated
    result is a single valid WAV file.
    """
    chunks = _split_text(text, TTS_MAX_CHARS)
    all_wav: bytes = b""

    for i, chunk in enumerate(chunks):
        wav_bytes = _call_tts_with_retry(
            client=client,
            text=chunk,
            lang=lang,
            voice=voice,
        )
        if i == 0:
            all_wav = wav_bytes
        else:
            # Skip the 44-byte WAV header for subsequent chunks
            # (standard PCM WAV header is 44 bytes)
            all_wav += wav_bytes[44:]

        if i < len(chunks) - 1:
            time.sleep(TTS_INTER_CALL_DELAY_S)

    return all_wav


def _split_text(text: str, max_len: int) -> list[str]:
    """
    Split *text* into chunks of at most *max_len* characters,
    preferring sentence boundaries (period, question mark, exclamation,
    or the Devanagari purna viram ``।``).
    """
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    remaining = text

    while remaining:
        if len(remaining) <= max_len:
            chunks.append(remaining)
            break

        # Try to find a sentence boundary within the limit
        split_pos = -1
        for delim in ("। ", ". ", "? ", "! ", "; "):
            pos = remaining.rfind(delim, 0, max_len)
            if pos > split_pos:
                split_pos = pos + len(delim)

        if split_pos <= 0:
            # No sentence boundary — fall back to space
            split_pos = remaining.rfind(" ", 0, max_len)
            if split_pos <= 0:
                # No space either — hard split
                split_pos = max_len

        chunks.append(remaining[:split_pos].strip())
        remaining = remaining[split_pos:].strip()

    return [c for c in chunks if c]

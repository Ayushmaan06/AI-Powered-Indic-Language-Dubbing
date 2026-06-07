"""
phases/translation.py — Phase 3: Translation (IndicTrans2).

Translates diarized Hindi (Devanagari) speech segments into the
target language using the ``ai4bharat/indictrans2-indic-indic-dist-320M``
model via HuggingFace Transformers.

**No IndicTransToolkit dependency** — the essential preprocessing
(unicode normalisation, language-tag injection) is embedded directly
to avoid the Cython/platform issues of that toolkit on Windows.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from contextlib import contextmanager
from typing import TYPE_CHECKING, Generator

import torch

from config import (
    INDICTRANS_MAX_LENGTH,
    INDICTRANS_MODEL_NAME,
    INDICTRANS_NUM_BEAMS,
    INDICTRANS_SRC_LANG,
)
from models import SpeakerSegment, TranslatedSegment

if TYPE_CHECKING:
    from transformers import PreTrainedModel, PreTrainedTokenizer

logger = logging.getLogger(__name__)

# Auto-detect the best available device
DEVICE: str = "cuda" if torch.cuda.is_available() else "cpu"

# ---------------------------------------------------------------------------
# Lightweight IndicTrans2 preprocessor (replaces IndicTransToolkit)
# ---------------------------------------------------------------------------

# Flores-200 → BCP-47 script tag used by the IndicTrans2 tokenizer
_FLORES_TO_SCRIPT_TAG: dict[str, str] = {
    "asm_Beng": "bn", "ben_Beng": "bn", "brx_Deva": "hi",
    "doi_Deva": "hi", "eng_Latn": "en", "gom_Deva": "hi",
    "guj_Gujr": "gu", "hin_Deva": "hi", "kan_Knda": "kn",
    "kas_Arab": "ur", "kas_Deva": "hi", "mai_Deva": "hi",
    "mal_Mlym": "ml", "mar_Deva": "hi", "mni_Beng": "bn",
    "mni_Mtei": "hi", "npi_Deva": "hi", "ory_Orya": "or",
    "pan_Guru": "pa", "san_Deva": "hi", "sat_Olck": "hi",
    "snd_Arab": "ur", "snd_Deva": "hi", "tam_Taml": "ta",
    "tel_Telu": "te", "urd_Arab": "ur",
}


def _normalize_text(text: str) -> str:
    """NFC-normalise, collapse whitespace, strip."""
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _preprocess_batch(
    sentences: list[str],
    src_lang: str,
    tgt_lang: str,
) -> list[str]:
    """
    Minimal preprocessing that replicates the essential work of
    ``IndicProcessor.preprocess_batch``:

    1. Unicode NFC normalisation
    2. Whitespace collapse
    3. Prepend ``src_lang`` and ``tgt_lang`` tags — the custom
       IndicTrans2 tokenizer expects each input formatted as
       ``"src_lang tgt_lang actual_text"``.
    """
    processed: list[str] = []
    for sent in sentences:
        sent = _normalize_text(sent)
        if not sent:
            sent = "."          # avoid empty inputs
        # The IndicTrans2 tokenizer's _src_tokenize splits the first two
        # space-separated tokens as language tags:  "src_lang tgt_lang text"
        processed.append(f"{src_lang} {tgt_lang} {sent}")
    return processed


def _postprocess_batch(
    translations: list[str],
    tgt_lang: str,
) -> list[str]:
    """
    Clean up model outputs — strip extra spaces and normalise unicode.
    """
    cleaned: list[str] = []
    for text in translations:
        text = _normalize_text(text)
        # Remove any residual language tags the model might emit
        text = re.sub(r"^__\w+__\s*", "", text).strip()
        cleaned.append(text)
    return cleaned


@contextmanager
def _inference_ctx() -> Generator[None, None, None]:
    """Dummy context manager replacing IndicProcessor.inference_context()."""
    yield


# ---------------------------------------------------------------------------
# Translator class
# ---------------------------------------------------------------------------


class IndicTranslator:
    """
    Lazy-loaded wrapper around the IndicTrans2 model.

    The heavy ``from_pretrained`` call happens on first use, not at
    import time — this keeps module-level imports fast and allows the
    pipeline to skip loading the model entirely when translation is
    not needed (e.g. dry-run or testing).
    """

    def __init__(self) -> None:
        self._model: PreTrainedModel | None = None
        self._tokenizer: PreTrainedTokenizer | None = None
        self._loaded: bool = False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def translate_batch(
        self,
        texts: list[str],
        src_lang: str,
        tgt_lang: str,
    ) -> list[str]:
        """
        Translate a batch of sentences from *src_lang* to *tgt_lang*.

        Parameters
        ----------
        texts : list[str]
            Source sentences (Hindi / Devanagari).
        src_lang : str
            FLORES-200 source language code (e.g. ``"hin_Deva"``).
        tgt_lang : str
            FLORES-200 target language code (e.g. ``"ben_Beng"``).

        Returns
        -------
        list[str]
            Translated sentences, in the same order as *texts*.
        """
        if not texts:
            return []

        self._ensure_loaded()

        logger.info(
            "Translating batch of %d sentence(s): %s → %s",
            len(texts), src_lang, tgt_lang,
        )

        # 1. Preprocess
        batch = _preprocess_batch(texts, src_lang=src_lang, tgt_lang=tgt_lang)

        # 2. Set language direction on the tokenizer
        #    The custom IndicTrans2 tokenizer uses these to inject the
        #    correct language tags during encoding.
        self._tokenizer.src_lang = src_lang
        self._tokenizer.tgt_lang = tgt_lang

        # 3. Tokenize
        inputs = self._tokenizer(
            batch,
            truncation=True,
            padding="longest",
            return_tensors="pt",
        ).to(DEVICE)

        # 4. Generate
        with torch.no_grad():
            generated_tokens = self._model.generate(
                **inputs,
                num_beams=INDICTRANS_NUM_BEAMS,
                max_length=INDICTRANS_MAX_LENGTH,
            )

        # 5. Decode
        raw_translations: list[str] = self._tokenizer.batch_decode(
            generated_tokens,
            skip_special_tokens=True,
        )

        # 6. Postprocess
        translations = _postprocess_batch(raw_translations, tgt_lang)

        # Log a preview of the first few translations
        for i, (src, tgt) in enumerate(zip(texts[:3], translations[:3])):
            logger.debug(
                "  [%d] %s  →  %s",
                i,
                src[:50],
                tgt[:50],
            )

        return translations

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _ensure_loaded(self) -> None:
        """Load the model and tokenizer on first call."""
        if self._loaded:
            return

        logger.info(
            "Loading IndicTrans2 model: %s  (device=%s)",
            INDICTRANS_MODEL_NAME,
            DEVICE,
        )

        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        self._tokenizer = AutoTokenizer.from_pretrained(
            INDICTRANS_MODEL_NAME,
            trust_remote_code=True,
        )

        self._model = AutoModelForSeq2SeqLM.from_pretrained(
            INDICTRANS_MODEL_NAME,
            trust_remote_code=True,
            torch_dtype=torch.float16 if DEVICE == "cuda" else torch.float32,
        ).to(DEVICE)

        self._model.eval()

        self._loaded = True
        logger.info("IndicTrans2 model loaded successfully.")


# Module-level singleton — shared across calls
_translator: IndicTranslator = IndicTranslator()


def translate_segments(
    segments: list[SpeakerSegment],
    tgt_lang_flores: str,
) -> list[TranslatedSegment]:
    """
    Translate all *segments* from Hindi into the target language.

    Parameters
    ----------
    segments : list[SpeakerSegment]
        Diarized segments from Phase 2.
    tgt_lang_flores : str
        Target language FLORES-200 code (e.g. ``"ben_Beng"``).

    Returns
    -------
    list[TranslatedSegment]
        Segments enriched with translated text, preserving order and timing.
    """
    if not segments:
        logger.warning("Phase 3 — no segments to translate.")
        return []

    texts = [seg.transcript for seg in segments]

    # Batch-translate all texts in one model call for efficiency
    translations = _translator.translate_batch(
        texts=texts,
        src_lang=INDICTRANS_SRC_LANG,
        tgt_lang=tgt_lang_flores,
    )

    if len(translations) != len(segments):
        raise RuntimeError(
            f"Translation count mismatch: got {len(translations)} "
            f"translations for {len(segments)} segments."
        )

    translated: list[TranslatedSegment] = []
    for seg, trans_text in zip(segments, translations):
        translated.append(
            TranslatedSegment(
                speaker_id=seg.speaker_id,
                original_text=seg.transcript,
                translated_text=trans_text,
                target_lang=tgt_lang_flores,
                start_time=seg.start_time,
                end_time=seg.end_time,
            )
        )

    logger.info(
        "Phase 3 — translated %d segments to %s",
        len(translated),
        tgt_lang_flores,
    )
    return translated

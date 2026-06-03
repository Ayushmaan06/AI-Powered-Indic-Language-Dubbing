# Dubbing Pipeline — Walkthrough

## Summary

Built a modular, production-ready Python dubbing pipeline that processes `.mp4` yoga videos through 5 phases, producing dubbed outputs in every target language listed in `lang.txt`.

## Architecture

```mermaid
flowchart TD
    A["input_videos/*.mp4"] --> P0["Phase 0: Extract Audio<br/>(ffmpeg → 16kHz mono WAV)"]
    P0 --> P1["Phase 1: Source Separation<br/>(demucs → vocals + background)"]
    P1 --> |vocals.wav| P2["Phase 2: Diarized STT<br/>(Sarvam saaras:v3, codemix)"]
    P1 --> |background.wav| P5b
    P2 --> |SpeakerSegments| LOOP["For each language in lang.txt"]
    
    LOOP --> P3["Phase 3: Translation<br/>(IndicTrans2 1B)"]
    P3 --> P4["Phase 4: TTS<br/>(Sarvam bulbul:v2)"]
    P4 --> P5a["Phase 5a: WSOLA Alignment<br/>(pyrubberband)"]
    P5a --> P5b["Phase 5b: Ducking + Mix<br/>(librosa + ffmpeg mux)"]
    P5b --> OUT["output_videos/{stem}_{lang}.mp4"]
```

## Files Created/Modified

| File | Role |
|------|------|
| [config.py](file:///d:/habuild/dub/config.py) | API keys, constants, language registry, logging |
| [models.py](file:///d:/habuild/dub/models.py) | `SpeakerSegment` → `TranslatedSegment` → `TTSSegment` → `AlignedSegment` |
| [lang.txt](file:///d:/habuild/dub/lang.txt) | Target languages (currently: bengali) |
| [phases/\_\_init\_\_.py](file:///d:/habuild/dub/phases/__init__.py) | Package init with re-exports |
| [phases/extraction.py](file:///d:/habuild/dub/phases/extraction.py) | Phase 0 — ffmpeg audio extraction |
| [phases/separation.py](file:///d:/habuild/dub/phases/separation.py) | Phase 1 — demucs vocal separation |
| [phases/stt.py](file:///d:/habuild/dub/phases/stt.py) | Phase 2 — Sarvam batch STT with diarization |
| [phases/translation.py](file:///d:/habuild/dub/phases/translation.py) | Phase 3 — IndicTrans2 translation (real) |
| [phases/tts.py](file:///d:/habuild/dub/phases/tts.py) | Phase 4 — Sarvam bulbul:v2 TTS (real) |
| [phases/alignment.py](file:///d:/habuild/dub/phases/alignment.py) | Phase 5a — WSOLA time-stretching |
| [phases/mixing.py](file:///d:/habuild/dub/phases/mixing.py) | Phase 5b — ducking, mixing, video mux |
| [pipeline.py](file:///d:/habuild/dub/pipeline.py) | `DubbingPipeline` orchestrator class |
| [main.py](file:///d:/habuild/dub/main.py) | CLI entry point with batch processing |
| [pyproject.toml](file:///d:/habuild/dub/pyproject.toml) | Updated dependencies |
| [.gitignore](file:///d:/habuild/dub/.gitignore) | Added output/processing dirs |

## Key Design Decisions

1. **Phases 0–2 run once per video**, Phases 3–5 loop per target language — avoids redundant extraction/STT
2. **IndicTrans2 is lazy-loaded as a singleton** — the 1B-param model loads once into memory and is reused across all segments and languages
3. **Sarvam TTS rate-limiting** — 1s inter-call delay + exponential backoff retries (3 attempts) to handle HTTP 429
4. **Text chunking** for TTS segments > 1500 chars (bulbul:v2 limit) — splits at sentence boundaries
5. **WSOLA stretch ratio clamped** to 0.3–3.0× to prevent audio artefacts
6. **Overlapping speech** — mixed with 0.7× gain per overlap layer
7. **Background ducking** — 85% amplitude during speech with 50ms crossfade ramps
8. **Peak normalisation** to -1 dBFS prevents clipping in the final mix
9. **Per-video and per-language error isolation** — failures are logged and skipped

## Setup Before Running

```bash
# 1. Set API key
export SARVAM_API_KEY="your-key-here"

# 2. Install IndicTransToolkit (required for Phase 3)
git clone https://github.com/VarunGumma/IndicTransToolkit.git
pip install --editable ./IndicTransToolkit

# 3. Install rubberband CLI (required for Phase 5a)
# Windows: choco install rubberband
# macOS:   brew install rubberband
# Linux:   apt install rubberband-cli

# 4. Sync dependencies
uv sync

# 5. Place videos and run
cp your_yoga_video.mp4 input_videos/
uv run python main.py
```

## Validation

- ✓ All 12 Python modules pass `py_compile` (zero syntax errors)
- ⏳ Import verification running (waiting for dependency resolution)

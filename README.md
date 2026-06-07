# 🎥 AI-Powered Indic Dubbing Pipeline

An automated, end-to-end AI pipeline to translate and dub **Hinglish / Hindi videos** into multiple **Indic languages** (e.g., Bengali, Tamil, Telugu, Kannada, Malayalam, Marathi, Gujarati, Punjabi, Odia, and English). 

The system leverages **Sarvam AI APIs** for state-of-the-art speech-to-text and text-to-speech, **IndicTrans2** (by AI4Bharat) for high-fidelity translation, and advanced audio processing algorithms to produce professional-grade dubbed videos with preserved background tracks, ducking, vocal EQ, and room reverb.

---

## ✨ Features & Technologies

### 1. 🎤 Diarized Speech-to-Text (Sarvam AI)
* Utilizes Sarvam's `saaras:v3` ASR model in `codemix` mode (optimised for code-mixed Hinglish and colloquial Hindi).
* Automatically diarizes multi-speaker audio (default configured for 2 speakers) to capture precise speaker IDs and sentence-level time boundaries.

### 2. 🤖 Translation (IndicTrans2 via HuggingFace)
* Translates transcribed Hindi text into the target Indic languages using the `ai4bharat/indictrans2-indic-indic-dist-320M` model.
* **No `IndicTransToolkit` required:** Crucial preprocessing (Unicode NFC normalization, language-tag injections) and postprocessing are implemented directly in Python to bypass Cython compile errors on Windows.

### 3. 🗣️ Text-to-Speech (Sarvam AI)
* Converts translated segments back into natural-sounding speech using the `bulbul:v3` voice model.
* Maps distinct diarized speaker IDs to specific synthetic voices (e.g., `shubh` or custom configurations).
* Handles long-text chunks exceeding API limits by automatically dividing text at sentence boundaries and joining raw PCM chunks seamlessly.

### 4. 🎛️ Source Separation (Demucs)
* Splits the original video's audio track into **vocal** (speech) and **background** (music, noise, sound effects) stems using Facebook's `htdemucs` model.
* Ensures the original background ambiance, laughter, and music remain fully intact in the final output.

### 5. ⏱️ WSOLA Time-Alignment (`pyrubberband`)
* Uses high-quality Waveform Similarity Overlap-Add (WSOLA) time-stretching via `pyrubberband` to stretch or squeeze synthetic TTS audio to match the original speaker's exact speaking window.
* Clamps stretch ratios between `0.3x` and `3.0x` to prevent audio artifacts.

### 6. 🎚️ Studio-Grade Audio Mixing
* **Background Ducking:** Smoothly ducks the background track to a configurable factor (e.g., `85%` amplitude) whenever speech is active, utilizing a `50 ms` linear crossfade to prevent audio pops.
* **Vocal Warmth Enhancement:** Applies a peaking parametric EQ (+4 dB boost at 200 Hz for warmth, -2 dB cut at 5 kHz to remove harsh digital sibilance) and a subtle convolution reverb simulating a treated studio environment (8% wet mix).
* **Clipping Protection:** Peak-normalizes the final mix to `-1 dBFS` before muxing.
* **Fast Video Muxing:** Combines the final audio track with the original video stream without re-encoding the video frames (`vcodec='copy'`), keeping the video quality pristine and execution fast.

### 7. 💾 Layered Caching System
* Every step (Extraction, Separation, STT, Translation, TTS, Mixing) checks for existing files.
* If a run is interrupted or rerun, it resumes from the last completed stage, avoiding expensive API calls.

---

## 🏗️ Architecture & Pipeline Flow

The pipeline is split into **6 distinct phases**:

```mermaid
graph TD
    A[Input Video .mp4] -->|Phase 0: ffmpeg| B[Original Audio .wav]
    B -->|Phase 1: Demucs| C[Vocals.wav]
    B -->|Phase 1: Demucs| D[Background.wav]
    C -->|Phase 2: Sarvam STT| E[Diarized Transcript JSON]
    E -->|Phase 3: IndicTrans2| F[Translated Segments JSON]
    F -->|Phase 4: Sarvam TTS| G[TTS Audio WAVs]
    G & D -->|Phase 5: pyrubberband + mixing| H[Final Dubbed Video .mp4]
```

* **Phases 0–2 (Audio Extraction, Separation, STT)** run **once** per video.
* **Phases 3–5 (Translation, TTS, Alignment, Mixing/Muxing)** run **per target language**, allowing you to generate multiple language versions from a single input video in one run.

---

## 📁 Repository Structure

* [main.py]() — CLI entry point to batch-process all videos.
* [config.py](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/config.py) — Central configurations (API keys, audio settings, EQ boosts, language registry).
* [pipeline.py](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/pipeline.py) — The main pipeline orchestrator (`DubbingPipeline` class).
* [models.py](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/models.py) — Dataclasses for segment representation (Speaker, Translated, TTS, and Aligned).
* [rerun_mixing.py](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/rerun_mixing.py) — A utility script to re-run alignment and mixing (Phase 5) instantly without making new API calls.
* **[phases/](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/phases)** — Phase implementations:
  * [extraction.py](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/phases/extraction.py) — Video to WAV audio extraction.
  * [separation.py](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/phases/separation.py) — Demucs-based vocals/music separation.
  * [stt.py](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/phases/stt.py) — Diarized Speech-to-Text using Sarvam API.
  * [translation.py](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/phases/translation.py) — IndicTrans2 batch translation logic.
  * [tts.py](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/phases/tts.py) — Text-to-Speech generation using Sarvam API.
  * [alignment.py](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/phases/alignment.py) — WSOLA-based time alignment.
  * [mixing.py](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/phases/mixing.py) — Background ducking, studio EQ, reverb, and video muxing.

---

## ⚙️ Installation & Setup

### 1. System Prerequisites
The pipeline requires **FFmpeg** and the **Rubber Band Library** binary command line utility to be installed on your system and added to your system's `PATH`.

* **FFmpeg:** [Download FFmpeg](https://ffmpeg.org/download.html)
* **Rubber Band CLI:** [Download Rubber Band CLI](https://breakfastquay.com/rubberband/) (required by `pyrubberband`)

### 2. Python Environment Setup
We recommend using [uv](https://github.com/astral-sh/uv) for fast, dependency-isolated package management.

```bash
# Clone the repository
git clone <repository_url>
cd dub

# Install dependencies using uv
uv sync
```

Alternatively, install via `pip`:
```bash
pip install -r requirements.txt
```

### 3. API Key Setup
Create a [.env](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/.env) file in the root directory and add your Sarvam AI API Key:

```env
SARVAM_API_KEY="your_sarvam_api_subscription_key_here"
```

---

## 🚀 Usage

### 1. Prepare Inputs
* Place your input `.mp4` videos in the `input_videos/` directory.
* Write your target languages in [lang.txt](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/lang.txt) (one language per line).

Example [lang.txt](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/lang.txt):
```txt
bengali
tamil
telugu
```

*Supported Target Languages:* `bengali`, `hindi`, `tamil`, `telugu`, `kannada`, `malayalam`, `marathi`, `gujarati`, `punjabi`, `odia`, and `english`.

### 2. Run the Pipeline
Execute the CLI to process all videos:

```bash
# Using uv (recommended)
uv run python main.py

# Or regular python environment
python main.py
```

Outputs will be saved in `output_videos/` (e.g., `my_video_bengali.mp4`, `my_video_tamil.mp4`).

### 3. Adjusting Audio & Mixing (No-API Re-mixing)
If you want to fine-tune the mix parameters (e.g. adjust ducking volume, tweak the EQ boost, change reverb mix, or modify segment alignment) without spending money on STT or TTS API calls:

1. Update the parameters in [config.py](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/config.py) (e.g. `BACKGROUND_DUCK_FACTOR`, parametric EQ values).
2. Execute the re-mixing script:
```bash
uv run python rerun_mixing.py
```
This reads existing intermediate WAV caches under `processing/` and regenerates the output videos in seconds!

---

## 🛠️ Configuration Guide

Parameters in [config.py](https://github.com/Ayushmaan06/AI-Powered-Indic-Language-Dubbing/blob/main/config.py) can be customised:

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `BACKGROUND_DUCK_FACTOR` | `float` | `0.85` | Background volume multiplier during active speech (`0.0` = mute, `1.0` = full). |
| `DUCK_CROSSFADE_MS` | `int` | `50` | Transition ramp duration in ms for ducking in and out. |
| `TTS_INTER_CALL_DELAY_S` | `float` | `1.0` | Pause duration between individual Sarvam TTS API calls to avoid rate limits. |
| `SPEAKER_VOICE_MAP` | `dict` | `{"0": "shubh", "1": "shubh"}` | Mapping from diarized speaker ID to Sarvam synthetic voice. |
| `SAMPLE_RATE` | `int` | `16000` | Target audio sample rate (16 kHz, required by Sarvam PCM). |
| `INDICTRANS_MODEL_NAME` | `str` | `ai4bharat/indictrans2...` | HuggingFace path to the translation model. |

---

> [!NOTE]
> All processing artifacts (such as separated tracks, diarization transcripts, translations, and synthesized audio chunks) are saved inside the `processing/` folder, structured by video name. You can safely clear this directory if you need to free up disk space or force a complete re-run from scratch.

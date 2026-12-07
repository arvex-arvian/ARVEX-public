# Voice clone spike findings (#128)

**Status: run on Dilshan's PC on 2026-10-26. Picked: OpenVoice v2 over Kokoro, built in `arvex/voiceclone_openvoice.py` (#133).**

The PC has no NVIDIA GPU (Intel UHD graphics), so everything below ran on the CPU. The recording was 92 s of Dilshan reading `read-this-for-my-voice.md`, converted to 24 kHz mono WAV with its metadata stripped. It lives in `data\voice\` on the PC and never goes in git.

## How to run

```
python -m venv .venv-clone
.venv-clone\Scripts\activate
pip install -r prototypes/voice-clone/requirements.txt
python prototypes/voice-clone/clone_spike.py C:\path\to\my-voice.wav
```

Samples go to `prototypes/voice-clone/samples/`. That folder, `*.wav` in `prototypes/voice-clone/`, `data/` and `.venv-*/` are git-ignored. The script never opens the microphone.

## Engines

| Engine | Time per sentence on the PC | Licence (recheck) | Result |
| --- | --- | --- | --- |
| F5-TTS | 126, 176 and 368 s (budget 0.7 s) | Code MIT, official weights CC-BY-NC | Far too slow without a GPU |
| XTTS-v2 | not run | Coqui Public Model Licence (non-commercial) | Withdrawn: needs a licence prompt, can't share a venv with F5, and is no faster on a CPU |
| OpenVoice v2 over Kokoro | Kokoro 1.0-1.8 s plus 1.4-2.8 s to convert (about real time) | MIT | Picked |

OpenVoice's tone colour converter takes a Kokoro sentence and swaps its timbre for Dilshan's (tau 0.3). Closest base voice by speaker-embedding cosine similarity to the recording: `bm_lewis` 0.766, `am_onyx` 0.634, `am_michael` 0.631. `bm_lewis` is the default (`ARVEX_CLONE_BASE_VOICE`).

## Versions

- OpenVoice: git `74a1d147b17a8c3092dd5430504bd83ef6c7eb23`, installed with `--no-deps` (it pins numpy 1.22 and librosa 0.9.1).
- torch 2.14.1+cpu.
- Converter checkpoint: Hugging Face `myshell-ai/OpenVoiceV2` at commit `f36e7edf`, `converter/config.json` (SHA-256 `9dfff603…`) and `converter/checkpoint.pth` (`9652c27e…`); the setup script checks both. The old S3 zip link is dead.
- Tested with librosa 0.11.0, numpy 2.4.6, soundfile 0.14.0, kokoro-onnx 0.6.1.

ARVEX's own engine on the PC (#617): load 16 s in the background, then 1.8 / 2.0 / 2.7 s for 2.5 / 3.1 / 4.8 s of speech, so faster than real time.

`scripts\setup-own-voice.bat` installs all of this into ARVEX's `.venv`.

## PC gotchas

- The Microsoft Store Python makes pip's cache paths too long; a short `--cache-dir` (for example `C:\Users\dilsh\pc`) fixes it.
- torchcodec needs FFmpeg DLLs; reading audio with soundfile avoids it.
- At the pinned commit `ToneColorConverter(..., enable_watermark=False)` raises a TypeError (the keyword reaches the base class), and without it wavmark is loaded. `make_converter` sets the converter up without the watermark.
- The speaker embedding comes straight from the whole recording; OpenVoice's VAD-based `se_extractor` downloads another model and was not needed.

## What is left

- Streaming: first audio still waits for the whole sentence (about 2.5 s).
- A listening test by Dilshan of the three base voices.

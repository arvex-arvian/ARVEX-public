## Recipes

**Noisy room, ARVEX keeps waking up:** `ARVEX_VAD_THRESHOLD=3.5`, or `ARVEX_WAKE_ENABLED=false` and use the hotkey.

**ARVEX cuts me off mid-sentence:** `ARVEX_SILENCE_SECONDS=1.2`.

**Faster replies on a slow PC:** `ARVEX_WHISPER_MODEL=tiny.en`, `ARVEX_FOLLOW_UP_SECONDS=0`.

**Better recognition on a gaming PC with an NVIDIA GPU:** `ARVEX_WHISPER_MODEL=small.en`, `ARVEX_WHISPER_DEVICE=cuda`, `ARVEX_WHISPER_COMPUTE_TYPE=float16`.

**Deeper, slower voice:** `ARVEX_VOICE_PITCH=-6Hz`, `ARVEX_VOICE_RATE=-5%`. Other British male voices: `en-GB-ThomasNeural`, `en-GB-OliverNeural` (run `.venv\Scripts\python -m edge_tts --list-voices`).

**Speak even when the internet is down:** run `.venv\Scripts\python -m arvex --download-voice` once (setup does this for you). Since #514 this voice on the PC is the default (`ARVEX_TTS=local`), so the voice no longer changes when the internet drops. Set `ARVEX_TTS=auto` to go back to Ryan from Edge with the PC voice as a backup.

**Speak in your own voice:** two settings, two questions.

| Setting | Question it answers |
| --- | --- |
| `ARVEX_TTS` | Which stock voice chain: Edge, with the backup voice behind it |
| `ARVEX_TTS_ENGINE` | Does your cloned voice go in front of that chain (`clone`) or not (`edge`) |

The clone runs on this PC only, sentence by sentence: Kokoro speaks it in a base voice (`ARVEX_CLONE_BASE_VOICE`, default `bm_lewis`, the closest to Dilshan's recording) and OpenVoice v2 gives it the sound of your recording. It takes about 2.5 seconds per sentence on the PC's CPU. Set it up once: put your recording in `data\voice\` and double-click `scripts\setup-own-voice.bat` (it installs OpenVoice and downloads its converter into `models\openvoice\`, `ARVEX_CLONE_MODEL_DIR`). If it is missing, errors, is too slow (10 seconds) or returns no audio, that sentence is spoken by the `ARVEX_TTS` chain and one warning is logged. If you pick `clone` but your recording or the voice engine is missing, ARVEX starts on the normal voice and says so once. Say "ARVEX, change voice to Dilshan" or "ARVEX, use my voice" to switch, and "ARVEX, use your normal voice" to go back; the choice is saved over a restart. Once it is set up, your voice is also the last stop when you say "change voice". The clone is used only for ARVEX's spoken replies to you, never for anything sent to other people.

**ARVEX's deep voices (#514):** each preset blends Kokoro voices, then lowers the pitch to about 70 Hz with ffmpeg (it comes with the `imageio-ffmpeg` package, so nothing to install by hand). `clear`, `duo` and `heavy` also lift the part of the sound that makes words easy to follow. All of it runs on this PC; no audio leaves it. If ffmpeg fails, ARVEX still speaks, just without the deeper pitch, and logs one warning.

| Preset | Sample Dilshan picked | Sound |
| --- | --- | --- |
| `deep` (1) | 01 | Onyx, deep |
| `michael` (2) | 04 | Michael, deep |
| `clear` (3) | 22 | Onyx, deep and clear |
| `duo` (4) | 24 | Onyx and Lewis mixed, deep and clear |
| `heavy` (5) | 26 | Mostly Onyx with some Fenrir, heavy and clear |

**Face on a second monitor or TV:** start with `--no-browser`, open `http://127.0.0.1:8765/` (the default `ARVEX_PORT`) on that screen, click once and press F.


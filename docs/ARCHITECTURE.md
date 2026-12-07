# ARVEX architecture

ARVEX is one Python process (asyncio) plus a browser page. The Python side listens, thinks and makes speech; the browser shows the face and plays the speech.

This describes the Phase 1 design. The modules land one ticket at a time (see [ROADMAP.md](ROADMAP.md)), so a module named here may not be on `main` yet.

**Privacy boundary:** microphone audio and Whisper stay on the PC. Before the wake word or hotkey, an utterance is only transcribed locally to look for "ARVEX", then dropped. Only the question text goes to Claude and only the reply text goes to Edge TTS. Audio and transcripts are not written to disk. The server binds to `ARVEX_HOST` (default `127.0.0.1`, loopback only) and refuses other `Host` headers and WebSocket origins. See [PRIVACY.md](PRIVACY.md).

## Pipeline

```
 Microphone (sounddevice, 16 kHz, 30 ms frames, audio thread)
     |
     v
 SpeechSegmenter (audio.py)  -- energy VAD, adapts to room noise
     |  complete utterance (float32 array)
     v
 +-------------- idle ---------------+        +----------- listening ------------+
 | Whisper transcribes the segment   |        | Whisper transcribes the segment  |
 | WakeWordMatcher checks "ARVEX"    |        | -> the user's question           |
 +-----------------------------------+        +----------------------------------+
     ^  hotkey (keyboard thread), click, Space, typed text also start a turn
     |
     v
 Brain (brain/) -- streams Claude's reply, keeps the conversation
     |  text deltas
     v
 SentenceChunker + clean_for_speech (text.py)
     |  one sentence at a time
     v
 EdgeSynthesizer (tts.py) -- MP3 per sentence, synthesised while the previous one plays
     |  (FallbackSynthesizer: the local Kokoro voice, as WAV, when Edge fails)
     |
     v
 UIHub (hub.py) --WebSocket--> browser (web/app.js) plays the clip, measures loudness
     <-- "played" --              and drives the face (web/face.js)
```

Speaking starts as soon as the first sentence is ready, so ARVEX begins answering while Claude is still writing the rest.

## Modules

| Module | Responsibility |
| --- | --- |
| `config.py` | `Settings` from environment variables and `.env` |
| `audio.py` | `Microphone` (frames into an asyncio queue, mute while speaking) and `SpeechSegmenter` (start/end of speech, level 0..1) |
| `stt.py` | `WhisperTranscriber`: faster-whisper, loaded once, runs in a worker thread |
| `wake.py` | `WakeWordMatcher`: fuzzy match of "ARVEX" and its mishearings, returns any command said after it |
| `hotkey.py` | Global hotkey via `keyboard`, marshalled onto the event loop |
| `brain/` | `Brain` (a package, see the handbook): persona prompt, conversation history, streaming Claude requests, refusal handling, the backup brain and tool calls, one module each |
| `text.py` | Sentence chunking and markdown removal for speech |
| `tts.py` | `EdgeSynthesizer`: Edge neural voice to MP3. `KokoroSynthesizer`: backup British voice on the PC, to WAV. `FallbackSynthesizer`: Edge first, then the backup (`ARVEX_TTS`). `download_local_voice`: fetches and SHA-256-checks the backup voice's files |
| `hub.py` | `UIHub`: state, transcripts, levels and audio clips for connected browsers |
| `server.py` | aiohttp app: page, static files, `/ws`, `/audio/{id}`, `/health` |
| `assistant.py` | `Assistant`: the conversation loop and state machine |
| `launcher.py` | Opens the face and side screens in ARVEX's own app windows, one process each, and closes them again |
| `appwindow.py` | One app window (`python -m arvex.appwindow`): frameless, full screen, titled "ARVEX" with its icon, sound allowed (pywebview on WebView2) |
| `main.py` | CLI, wiring, start-up checks |

## State machine

```
            wake word / hotkey / click / Space
   +------+ ---------------------------------> +-----------+
   | idle |                                    | listening |
   +------+ <--- silence for 8 s, or Esc ----- +-----------+
     ^  |                                           | speech ended
     |  | typed text, or "ARVEX, <question>"        v
     |  +-------------------------------------> +----------+
     |                                          | thinking |  (transcribing, then waiting for Claude)
     |                                          +----------+
     |                                               | first sentence synthesised
     |                                               v
     |                                         +----------+
     |                                         | speaking |
     |                                         +----------+
     |                                               | reply finished
     |                                               v
     |   no follow-up within 6 s              +-----------+
     +--------------------------------------- | listening |  (follow-up, no wake word needed)
                                              +-----------+
   Any trigger or Esc while thinking/speaking interrupts and starts over.
```

After speaking, ARVEX goes to **listening** again for `ARVEX_FOLLOW_UP_SECONDS` so you can continue without the wake word. The microphone is muted (frames dropped) while thinking. While speaking it only listens for a barge-in (`ARVEX_BARGE_IN`): speech that stays well above both the room's noise and the loudest echo of ARVEX's own voice (learned over recent replies) for 150 ms stops the clip and starts listening. The first 600 ms of each clip are ignored, because playback starts late and the voice ramps up. Each barge-in logs the levels it compared. With echo cancelling (`ARVEX_ECHO_CANCEL`, `arvex/echo.py`) the mic is cleaned first: a frequency-domain NLMS filter subtracts what the PC plays (WASAPI loopback), after a cross-correlation finds the speaker delay. Then only 250 ms of each clip are ignored and 500 ms before the cut-in are kept, so the first words are transcribed. With barge-in off, ARVEX listens only for the wake word while it speaks. Only the part of the answer that was spoken stays in the history.

The mic router (`Assistant._mic_router`) is the only reader of microphone frames. It sends them to the wake-word segmenter when idle, to the listening segmenter when listening, and drops them otherwise.

## WebSocket protocol

Backend to face:

| Message | Meaning |
| --- | --- |
| `{"type":"state","state":"thinking","detail":"transcribing"}` | Change state. `detail` is `""`, `"follow-up"` or `"transcribing"`. The first state message after connecting also has `"build"`, which changes on every ARVEX start; the face reloads itself when it sees a new one, so an open tab runs the updated face. It also has `"face"`, the `ARVEX_FACE` design to show unless the page was opened with `?face=` |
| `{"type":"face","face":"hologram"}` | Show this face design, or `"next"` for the next one (from a spoken face command) |
| `{"type":"level","value":0.42}` | Mic level (about 15 per second while listening, dimmer while idle) |
| `{"type":"transcript","role":"user"\|"assistant"\|"system","text":"...","final":true}` | Subtitles |
| `{"type":"speak","id":"7","url":"/audio/7","text":"..."}` | Play this clip, then reply `played` |
| `{"type":"stop_audio"}` | Stop playback now |
| `{"type":"error","message":"..."}` | Show a toast |

Face to backend: `{"type":"trigger"}`, `{"type":"ask","text":"..."}`, `{"type":"stop"}`, `{"type":"reset"}`, `{"type":"played","id":"7"}`.

The backend waits for `played` (or a timeout based on clip length) before sending the next sentence, which keeps the face's speaking animation and the voice in step.

## Concurrency

- Everything runs on one asyncio loop.
- The audio callback (PortAudio thread) and the hotkey callback (keyboard thread) only use `loop.call_soon_threadsafe`.
- Whisper runs in `asyncio.to_thread`, so the face keeps animating while it transcribes.
- TTS for later sentences runs as tasks while earlier ones play.
- Interrupts: triggers, typed questions and Esc arrive as events on one queue. While ARVEX thinks or speaks, `_respond` waits on the reply and the queue at once. The first event wins: the Claude stream, pending TTS tasks and playback are cancelled (`stop_audio`), and the event is handled next. Events are handled one at a time, so two triggers at once just restart the turn twice in a row.
- A transcription already running in a thread can't be cancelled. An event that arrives meanwhile waits in the queue, and as soon as the reply starts it interrupts it.
- Message shapes are defined in `arvex/hub.py` (backend) and `web/app.js` (face); the tables above mirror them.

## Testing

Every component takes its collaborators as arguments, so `tests/fakes.py` provides a fake mic, transcriber, Claude client, synthesiser and browser. The loop tests drive full conversations with synthetic audio and need no hardware or API key.

# Record your voice for ARVEX

ARVEX can learn what your voice sounds like. Then it can:

- ignore the TV and other people ("only listen to me"),
- run risky actions only for your voice (voice lock),
- give family members their own, smaller set of things they can ask for.

Your recording stays on this PC. ARVEX keeps only a small voiceprint (a list of numbers) in `data\voice\`. It never sends your voice anywhere for this.

## 1. Install the voice packages (once)

Voice ID needs two extra packages. Open the ARVEX folder in Command Prompt and run:

```bash
.venv\Scripts\python.exe -m pip install torch speechbrain
```

This download is large (about 1 to 2 GB). Without these packages, "learn my voice" only says "Voice ID isn't set up on this PC", `--enroll-voice` says voice ID needs them, and everything else keeps working.

## 2. Record your voice

Pick one way.

### Way A: by voice (easiest)

1. Start ARVEX as usual.
2. Say **"ARVEX, learn my voice"** (or press **L**). A screen opens on the face.
3. Read the six short sentences out loud, one at a time, in your normal voice. A meter shows that ARVEX can hear you.
4. Say **"Hello ARVEX"** at the end. The screen shows **Strong**, **OK** or **Weak**.
5. If it says **Weak**, say **"more"** to record three more lines.

Say **"cancel"** at any time. Nothing is saved until the end, so your old voiceprint stays as it was.

### Way B: from a recording

1. Open **Sound Recorder** (press Start and type "Sound Recorder").
2. Click **...** at the top right, then **Settings**, and set **Recording format** to **WAV**.
3. Click the red button and talk for **20 to 30 seconds**: read a page aloud, or describe your day. You need at least 3 seconds of clear speech; more is better.
4. Click stop. Right-click the recording, choose **Show in folder**, and copy the file into the ARVEX folder as `my-voice.wav`.
5. In Command Prompt, in the ARVEX folder, run:

```bash
.venv\Scripts\python.exe -m arvex --enroll-voice my-voice.wav
```

It says "Voiceprint saved." (or "Voiceprint replaced."). You can delete the WAV file afterwards.

### Tips for a good recording

- Sit where you usually talk to ARVEX, with the same microphone.
- Make it quiet: turn off the TV and music, close the window.
- Talk normally, not slowly or loudly.
- Re-record if you get a cold or change microphones.

## 3. Turn it on

These voice commands work right away and last until ARVEX restarts:

| Say | What happens |
| --- | --- |
| "only listen to me" | ARVEX ignores voices it doesn't know, like the TV |
| "voice lock on" | Risky actions need your voice, and so does the "yes" to them |
| "who did you hear?" | The last voices ARVEX ignored, so you can see it working |

To keep them on after a restart, set these in `.env`:

```
ARVEX_LISTEN_TO=enrolled
ARVEX_VOICE_LOCK=actions
```

## 4. Family members (optional)

Each person records their own voice the same way as Way B, with their name (lower case, no spaces) as the profile:

```bash
.venv\Scripts\python.exe -m arvex --enroll-voice amma.wav --profile amma
```

A new person starts as a **guest**. Give them more with your own voice:

| Say | What happens |
| --- | --- |
| "make amma family" | Amma can also change the volume, play or pause, and open a website |
| "make thambi a guest" | Back to the guest basics: chat, time, weather, timers |
| "who's enrolled?" | Lists everyone and their level |
| "forget thambi's voice" | Deletes their voiceprint |

Family and guests never get your notes, mail, memory, earning, office, passwords or messages, and never an action that needs a yes. The full table is in [VOICE_COMMANDS.md](VOICE_COMMANDS.md), under "Family voices".

## 5. Remove your voiceprint

```bash
.venv\Scripts\python.exe -m arvex --delete-voice
```

Add `--profile amma` to remove a family member's. This deletes the voiceprint and the stored recording.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| "Voice ID needs extra packages" | Do step 1 |
| ARVEX says "Voice ID isn't set up on this PC, so I can't learn your voice right now." | Do step 1, and check a microphone is connected |
| "I couldn't read that file as a WAV recording" | Check the Sound Recorder format is WAV (step 2, Way B) and the file name is right |
| The result is **Weak**, or voice lock often doesn't recognise you | Record again somewhere quieter, with more speech |
| ARVEX ignores you | Say "listen to anyone", then record again. You can also press the hotkey: it always counts as you |

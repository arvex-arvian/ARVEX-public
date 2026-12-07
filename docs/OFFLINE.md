# Running ARVEX offline

ARVEX can keep listening, thinking and talking with the internet down: on a trip, with the router off, or when Claude can't be reached. This page says how to set it up, what still works, and how to check it before you need it. It is written from the code on `main` (27 Nov 2026, #42).

## Set it up (once, while you still have internet)

You need three things on this PC. The offline installer sets up all three at once ([SETUP_WINDOWS.md](SETUP_WINDOWS.md#no-internet-the-offline-installer)); on a normal install, do these:

1. **Hearing.** Run ARVEX once with internet, so the speech-to-text model (`small.en`) is downloaded. After that it never needs the internet.
2. **Voice.** Download the offline voice once:

   ```bat
   .venv\Scripts\python -m arvex --download-voice
   ```

   ARVEX still speaks with the Edge voice when it can, and switches to this one by itself when Edge fails.
3. **Brain.** Install Ollama and a small model, and point ARVEX at it. The steps are in [LOCAL_BRAIN.md](LOCAL_BRAIN.md). In short: install Ollama, run `ollama pull qwen2.5:3b`, and set `ARVEX_BACKUP_BRAIN=ollama` in `.env`.

Then ask **"ARVEX, can you work offline?"** It says in one sentence which of the brain, hearing and voice are ready on this PC, and what is missing.

**Prove it** before a trip, end to end, with no mic or speakers needed:

```bat
.venv\Scripts\python -m arvex.offline_check
```

With every connection off the PC blocked for the run, the offline voice speaks "ARVEX, what time is it", the speech-to-text model hears it back, the wake word catches it and the backup brain answers. Each step prints PASS, FAIL or SKIP with what to do, then one line saying whether the voice path works with no internet. Nothing is played, recorded or sent. It saves the result (date, each step's PASS/FAIL/SKIP and seconds, never what it heard) to `data/offline-check.json`, so later you can ask **"ARVEX, did the offline check pass?"**

## What happens when the internet goes

Nothing needs switching. ARVEX notices when Claude fails to answer, and:

- **The backup brain answers** that turn and every turn for the next minute, without trying Claude again (10 minutes if Claude refused the key or ran out of credit). It says at most once each clock hour: "I can't reach Claude just now, so my backup brain is answering." After that minute, the next question tries Claude first again.
- **The voice** switches to the offline voice when Edge fails twice in a row, stays on it for a minute, then tries Edge again.
- **The first offline question is slow**: ARVEX waits for Claude and Edge to fail first. The questions after it are quick while those minutes last.

If the backup brain fails too, ARVEX says: "I can't reach Claude or my backup brain just now. My built-in commands still work."

## What works offline

| Works | Works partly | Needs the internet |
| --- | --- | --- |
| The wake word and the hotkey | Timers: "set a timer for 10 minutes", "how long left?" and the stopwatch work; alarms ("wake me at 7") need Claude | Web search, the weather, news, email and phone pushes |
| Speech to text | Reminders: ringing and "snooze" work; adding, listing or cancelling a reminder needs Claude | Finding and reading files |
| The voice, in English | PC control: volume and "open <app>" work; brightness, media keys, lock, sleep and shut down need Claude | The Sinhala voice (ARVEX says a short English line and shows the text instead) |
| The face, and built-in commands | Lists: only when the backup brain may use tools ("let the free brain use tools") | Remembered facts ("what's my wife's name?") |
| Chatting with the backup brain | "What did we talk about yesterday?" searches the daily log on this PC, once you have turned it on ("turn on the daily log") | Meeting notes (they use a model that isn't in the offline installer) |

The backup brain never gets PC, file or memory tools, online or offline. That is a safety rule, not a gap.

## Things to know

- **It is more private.** With the internet down, nothing leaves the PC.
- **Small models make more mistakes.** The backup brain is a 3-billion-parameter model: fine for chat and simple answers, weaker at long or tricky ones. It says plainly when it can't search the web, read email or act on the PC.
- **"Turn off free models"** switches the backup brain off. Then offline ARVEX has only its built-in commands.
- **Local first** (`ARVEX_LOCAL_FIRST=true`, or say "use local first") sends easy questions to the backup brain even when you are online, which saves Claude usage. Steps in [LOCAL_BRAIN.md](LOCAL_BRAIN.md).

## If it doesn't work

| What you notice | What to do |
| --- | --- |
| "I can't answer that: there's no Claude key and no backup brain set up." | Set up the backup brain ([LOCAL_BRAIN.md](LOCAL_BRAIN.md)) |
| "Can you work offline?" says the brain isn't ready | Start Ollama (it runs in the system tray) and check `ollama list` shows the model |
| ARVEX goes quiet with the internet down | The offline voice isn't downloaded: run `.venv\Scripts\python -m arvex --download-voice` while you have internet |
| ARVEX doesn't hear you at all offline | The speech-to-text model was never downloaded: start ARVEX once with internet |
| The first answer offline takes a long time | Expected: ARVEX waits for Claude and Edge to fail first. The next ones are quick |

All the voice commands are in [VOICE_COMMANDS.md](VOICE_COMMANDS.md). How it works inside is in the design notes ([phase-2.md](design/phase-2.md)).

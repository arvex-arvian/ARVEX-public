# Offline ARVEX: what works with the internet down

Ticket #23 (was GitHub #163), part of Phase 3 ([phase-2.md](phase-2.md#phase-3-arvexs-own-model)). Written from the code on `main` (904685d) on 27 Nov 2026. Ticket numbers are this tracker's, with the old GitHub number in brackets where [phase-2.md](phase-2.md) uses it.

Setup for the local parts: [LOCAL_BRAIN.md](../LOCAL_BRAIN.md) (the backup brain) and [SETUP_WINDOWS.md](../SETUP_WINDOWS.md#no-internet-the-offline-installer) (the offline installer).

## What works with the internet down

| Part | Offline? | What it uses offline | Code |
| --- | --- | --- | --- |
| Wake word / hotkey | yes | fuzzy match of "ARVEX" on the local transcript; the global hotkey | `arvex/wake.py`, `arvex/hotkey.py` |
| Speech to text | yes | faster-whisper on this PC | `arvex/stt.py`, `arvex/stt_decode.py` |
| Brain | partly | the backup brain (Ollama, LM Studio or llama.cpp) if one is set up and free models are on; otherwise built-in commands only | `arvex/brain/claude.py`, `arvex/brain/backup.py`, `arvex/brain/local.py`, `arvex/providers/` |
| Built-in commands | yes, mostly | skills matched on this PC, and the command router's local pass (no network) | `arvex/skills/`, `arvex/intent.py`, `arvex/intent_local.py` |
| Voice (English) | yes | Kokoro on this PC when Edge fails | `arvex/tts_fallback.py`, `arvex/tts.py` |
| Voice (Sinhala) | **no** | nothing: Edge only. ARVEX says a short English line and shows the text on screen | `arvex/tts_sinhala.py` |
| Face | yes | the local server and WebSocket on 127.0.0.1, and the page's own files | `arvex/server.py`, `web/` |
| Memory | partly | "what did we talk about yesterday?" searches the daily log on this PC. Remembered facts are looked up on this PC (`memory.recall()`) but only go into Claude's request as notes; the backup brain gets no notes | `arvex/skills/daily_log.py`, `arvex/daylog_search.py`, `arvex/memory.py`, `arvex/brain/context.py` |
| Timers / stopwatch | partly | "set a timer for 10 minutes" usually goes through the router's local pass (it needs a clear winner; unusual wordings go to the brain); "how long left?", "cancel the timer" and the stopwatch are matched locally. Alarms ("wake me at 7") need Claude | `arvex/skills/timers.py`, `arvex/intent_slots.py` |
| Reminders | partly | ringing and "snooze" are local. Adding, listing and cancelling need Claude | `arvex/skills/reminders.py` |
| Lists | only with local tools on | `lists` is one of the backup brain's `LOCAL_TOOLS`, which are off by default (`ARVEX_LOCAL_TOOLS`) | `arvex/local_tools.py`, `arvex/tools/lists.py` |
| PC control | partly | volume up/down/set/mute and "open <app>" go through the router's local pass. Brightness, media keys, lock, sleep and shut down need Claude: PC tools are never given to the local brain | `arvex/skills/pc.py`, `arvex/skills/apps.py`, `arvex/skills/_pc_skill.py` |
| Files | no | find and read are Claude tools; the local brain never gets them | `arvex/skills/files.py` |
| Web, weather, email, phone push | no | weather (also one of the backup brain's `LOCAL_TOOLS`) tells Claude it can't reach the web; mail says "I couldn't reach your mail." | `arvex/tools/weather.py`, `arvex/tools/email_text.py`, `arvex/notify/` |

## How ARVEX notices it is offline and switches

**Nothing pings the network.** ARVEX finds out when a call fails. There is no global "offline" state and no event to the face (that is #40, was GitHub #180).

### Brain (`arvex/brain/claude.py`, `arvex/brain/fallbacks.py`, `arvex/brain/backup.py`)

1. Claude raises an error *before any words were said*, and `claude_unavailable(exc)` is true: no connection or a timeout, 429, 5xx, 401/402/403, or 400 "credit balance".
2. ARVEX stops trying Claude for **60 s** (`RETRY_CLAUDE_SECONDS`), or **600 s** for a refused key or no credit (`RETRY_CLAUDE_KEY_SECONDS`).
3. The backup brain answers this turn and every turn until then, without trying Claude. Before its first word it says "I can't reach Claude just now, so my backup brain is answering." at most once per clock hour.
4. **Switching back:** the first turn after that time tries Claude again. Nothing runs in the background.

Other cases:

- Backup fails too: "I can't reach Claude or my backup brain just now. My built-in commands still work."
- No Claude key and no backup: "I can't answer that: there's no Claude key and no backup brain set up. My built-in commands still work."
- "Turn off free models" switches the backup off (`_backup_on()`). Guest turns never use the backup.
- **Local first** (`ARVEX_LOCAL_FIRST=1`, `arvex/router.py`): easy English questions go to the local brain first, online or not. It replies `PASS` when it can't answer well, and Claude answers instead.
- With no tools, the backup brain is told it can't act on the PC, read email or search the web, and to say so plainly when asked.

### Voice (`arvex/tts_fallback.py`)

1. Edge is tried with an **8 s** timeout. A dropped connection is retried **2** times, **0.3 s** apart; a timeout is not retried.
2. If Edge still fails, Kokoro speaks that sentence.
3. After **2 failed sentences in a row**, Kokoro stays on for **60 s**, then Edge is tried again.
4. If Kokoro itself fails while it is on, ARVEX goes straight back to Edge.

### What the first offline turn costs

The first offline turn waits for the Claude connection to fail (the client uses a 60 s timeout and 2 retries, so a half-dead connection that drops packets can take well past a few seconds), and each sentence can wait up to 8 s for Edge before Kokoro speaks. Later turns skip both while the 60 s windows last. #41 (was GitHub #181) measures this; this note doesn't.

### Privacy

Offline is more private: nothing leaves the PC. Recent turns go to the backup only when it is a brain on this PC or a free cloud brain Dilshan allowed (`arvex/brain/backup.py`).

## Asking by voice

All commands are in [VOICE_COMMANDS.md](../VOICE_COMMANDS.md).

- "ARVEX, can you work offline?" / "are you offline ready?" says which of the brain, hearing and voice are on this PC and ready, and what is missing. No Claude call (`arvex/skills/backup_brain.py`).
- "Did the offline check pass?" / "are you tested offline?" reads out the last `python -m arvex.offline_check` result from `data/offline-check.json`: all passed, the failed step and its fix, or that the brain needs a local model. ARVEX never runs the check itself ("run the offline check" says to run it in a Command Prompt). No Claude call (`arvex/skills/offline_check_last.py`, #36).
- "Is the backup brain ready?" / "which backup brain do you have?" asks the backup brain itself.
- Asked for something that needs the internet: weather and mail say they can't reach it; the backup brain says plainly that it can't search the web, read email or act on the PC; with no brain at all ARVEX says its built-in commands still work.
- **Gap:** no command says whether ARVEX is offline *right now*, or which brain answered the last turn (#40 covers only the face badge).
- "Let the free brain use tools" / "keep tools with Claude" switches the backup brain's safe tools (lists among them) on or off.
- **Gap:** no voice command sets an alarm or adds a reminder without Claude (see Gaps).

## Gaps

Listed as offline in [phase-2.md](phase-2.md#phase-3-arvexs-own-model), but not offline today:

- Alarms, and adding, listing or cancelling reminders, need Claude. No ticket yet.
- Lists work offline only with a backup brain and local tools switched on (off by default). By design.
- PC control beyond volume and opening apps, and files, need Claude. The local brain never gets PC or file tools **by design** (safety rule, #32, was GitHub #172), so this is not a bug.
- The backup brain gets no remembered facts or chat notes: `_backup_reply` leaves them out (`arvex/brain/backup.py`). This is not the tool safety rule. No ticket yet.
- Memory search with local embeddings: not built (#34, was GitHub #174).
- Screen and webcam questions with a local vision model: not built (#35, was GitHub #175).

Also not offline, though phase-2.md doesn't claim it:

- The Sinhala voice has no offline voice. No ticket yet.
- The face doesn't show when ARVEX is offline (#40).

When a ticket changes offline behaviour, update the table and this list in the same PR.

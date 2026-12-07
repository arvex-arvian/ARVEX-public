# Privacy and security

## What stays on your PC

- **Raw microphone audio.** It is processed in memory and never saved or uploaded.
- **Wake-word checks.** Short utterances are transcribed locally by Whisper to look for "ARVEX". Speech that isn't addressed to ARVEX goes nowhere.
- **Speech recognition.** All of it runs locally with faster-whisper.
- **The face.** The web server listens on `127.0.0.1`, so other devices on your network can't reach it.

- **The log file.** `logs\arvex.log` in the ARVEX folder keeps ARVEX's normal and error messages so problems can be traced. It is not meant to hold what you said: transcripts are only logged as `--debug` lines, and those stay in the window. An error message from another program can still carry a fragment of text. There is no setting to turn the file off; delete the folder at any time.
- **Phone events.** A paired iPhone sends ARVEX short diagnostic events (a clip started, ended or was cut off, the link dropped, the mic was refused, the app was hidden), which go into the same log file. Each one is an event name, a reason from a fixed list or a few plain words, a close code and the phone's time. Never audio, what you said, ARVEX's reply, the pairing token or the phone's name ([iPhone diagnostics](IPHONE.md#diagnostics)).

## What leaves your PC

| What | Sent to | When |
| --- | --- | --- |
| The text of your question, plus the conversation so far and the local date and time | Anthropic (Claude API) | Each time you ask ARVEX something |
| The text of ARVEX's reply | Microsoft (Edge text-to-speech service) | To turn each sentence into speech |
| Speech model download | Hugging Face | First run only |
| Backup voice download (no personal data) | GitHub (kokoro-onnx releases) | During setup, or when you run `--download-voice` |
| File names, folder names and modified days of up to 5 files found by a voice search (no contents, no full paths) | Anthropic (Claude API) | When you ask ARVEX to find a file; only inside your `ARVEX_FILE_ROOTS` folders |

Anthropic's API terms apply to what you send to Claude. Edge TTS is the same service the Edge browser uses for "Read aloud". The backup voice (Kokoro) runs on your PC, so when it speaks, the reply text doesn't leave the PC for speech. Sentences in Sinhala script go to Edge's Sinhala voice only when `ARVEX_TTS` is `auto` or `edge`; with `ARVEX_TTS=local` or `ARVEX_SINHALA_VOICE=off` they are never sent.

## What is exposed

ARVEX runs up to three small web servers. All of them listen on `127.0.0.1` only, so nothing on your home network can reach them directly.

| Server | Routes | Who can reach it | How it is guarded |
| --- | --- | --- | --- |
| The face (`ARVEX_PORT`, 8765) | The face page and its files, `/ws`, `/health`, `/audio/…`, `/api/memories`, `/usage`, `/api/usage`, `/banners`, `/shop/listing/…`, `/api/voice/enrol`, `/api/claude-code/hook`, `/levels` | This PC only. Tailscale never points at this port. | Every route refuses a `Host` other than `127.0.0.1`, `localhost` or `::1` (this blocks DNS rebinding), and refuses an `Origin` other than the face page itself. The one exception is `/levels` (live mic levels, numbers only, read-only), which HQ's page on this PC (`http://127.0.0.1:8770` or `http://localhost:8770`) may also read. Deleting a memory and uploading a voice recording also need the `X-ARVEX` header. The Claude Code hook refuses any browser and needs its own token. |
| The iPhone app (`ARVEX_PHONE_PORT`, 8766, when `ARVEX_PHONE` is on) | The app page, `/sw.js`, `/static/…`, `/face/…`, `/api/pair` and every other `/api/…` route | Your own devices on your tailnet, through `tailscale serve` | `Host` and `Origin` must be this PC or its Tailscale name. With `ARVEX_PHONE_HOST` set, only that name; blank, any `*.ts.net` name, with a warning at start. Every `/api/…` route except pairing needs a paired phone's token, and the socket asks for it in its first message. Pairing only takes JSON with a one-use code, at most 5 tries. "Forget my phones" revokes every token and closes open connections. |
| The starter (`ARVEX_STARTER_PORT`, 8767, when installed) | `/api/start` | Your tailnet, through `tailscale serve` | The same `Host` and `Origin` rules as the iPhone app, plus a paired phone's token and a rate limit. |

`tests/test_route_guard.py` walks every route these servers register, so a new route that skips a check fails the tests.

## Your API key

- It lives only in `.env`, which git ignores, so it is never committed.
- Anyone with the key can spend your Anthropic credit. Don't share `.env` or paste the key in chats or screenshots.
- If it leaks, delete it in the Anthropic console and create a new one.
- You can set a monthly spend limit in the console.

## Conversation memory

ARVEX keeps the conversation in memory only while it runs (the last 40 exchanges). Closing ARVEX forgets it. To clear it without restarting, press **C** on the face.

## Things you ask ARVEX to remember

Say "remember that my son is called Arvian" and ARVEX keeps that fact in `data/arvex.db` on this PC (a SQLite file; set `ARVEX_DB_PATH` to move it). ARVEX never saves anything without you asking, or answering yes when it asks "Shall I remember that?". Say "forget that" to delete one. Say "what do you remember about me?" to hear what is stored, "forget everything" to wipe it (ARVEX asks first; only "yes, do it" on your very next sentence confirms), and "show my memories" (or press **M** on the face) to see the list with a delete button on each fact. "Close that" or **Esc** closes it, and it closes itself after a minute. The list is served only on `127.0.0.1`; there is no wipe button, so wiping stays voice-only. What ARVEX says aloud goes through the online voice like any reply. Facts that look like passwords, keys or card numbers are refused.

Relevant facts (at most `ARVEX_MEMORY_BUDGET_CHARS`, 600 by default) are sent to Claude with your message, so they do leave the PC at that point. Set `ARVEX_MEMORY_ENABLED=false` to turn memory off.

## Action log

Every tool call (allowed, confirmed, declined or blocked) adds one line to `data/actions.jsonl` next to the database: time, tool, tier, whether it was confirmed, whether it worked and a result of at most 200 characters. API keys, tokens, passwords, message, email and note text, subjects and addresses are replaced with `[masked]` before writing, and text read from outside (mail, web) is never stored. The file stays on your PC, is git-ignored and is never sent anywhere. There is no rotation yet: delete the file to clear it.

Every live chat reply from Claude also adds one line to `data/usage.jsonl` (#962): time, which brain source answered (API, Max plan or free model), the model, token counts and the cost in US dollars. Only numbers, never what was said. It is git-ignored, never sent anywhere, and moves to `usage.1.jsonl` at about 2 MB (the older copy is dropped). The times show when you talked to ARVEX; delete the file to clear it.

## Notes of past chats

When a conversation ends (you clear it, ARVEX is closed, or nothing is said for `ARVEX_SUMMARY_IDLE_MINUTES`, 30 by default), ARVEX asks Claude (`ARVEX_SUMMARY_MODEL`, a small model) for a note of at most 300 characters, so it can pick up where you left off. Chats with fewer than two exchanges are skipped. Only the note is kept, never the conversation, in the same `data/arvex.db` file. The first time it would save one, ARVEX says out loud that it keeps notes and how to stop; nothing is written before that, and a first note still waiting when ARVEX closes is lost.

- "Stop keeping notes" turns it off and "start keeping notes" turns it on again; the choice survives a restart. Notes already saved are still used until you say "forget our past conversations", which deletes them all.
- The newest notes (at most `ARVEX_SUMMARY_BUDGET_CHARS`, 500 by default) are sent to Claude with each message. Notes that look like they hold a password, key or card number are dropped.
- Set `ARVEX_SUMMARIES_ENABLED=false` to turn the feature off: no note is written or read.

## Daily log

The daily log is **off** until you say "start keeping a daily log". ARVEX then says once what it keeps and asks; only a clear "yes" on your very next sentence turns it on (the choice is kept in `data/arvex.db` and survives a restart). Until then no chat is written anywhere.

- **What is kept:** for each of your finished turns, the date and time, your words, ARVEX's reply (only the part you heard if you cut in), and the names of the tools or skills it used (never what they were given). Nothing else: no audio, no guest's words, no turns of the log's own commands.
- **Secrets:** saved passwords, tokens and email addresses are masked first. A turn that still looks like it holds a password, key or card number is **not kept at all**, so a chat about "my wifi password" leaves no trace in the log. ARVEX doesn't say when it skips one.
- **Where:** the `daylog` table of `data/arvex.db` on this PC. It never goes to Claude, the phone, the cloud or the repo (`data/` is git-ignored). Searching it ("what did we talk about yesterday?") is a local keyword search with no network and no model call; the results are read aloud and shown on the memory page, served only on `127.0.0.1`.
- **Not encrypted:** like the rest of `data/arvex.db`, anyone who can sign in to your Windows account can read the file.
- **How long:** entries older than `ARVEX_DAILY_LOG_DAYS` (90 by default) are deleted when ARVEX starts and once a day.
- **Deleting:** "forget today's log", "delete the log for Monday", or "delete the whole log" (ARVEX asks; only "yes, do it" confirms). Deleted text is also cleared from the search index, and a full wipe compacts the file, so it is really gone. "Stop keeping a daily log" stops new entries at once; what is already there stays until you delete it. "Forget everything" wipes the memory facts only, not the log, and the log wipe doesn't touch the memory.

## Reporting a problem

Open a GitHub issue with the `bug` label. Never include your API key or `.env` in an issue.

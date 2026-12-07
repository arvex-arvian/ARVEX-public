# arvex/ top-level modules (part 3 of 3: reply_length to workbrain)

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

Part 3 covers 67 modules, 8,028 lines. Parts: [1](arvex-top-1.md), [2](arvex-top-2.md), [3](arvex-top-3.md).

## Replies and routing
- `reply_length.py` (75): how long spoken answers are, set by voice and kept across restarts.
- `router.py` (140): sends easy questions to the local brain and hard ones, or ones needing tools, to Claude.

## Calendar answers
- `schedule.py` (162): free time in working hours and the 10-minute meeting warning, without a Claude call.
- `schedule_sources.py` (57): where calendar events come from.

## Multi-screen face
ARVEX across all the screens: sand sweeps through them, then the face appears.
- `screens.py` (169): opens the face and side screens and runs the sweep.
- `screens_choices.py` (134): closing side screens and the spoken screen choices.
- `screens_command.py` (50): reads the spoken "all", "single" or "off" screens command.
- `screens_plan.py` (92): which screen gets the face, the order of the rest, and the sweep route.
- `screens_saved.py` (73): the saved screen choices.

## Self-description
- `selfstate.py` (78): what ARVEX knows about itself (face, voice, version, settings) for Claude to describe.

## Face server
The local web server on 127.0.0.1 that hosts the face and talks to it over a WebSocket.
- `server.py` (185): starts the server and serves the face and its live connection.
- `server_guard.py` (89): only accepts local addresses and the face's own origin.
- `server_hook.py` (70): the Claude Code hook route, which takes only an event and folder name.
- `server_pages.py` (161): the private local pages and feeds (usage, glitches, memories, daily log).

## Slowness, sources and spend
- `slowness.py` (121): what made a reply slow, for the "Why slow?" card.
- `sources.py` (110): which brain sources ARVEX may use, switched in settings or by voice.
- `spendcap.py` (138): a monthly cap on Claude API spending.

## Voice lock
Only listens to enrolled voices.
- `speakergate.py` (194): drops speech from voices ARVEX does not know.
- `speakergate_types.py` (42): the voice lock's modes and small records.

## Phone starter
Starts ARVEX from the iPhone app when it is not running.
- `starter.py` (199): the small always-on starter service.
- `starter_app.py` (162): the starter's web routes (start, status and the phone page).
- `starter_procs.py` (66): checks ARVEX's process and ports and runs the start commands.

## Local database
- `store.py` (121): the one local SQLite database ARVEX keeps on this PC.
- `store_migrations.py` (110): the database's schema steps, in order.

## Speech to text
Local Whisper speech recognition (free, no key needed).
- `stt.py` (189): loads the Whisper model and transcribes speech.
- `stt_decode.py` (132): runs audio through the model for the transcript, confidence and word times.
- `stt_words.py` (152): the vocabulary, mishear fix-ups and the files they live in.

## Chat notes
Short notes of past chats so ARVEX can pick up where it left off.
- `summaries.py` (170): writes and reads the notes.
- `summaries_store.py` (110): the notes table and its two switches.
- `summaries_text.py` (59): the transcript sent for a note and cleaning the note.

## Text helpers
- `text.py` (184): cleans model output for speech and splits a stream into sentences.

## Text to speech
Microsoft Edge neural voices (British male by default) with a local backup voice.
- `tts.py` (160): the front door and the local backup voice.
- `tts_audio.py` (51): what every voice shares: the voice shape and WAV helpers.
- `tts_edge.py` (44): the Edge neural voices.
- `tts_fallback.py` (88): Edge first, the local voice when Edge fails, and retries.
- `tts_sinhala.py` (84): the Sinhala voice, with a short English line when it cannot speak.

## TV board
Alerts and job status shown on the TV.
- `tvboard.py` (199): builds what the TV board shows.
- `tvboard_jobs.py` (78): the board's job rows and the side screen's copy.
- `tvboard_text.py` (86): limits, text safety and card shapes.
- `tvboard_where.py` (85): which screen shows the board (TV, face or a side screen).

## TV duck
Turns the show down while Dilshan talks to ARVEX, then puts it back.
- `tvduck.py` (177): lowers and restores the volume around a conversation.
- `tvduck_saved.py` (82): what is saved so the volume can be restored after a crash.
- `tvduck_volumes.py` (92): the PC's per-app volumes.

## Self-update
Keeps the copy of ARVEX on Dilshan's PC up to date, safely.
- `update.py` (199): checks for and applies updates.
- `update_record.py` (109): the shared update record and the "only when idle" gate.
- `update_types.py` (68): what an update check or attempt returns.
- `updater.py` (121): the separate process that swaps in the update and restarts ARVEX.

## Usage ledger
A private record of what each brain call cost.
- `usage.py` (170): records each call's cost per source.
- `usage_prices.py` (55): works out a Claude call's price from its token counts.
- `usage_totals.py` (143): totals per period and per source.

## Dilshan's own voice
- `voiceclone.py` (188): speaks in Dilshan's cloned voice in front of the stock voices.
- `voiceclone_choice.py` (156): the saved voice choice and the voice selector.
- `voiceclone_openvoice.py` (120): the local voice clone engine (off by default, never loaded in CI).

## Voice ID
Voiceprints, all scored on this PC.
- `voiceid.py` (198): builds, replaces and deletes Dilshan's voiceprint from a recording.
- `voiceid_audio.py` (150): constants, errors and audio quality checks.
- `voiceid_lock.py` (195): who is speaking on each turn.
- `voiceroles.py` (76): who may do what by voice: the owner, family and guests.

## Voices and wake word
- `voices.py` (120): ARVEX's own deep local voice presets, picked from samples.
- `wake.py` (87): spots the wake word in transcribed speech.

## Desktop windows
- `winman.py` (119): lists, focuses, minimises, maximises and snaps windows.
- `winman_shapes.py` (46): the rectangle and window shapes it works with.
- `winman_win32.py` (131): the Windows calls behind the window manager.
- `winput.py` (43): the Windows input structures for media keys and typing.

## Work brain
Big drafting jobs through Claude Code on the Max plan, with a daily cap, else the API.
- `workbrain.py` (171): picks the route and runs a work draft.
- `workbrain_api.py` (68): the API fallback for drafts and web runs.
- `workbrain_base.py` (105): constants, limits, errors and command lines.
- `workbrain_max.py` (170): the Max-plan side: daily caps, the lock and one run.

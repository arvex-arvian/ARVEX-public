# arvex/ top-level modules (part 1 of 3: __init__ to glitches)

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

Part 1 covers 56 modules, 6,509 lines. Parts: [1](arvex-top-1.md), [2](arvex-top-2.md), [3](arvex-top-3.md).

## Package entry
How Python finds and starts ARVEX.
- `__init__.py` (3): marks `arvex` as a package and names it.
- `__main__.py` (11): `python -m arvex` starts here and hands over to `main.py`, guarded so helper processes don't load everything.

## Accent check
Measures how many words ARVEX mishears when Dilshan reads real commands, and suggests fixes.
- `accent.py` (103): the front door; re-exports the accent parts so old imports keep working.
- `accent_models.py` (115): decodes the recordings with each Whisper model, scores them and picks the best.
- `accent_record.py` (140): reads the practice lines aloud and saves each recording.
- `accent_report.py` (118): writes the report files and the spoken summary of the result.
- `accent_score.py` (149): normalises words and works out the word error rate.
- `accent_suggest.py` (122): suggests vocabulary words and mishear fix-ups, and adds them after a yes.

## Action log
A private, masked record of every tool ARVEX used.
- `actionlog.py` (149): writes each tool call to the log with secrets masked.
- `actionlog_summary.py` (81): the spoken "what did you do today?" summary.

## Air Control cursor
The glowing dot that follows Dilshan's hand-gesture pointer on screen.
- `aircursor.py` (140): the front door for the cursor; starts and stops it.
- `aircursor_look.py` (118): the design values and the pure logic that turns a state into a frame.
- `aircursor_sprite.py` (114): draws each frame of the dot and ring with numpy.
- `aircursor_win32.py` (181): the click-through window that sits on the real cursor.
- `aircursor_winapi.py` (84): loads the Windows libraries and declares the structures the window needs.

## Apps and app windows
Finding, opening and closing installed apps, and ARVEX's own windows.
- `apps.py` (51): the front door for the app list; re-exports the parts.
- `apps_catalog.py` (186): the list of installed apps and forgiving name matching.
- `apps_launch.py` (102): builds the command lines that start apps and Chrome, and which processes belong to an app.
- `apps_win.py` (196): the Windows calls that list, start and close apps.
- `appwindow.py` (129): one ARVEX app window (the face or a side screen) in its own process.

## Conversation loop
- `assistant.py` (118): the main loop shell (wake, listen, think, speak, idle); the work lives in `assistant_parts/`.

## Microphone audio
Capturing the mic and cutting it into whole spoken sentences.
- `audio.py` (188): the front door for audio; re-exports the parts.
- `audio_devices.py` (115): lists mics, measures their level, and gives advice for a silent mic.
- `audio_frames.py` (9): the sample rate and 30 ms frame size every audio module uses.
- `audio_mic.py` (111): streams mic frames into the async loop and decodes recordings.
- `audio_noise.py` (119): voice detection settings and the room's background noise level.
- `audio_segment.py` (124): turns a stream of frames into complete utterances.

## Built-in spoken commands
Commands ARVEX handles itself without asking Claude.
- `commands.py` (52): the front door; re-exports the command parts.
- `commands_control.py` (132): background jobs, the stop switch, sleep and wake up.
- `commands_face.py` (93): changing the face design and taking screenshots.
- `commands_memory.py` (106): chat notes, the action log and what ARVEX remembers.
- `commands_notes.py` (128): starting, pausing and stopping meeting notes.
- `commands_text.py` (22): small text cleaners the commands share.
- `commands_toggles.py` (154): on/off switches such as web search, wake word and notifications.
- `commands_voice.py` (83): switching between Dilshan's cloned voice and the normal voices.

## Spoken confirmation
Asks "are you sure?" out loud before a risky tool runs.
- `confirm.py` (180): runs the confirmation question and waits for the answer.
- `confirm_base.py` (78): the confirmer's state and small helpers, including the voice lock check.
- `confirm_lines.py` (99): the spoken questions, the answer types and the action sentence.

## Console
- `console.py` (193): the coloured console look, start-up banner, short errors and the full log file.
- `console_window.py` (73): maximises or minimises the console window on Windows.

## Contacts
- `contacts.py` (188): one local address book so a name like "Mum" always means the same person.

## Daily log
Whole chat turns kept on this PC only, and searched locally.
- `daylog.py` (173): the front door; keeps each turn and re-exports the parts.
- `daylog_base.py` (67): limits, spoken lines and the entry and search shapes.
- `daylog_parse.py` (151): cleans a turn before keeping it and reads spoken log commands.
- `daylog_search.py` (88): searching, deleting a day or everything, and expiry.
- `daylog_speak.py` (109): says days, times and search results the way a person would.

## Developer mode
- `devmode.py` (108): works out which developer command Dilshan meant from casual wording.

## Echo cancelling
Removes what the PC is playing from the mic so ARVEX can be interrupted.
- `echo.py` (131): the front door; wires the canceller into the mic stream.
- `echo_buffer.py` (89): tuning values and a timed buffer of what the PC played.
- `echo_canceller.py` (186): the adaptive filter and delay search that cancel the echo.
- `echo_capture.py` (83): records the PC's sound output in a separate process.

## Setup helper
- `envfile.py` (63): sets one value in ARVEX's `.env` file for the setup scripts.

## Window focus
- `focus.py` (120): which window is in front and whether ARVEX may type into it.

## Glitch watcher
ARVEX watches its own events and lists its glitches in a local file.
- `glitches.py` (182): the front door; records glitches and reads the list back.
- `glitches_rules.py` (195): the pure rules that spot a glitch in the log lines.
- `glitches_watcher.py` (107): the background thread that feeds events through the rules.

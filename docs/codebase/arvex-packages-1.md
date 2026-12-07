# arvex/ packages (part 1 of 3: assistant_parts to config)

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

Parts: **1** (assistant_parts, autopilot, brain, browser, calls, config) ·
[2](arvex-packages-2.md) (freelance, meetingport, notes, notify, providers, publish, shop) ·
[3](arvex-packages-3.md) (startup, tools, vault, watch).

## arvex/assistant_parts/ (29 files, 3,216 lines)
The conversation loop of `arvex/assistant.py`, split into mixins by split ticket #1630 (stages 1 to 7).
- `__init__.py` (4): marks the package; says these are pieces of `assistant.py`.
- `approvals.py` (60): spoken confirmations and Face ID approvals from the phone.
- `capture.py` (123): one listening capture, speech to text and waiting for speech.
- `confirm_io.py` (112): the assistant's voice and ears for a spoken confirmation.
- `constants.py` (17): constants the assistant and its parts share.
- `construct.py` (151): `Assistant.__init__` and the notes runner factory type.
- `controls.py` (164): ARVEX's own controls: face, voice, screens, console, sleep, memory page, phone.
- `events.py` (144): one exchange from the event that started it, with follow-ups and cut-ins.
- `heard_check.py` (113): acts on what was heard, or first checks it with Dilshan.
- `helpers.py` (93): task cancelling and logging, error lines, face speed.
- `listen.py` (150): one listen turn: the words, their voice check and unknown voices.
- `main_loop.py` (94): the main loop: opening music at launch, then one turn after another.
- `mic.py` (135): mic modes, mute, the mic router, the listen and barge-in feeds.
- `notes_end.py` (91): ends a meeting-notes session, speaks and saves the summary.
- `notes_session.py` (162): starts a meeting-notes session, what is heard during it, local-only mode.
- `own_commands.py` (145): ARVEX's own answer to a command it handles itself.
- `playback.py` (83): clips, opening music, the side screens' sand on waking, waiting for the next turn.
- `reply.py` (119): `_reply`: Claude's reply, or ARVEX's own answer.
- `respond.py` (109): a reply a new trigger may cut into, the turn hooks and the event queue.
- `routing.py` (181): routed commands, the kill switch, wake and toast switches, memory answers.
- `session_io.py` (43): what a guided session sees of the assistant.
- `setup.py` (108): start-up helpers: audio set-up, turn and confirmation state.
- `sleep_say.py` (137): going to sleep, ARVEX's own lines, dropping a turn, guided sessions.
- `speaker_lock.py` (114): voice lock and guest turns: whose voice it is and what it may do.
- `speech_out.py` (86): the face's subtitle, synthesising a sentence and the speaker that plays it.
- `think.py` (155): thinking and speaking one reply, web search switch, sources, guest replies.
- `triggers.py` (144): public triggers (hotkey, typed and phone asks, Stop, alerts) and face messages.
- `types.py` (86): small types: turn timing, events and captured audio.
- `wake.py` (93): the wake word: hearing a segment while waiting and checking it.

## arvex/autopilot/ (25 files, 2,847 lines)
Keeps scheduled work going on its own; anything it would send or publish waits for Dilshan's OK.
- `__init__.py` (7): marks the package and points to the design note.
- `awake.py` (58): keeps the PC awake while the autopilot is on.
- `job_base.py` (76): what every job shares: failure guard, skill lookup, data paths.
- `job_checks.py` (104): read-only jobs: post check, publish check, niche scan, Apify check.
- `job_mail.py` (151): mail jobs: gig, email, shop, platform and sales checks (drafts only).
- `job_settings.py` (51): job schedules and how many videos to make a week.
- `job_videos.py` (109): video jobs: Shorts, character videos, weekly and Sunday Shorts.
- `jobs.py` (144): one thin adapter per routine slot, calling code that already exists.
- `niche.py` (129): the daily scan of what is in demand on freelance and shop sites.
- `niche_check.py` (162): cleans and checks the niche scan's answer against the limits.
- `niche_file.py` (118): finds, writes and reads out the saved niche scans.
- `niche_types.py` (103): the niche scan's settings, patterns, prompt and data shapes.
- `ok_items.py` (74): the final-OK queue's items and how they are read out.
- `oks.py` (182): the final-OK queue: anything to send, publish or upload waits here.
- `planner.py` (181): the daily planner: which jobs run today and why.
- `platform_rules.py` (97): which mail belongs to which round-3 platform and how it is sorted.
- `platform_spoken.py` (63): what ARVEX says about those platforms (counts only).
- `platform_store.py` (129): the saved file for the round-3 platforms' check.
- `platforms.py` (147): the round-3 platforms' daily check.
- `routine.py` (161): named jobs on a schedule, run one at a time in the background.
- `routine_job.py` (116): the routine's jobs, their saved state and result lines.
- `routine_start.py` (101): starts runs: the scheduled pass and a run by hand.
- `routine_state.py` (174): the routine's saved state and what it can tell about its jobs.
- `schedule.py` (104): schedules: hourly, daily, set weekdays or monthly at a time.
- `summary.py` (106): the day summary, as one spoken line or a few report lines.

## arvex/brain/ (18 files, 1,911 lines)
Claude with a running conversation, streamed for speed, plus the local backup brain and tool calls.
- `__init__.py` (124): the brain's public names, re-exported from the modules below.
- `argcheck.py` (48): light check of a tool call's arguments against its schema.
- `backup.py` (83): one turn from the backup brain when Claude can't be used.
- `claude.py` (198): the Claude provider: the request, the streamed reply and the client.
- `claude_finish.py` (61): the end of a Claude turn: storing the reply and the history.
- `claude_request.py` (95): the request body, server tools, a turn's notes and reported usage.
- `context.py` (117): builds the system prompt and the notes that go with a turn.
- `core.py` (180): the `Brain`: its state and history; the rest of its methods are mixins.
- `fallbacks.py` (35): lines said when Claude can't answer and how long the backup stands in.
- `helpers.py` (67): small text, cost and cache-breakpoint helpers.
- `local.py` (188): the local brain: local-first answers, its tool calls and what it reads.
- `local_toolturn.py` (100): the local brain's tool turn: running checked calls and refusals.
- `phrases.py` (64): canned lines: refusals, tool phrases and voice lock lines.
- `prompts.py` (185): the system prompt and the lines added to it.
- `prompts_lines.py` (81): prompt add-ons: web search, reply length, language, mail, web fetch.
- `sources.py` (50): the web pages a reply used, for the face.
- `toolcall_types.py` (50): types for a tool call: raised tier and the call's outcome.
- `toolcalls.py` (185): runs a tool through the one gate and hands the result back to Claude.

## arvex/browser/ (15 files, 1,414 lines)
ARVEX's own Chrome window (up to three), driven over the DevTools protocol, with a site list and read-backs.
- `__init__.py` (24): the package's public names.
- `browser_pool.py` (184): `BrowserPool`: looking at and opening up to three windows.
- `browser_session.py` (131): `BrowserSession`: one page and its actions (open, read, fill, click).
- `chrome.py` (125): finds and starts Chrome and finds its debugging port.
- `connector.py` (93): attaches to Chrome and opens background windows.
- `fields.py` (190): rules: fields it never types into and buttons that need a yes.
- `label.py` (55): the "ARVEX: task" label at the front of each window's title.
- `page.py` (75): small types: the browser error, page protocol, a site, a page read.
- `pool.py` (65): re-exports only, so old imports of the pool keep working.
- `pool_jobs.py` (152): background fills, stopping and one-at-a-time click questions.
- `pool_lines.py` (44): the pool's limits, window states and spoken lines.
- `session.py` (42): re-exports only, so old imports of the session keep working.
- `session_base.py` (93): attaching to a page, the site guard, abort and close.
- `session_lines.py` (52): the session's time limits, spoken lines and page-read script.
- `window.py` (89): `BrowserWindow`, one window of the pool, and `PoolFull`.

## arvex/calls/ (6 files, 611 lines)
Phone calls, early stage: the safety rules and the call script writer.
- `__init__.py` (1): marks the package.
- `safety.py` (97): call safety rules: say it's an AI, hang up by voice, never record.
- `script.py` (180): the call script writer and its confirm loop.
- `script_parts.py` (171): a script's parts: request, number checks, read-back, Claude's reply.
- `script_text.py` (59): what the script writer says, its prompt and its limits.
- `script_writer.py` (103): writes one version of a call script with Claude.

## arvex/config/ (6 files, 506 lines)
Settings, read from environment variables and an optional `.env` file.
- `__init__.py` (69): the config's public names and `Settings` loading.
- `choices.py` (80): allowed values of settings, and settings that need more than a type.
- `env.py` (48): reads one environment variable as a bool, number or string.
- `from_env.py` (125): builds `Settings` from each variable, with defaults and bounds.
- `paths.py` (11): where ARVEX keeps its files.
- `settings.py` (173): the `Settings` dataclass: every setting, its default and its checks.

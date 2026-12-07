# arvex/skills/ (part 1 of 4: loader to daily log)

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

Each skill is one public file; files starting with `_` (or named `<skill>_*.py`) are its split-out parts.

## Skill loader
- `__init__.py` (160): finds every skill file automatically and loads it.
- `_skill_types.py` (144): the building blocks of a skill: `Skill`, `SkillContext` and guided sessions.

## Accent
- `accent.py` (181): accent calibration by voice: read real commands, see how many words ARVEX gets wrong.
- `accent_delete.py` (44): "delete my accent recordings", after one spoken yes.
- `accent_words.py` (61): what accent calibration hears and says, and helpers its sessions share.

## Alerts
- `alerts.py` (55): stop repeating urgent alerts ("I've seen it") and send a test alert.

## Apify
- `apify.py` (132): "how much did Apify make this month?" and last month.

## Apps
- `apps.py` (171): open and close apps by voice ("open Chrome").
- `apps_tools.py` (66): the `open_app` and `close_app` tools Claude may call.
- `apps_voice.py` (102): the fast voice path: what it listens for, the pick and the safety gate.

## Autopilot
- `autopilot.py` (172): start, stop and ask about the autopilot that runs the channel jobs.
- `autopilot_checker.py` (46): the autopilot's background checker loop.
- `autopilot_match.py` (117): what the autopilot skill hears and which answer it runs.
- `autopilot_oks.py` (112): the final OKs waiting on Dilshan, the answers and reminders.
- `autopilot_phrases.py` (71): files, timings, spoken lines and phrases.
- `autopilot_plan.py` (89): read out the daily plan, skip a job, add extra Shorts.
- `autopilot_reports.py` (67): per-platform counts and today's runs.
- `autopilot_setup.py` (89): start-up and shut-down: settings, routine, OK queue.
- `autopilot_spoken.py` (82): how times, paused jobs and last results are said aloud.
- `autopilot_status.py` (105): on/off and status answers, and running a job by hand.

## Away mode
- `away_mode.py` (195): keeps the PC awake while Dilshan travels so the phone can start ARVEX.
- `_away_power.py` (89): reads and sets the Windows power plan.
- `_away_words.py` (40): what away mode says and the commands it reads.

## Backup brain
- `backup_brain.py` (123): "is the backup brain ready?" and which local brain is installed.

## Brain sources
- `brain_sources.py` (166): turn each brain source (API, Max plan, local) on or off by voice.
- `brain_sources_status.py` (60): "which brains are on?" and how much Max plan is left today.
- `brain_sources_words.py` (102): the commands and spoken lines.

## Briefing
- `briefing.py` (144): the morning briefing ("good morning", "brief me").

## Browser
- `browser.py` (181): ARVEX's own browser window: open a site, stop, and the `browser_` tools.
- `browser_base.py` (63): the base browser tool; picks which window a call is for.
- `browser_click.py` (87): the tool that presses a button, only after a yes.
- `browser_commands.py` (108): the spoken commands at work: open, stop, status, screens, gate.
- `browser_links.py` (84): links to the window pool, screens, face, voice and jobs.
- `browser_pages.py` (165): tools that open, read, fill, pick in and screenshot a page.
- `browser_sitelist.py` (94): the known site list, spoken lines and helpers.
- `browser_words.py` (67): the command patterns and `match()`.

## Calls
- `call_safety.py` (23): answers "are calls recorded?" with a fixed line, no Claude.
- `call_script.py` (44): "read me the call script again", and the entry the call skill uses.

## Camera
- `camera.py` (62): webcam vision tool and "turn the camera on/off".

## Captions
- `captions.py` (161): hide and show the captions under the face, remembered across restarts.

## Cards
- `cards.py` (54): hide the list card on the face ("clear the screen").

## Channels roundup
- `channels_roundup.py` (146): "how are my channels doing?": a short round-up of the three channels.

## Character channel
- `character_channel.py` (173): the AI character channel: make this week's character videos.
- `_character_channel_commands.py` (179): setup and spoken commands.
- `_character_channel_make.py` (130): video steps: the Claude script, one video and its cards.
- `_character_channel_state.py` (101): saved state, batch result and text helpers.
- `_character_channel_text.py` (72): paths, spoken lines, command patterns and outcomes.
- `_character_channel_voice.py` (123): voice commands, its files and the final OK.

## Claude Code
- `claude_code.py` (180): says when a Claude Code session finishes or needs an answer.

## Claude Code jobs
- `claude_code_jobs.py` (196): start a Claude Code job by voice ("ask Claude Code to fix ...").
- `_claude_code_jobs_argv.py` (175): the command line, the checks before it and the spoken summary.
- `_claude_code_jobs_tools.py` (106): the two tools: start a job, start fresh next time.

## Claude spend
- `claude_spend.py` (41): "how much have I spent on Claude?" and the budget.

## Clipboard
- `clipboard.py` (87): read and write the clipboard, only when Dilshan asks.
- `_clipboard_adapter.py` (41): the adapter interface, its errors and the off-Windows adapter.
- `_clipboard_skill.py` (77): setup, tools and spoken commands.
- `_clipboard_text.py` (50): fixed lines, limits and phrases.
- `_clipboard_tools.py` (72): shared tool base, last reply and `clipboard_read`.
- `_clipboard_windows.py` (146): the real Windows clipboard adapter.
- `_clipboard_write.py` (103): the write tools (safe, and outside ARVEX after a yes).

## Clock
- `clock.py` (165): pin the clock on the face, remembered across restarts.

## Coin
- `coin.py` (40): flip a coin or roll a die, no Claude.

## Command router
- `command_router.py` (83): turn the router's Claude guessing pass on or off.

## Contacts
- `contacts.py` (58): "who's in my contacts?" and "reload my contacts".

## Daily log
- `daily_log.py` (195): the daily log: switch on after a yes, search it, delete a day or all.
- `_daily_log_work.py` (88): background housekeeping and search.

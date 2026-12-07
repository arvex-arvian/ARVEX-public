# arvex/ top-level modules (part 2 of 3: google_oauth to phonecontext)

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

Part 2 covers 73 modules, 8,660 lines. Parts: [1](arvex-top-1.md), [2](arvex-top-2.md), [3](arvex-top-3.md).

## Google sign-in
Signs in to Google from the PC and keeps the grant in Windows Credential Manager.
- `google_oauth.py` (191): the sign-in flow and swapping the grant for short-lived access.
- `google_oauth_base.py` (111): addresses, time limits, errors and the plain web calls.
- `google_oauth_page.py` (43): the local redirect page and its checks.
- `google_oauth_store.py` (89): where the grant is kept (Credential Manager, or memory in tests).

## Guest mode and hardware
- `guest.py` (112): a simple, child-safe helper with few tools when the voice is not a known one.
- `hardware.py` (171): what this PC can run (cores, memory, graphics, disk) and which local brain fits.

## "Did you mean ...?"
What to do when speech to text is not sure what it heard.
- `heard.py` (174): decides when to ask "did you mean ...?" and handles the answer.
- `heard_setting.py` (80): the saved confidence threshold for asking.

## Hotkey
- `hotkey.py` (29): the global push-to-talk hotkey that works even when ARVEX is not focused.

## Face hub
The bridge between the assistant and the browser face.
- `hub.py` (140): sends state, transcripts, mic level and audio to the face.
- `hub_clients.py` (118): the face connections, playing clips and incoming messages.
- `hub_sends.py` (55): the plain messages the backend sends to the face.
- `hub_turns.py` (60): waits for one whole turn, for questions asked from the phone.

## Command router
Understands any wording of a command: a quick local fuzzy pass, then a quick Claude Haiku pass.
- `intent.py` (111): the front door; re-exports the router parts.
- `intent_base.py` (147): settings, the command shapes and the built-in commands.
- `intent_haiku.py` (131): the Haiku pass that picks a command and checks its arguments.
- `intent_local.py` (91): fuzzy scoring of the words against each command's examples.
- `intent_setting.py` (85): the on/off switch, the saved Haiku choice and asking about a guess.
- `intent_slots.py` (65): reads spoken numbers, lengths of time and percentages.
- `intent_words.py` (92): normalises words and the command-word vocabulary.

## Background jobs
Long tasks that run while ARVEX keeps talking.
- `jobs.py` (188): starts, lists and cancels background jobs.
- `jobs_model.py` (40): a job and its limits.
- `jobs_process.py` (49): stops a job's process and everything it started.
- `jobs_running.py` (103): runs a job to the end and keeps its output.

## Language, launcher and levels
- `language.py` (104): which language ARVEX works in, set by voice and kept across restarts.
- `launcher.py` (152): opens the face and side screens in ARVEX's own app windows.
- `levels.py` (168): the live levels feed for the dashboard chart, about 20 times a second.

## Crash recovery
Restarts ARVEX after a crash and records how each run ended.
- `lifeguard.py` (172): opens ARVEX again after a crash while the autopilot is on.
- `lifeline.py` (176): leaves a trace in the log of how ARVEX stopped.
- `lifeline_base.py` (109): the ways a run can end, crash evidence and process checks.
- `lifeline_read.py` (77): reads how the last run ended and whether Dilshan stopped it himself.

## Lists
- `lists.py` (132): named lists (shopping, to-do) kept in the local database.

## Local brain
The model that runs on this PC for easy questions.
- `local_persona.py` (29): one short ARVEX persona for the local and backup brains.
- `local_tools.py` (172): the few safe tools the local brain may call, and a strict check.
- `local_tools_parse.py` (89): reads the local brain's reply as tool calls.

## Mail
- `mail.py` (101): the mail half of the mail and calendar adapter.

## Entry point
- `main.py` (124): the command-line entry point for `python -m arvex`.
- `main_reexports.py` (154): the old public names `arvex.main` still re-exports for older imports.

## Media playing
- `media.py` (117): tells whether the PC is playing sound, to be stricter about unknown voices.

## Long-term memory
Short facts the owner asked ARVEX to keep, stored in the local database.
- `memory.py` (140): the front door; remember, recall and forget.
- `memory_facts.py` (78): a remembered fact, its limits and what ARVEX says about memory.
- `memory_storage.py` (158): saving, finding and deleting facts in the database.
- `memory_words.py` (92): reads the owner's words for remember, forget, yes and no.

## Monitors
The PC's screens, numbered the way Windows Settings numbers them.
- `monitors.py` (170): lists the screens and their numbers.
- `monitors_names.py` (99): screen nicknames and finding a screen by a spoken word.
- `monitors_places.py` (101): where screens are, by number, direction and plain words.

## Opening music and owner rules
- `opening.py` (130): the sound ARVEX plays when it starts, and the command that changes it.
- `owner_rules.py` (71): loads Dilshan's standing rules (repo file plus an optional private one) for the system prompt.

## Ignoring its own voice
- `ownvoice.py` (198): ignores what the mic hears while ARVEX itself is talking.
- `ownvoice_print.py` (123): ARVEX's own voiceprint: loading, saving and comparing it.

## Passkey and pause
- `passkey.py` (182): passkeys so the phone can approve a risky action with Face ID.
- `pause.py` (35): the "tools paused" switch behind the stop-everything command.

## Phone server
The iPhone web app's own local server, usable only by paired phones.
- `phone.py` (162): the front door; starts the phone server.
- `phone_actions.py` (192): what ARVEX may ask the iPhone to do through the Siri Shortcut, cleaned in one place.
- `phone_app.py` (107): builds the phone app, its shared state and the route table.
- `phone_dashboard.py` (82): what the phone's Dashboard shows (PC health, jobs, recent actions).
- `phone_devices.py` (121): the paired phones (only hashes of their keys) and the pairing code.
- `phone_events.py` (170): phone-side problems written into ARVEX's log.
- `phone_guard.py` (82): who may reach the phone server: host and origin checks, security headers, sign-in check.
- `phone_keys.py` (128): key hashes, held actions, pairing codes and per-phone push and Face ID keys.
- `phone_limits.py` (98): the phone server's limits, paths and the lines it shows.
- `phone_quick.py` (167): quick actions from the phone: open an app, run an allowed command.
- `phone_routes_ask.py` (173): asking ARVEX from the phone by voice recording or the Siri Shortcut.
- `phone_routes_face_id.py` (164): registers one Face ID passkey per phone.
- `phone_routes_pair.py` (120): the phone app's page and files, pairing and push sign-up.
- `phone_routes_quick.py` (127): the quick-action routes and today's calendar from the phone.
- `phone_routes_shorts.py` (189): previews and option picks for YouTube Shorts and long videos.
- `phone_routes_status.py` (99): read-only routes (state, dashboard, audio clips) and the laptop heartbeat.
- `phone_shots.py` (54): screenshots for the phone, kept in memory only.
- `phone_socket.py` (159): the phone's live connection: face messages out, phone messages in.
- `phone_spoken.py` (37): how a phone action's day, time and timer length are said back.
- `phone_state.py` (128): what the phone routes share and the hooks that clear it.

## Phone context
- `phonecontext.py` (173): today's calendar and city sent from the iPhone by a Shortcut.

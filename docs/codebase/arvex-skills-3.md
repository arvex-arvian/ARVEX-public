# arvex/skills/ (part 3 of 4: PC to timers)

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

## PC
- `pc.py` (77): volume, media keys, brightness, lock, and sleep or shut down after a yes.
- `_pc_adapter.py` (37): what a PC adapter can do, its error, and the off-Windows adapter.
- `_pc_numbers.py` (40): spoken percents, clamping, and the new level for up, down or set.
- `_pc_power.py` (77): the delayed, cancellable sleep and shutdown, and its confirm tool.
- `_pc_skill.py` (39): setup, tools and cancelling a pending power action.
- `_pc_text.py` (18): steps, delays, spoken lines and phrases.
- `_pc_tools.py` (116): volume, media key, brightness and lock tools.
- `_pc_windows.py` (139): picks the adapter; the real Windows one (COM, WMI, user32).

## PC health
- `pc_health.py` (166): "how's the PC doing?" answered locally, and optional alerts.
- `pc_health_readers.py` (86): where the numbers come from and their limits.
- `pc_health_summary.py` (88): the readings and the spoken answer.

## Phone
- `phone.py` (173): the iPhone web app: starts the phone server, pairs and forgets phones.
- `phone_bridge.py` (63): PC side of the phone's quick actions, Face ID approvals and speech hook.
- `phone_call.py` (147): the call skill: finds the contact and the goal of a call.
- `phone_context.py` (95): today's calendar and city from the phone.
- `phone_face_id.py` (59): "set up Face ID on my phone": registers one passkey.
- `phone_tasks.py` (180): phone tasks: text, call, remind, alarm, timer, open app, directions.
- `phone_words.py` (88): what the phone skill listens for and says.

## Presence
- `presence.py` (55): "am I away?" and where alerts will go, no Claude.

## Publish check
- `publish_check.py` (52): "did everything I published go live okay?".

## Reminders
- `reminders.py` (196): reminders that survive a restart, and snooze.
- `_reminders_base.py` (51): settings, sentences and the Reminder type.
- `_reminders_book.py` (151): the reminders stored in the local database.
- `_reminders_times.py` (169): times, the sentences built from them and "snooze".
- `_reminders_tools.py` (121): tools Claude calls to add, list, cancel and snooze.

## Reply length
- `reply_length.py` (98): "be brief", "you can say more", "talk normally".

## Reply speed
- `reply_speed.py` (147): "how fast are you today?" and the speed chart.
- `reply_speed_log.py` (65): reads reply times from the log file.
- `reply_speed_report.py` (77): today's reply speed against recent days.

## Run command
- `run_command.py` (120): run a command on the PC by voice ("run the tests in ARVEX").
- `_run_command_blocked.py` (79): blocked list, allow-list lookup and a clean environment.
- `_run_command_folder.py` (54): the working folder and argument list.
- `_run_command_speech.py` (109): read-back, spoken summary and the command's name.
- `_run_command_text.py` (33): tables, limits and spoken lines.
- `_run_command_tool.py` (112): the tool and its gate (tier, precheck, read-back).
- `_run_command_watch.py` (52): the jobs and the watcher that speaks the summary.

## Self update
- `self_update.py` (185): keeps this copy of ARVEX up to date.
- `self_update_voice.py` (178): "are you up to date?", "update yourself" and the hand-over.

## Shop
- `shop.py` (159): shop products and listings by voice ("make the budget planner").
- `shop_buyers.py` (136): buyer reply drafts and the shop check.
- `shop_commands.py` (132): phrase matching and command dispatch.
- `shop_listing.py` (141): write, show, hide and read a listing.
- `shop_make.py` (104): the make job, the savings tab and the Claude draft call.
- `shop_phrases.py` (118): phrases, spoken replies and helpers.
- `shop_sales.py` (177): sales answers and the Payhip import.
- `shop_sync.py` (84): the shop clients and read-only sales sync.

## Short slots
- `short_slots.py` (179): which voice speaks a Short and when each channel's Shorts go public.
- `_short_slots_time.py` (50): reading and saying the slot times.

## Shorts
- `shorts.py` (196): the YouTube Short script writer ("write a Short about X").
- `shorts_drafting.py` (152): the Claude call, reply parsing and one fix pass.
- `shorts_matching.py` (133): matching spoken requests.
- `shorts_parsing.py` (166): reply parsing, cleaning and problem checks.
- `shorts_patterns.py` (44): request patterns and word lists.
- `shorts_prompts.py` (98): prompt texts, the draft and request types.
- `shorts_render.py` (71): markdown, folder and file helpers.
- `shorts_running.py` (151): `run`, each channel's default template and per-request pieces.
- `shorts_said.py` (76): limits and spoken lines.
- `shorts_saving.py` (118): saving versions, finding and reading back the latest script.
- `shorts_script.py` (143): the Fact and Script types, word counting, text helpers.
- `shorts_shorter.py` (98): "make it shorter" and the spoken summary.
- `shorts_styles.py` (152): set-up, two-voice dialogue and style templates.
- `shorts_voicing.py` (115): the "Short ready" push, close and the voiceover.
- `shorts_writing.py` (144): prompt building and writing a new Short.

## Shorts clips
- `shorts_clips.py` (182): Flow clips for an approved storyboard, and credits left.
- `_shorts_clips_common.py` (134): spoken lines, phrases and shared pieces.
- `_shorts_clips_job.py` (105): the background clip chain and how it ends.
- `_shorts_clips_make.py` (157): "make the clips": checks, plan and the spoken yes.
- `_shorts_clips_status.py` (103): progress, credits and the last video's ledger.

## Shorts storyboard
- `shorts_storyboard.py` (168): a free storyboard for a Short and Dilshan's OK on it.
- `_shorts_storyboard_board.py` (183): draft, check, save, stills and push.
- `_shorts_storyboard_edit.py` (182): "approve", "read me" and "change shot N".
- `_shorts_storyboard_text.py` (89): spoken lines, prompts and matching helpers.

## Sinhala voice
- `sinhala_voice.py` (23): "which voice do you use for Sinhala?", no Claude.

## Siri setup
- `siri_setup.py` (43): the three steps for the "Hey Siri, ARVEX" Shortcut.

## Timers
- `timers.py` (164): timers, alarms and the stopwatch.
- `_timers_check.py` (65): the background checker that announces what is due.
- `_timers_ops.py` (167): add, ask, cancel and the stopwatch.
- `_timers_tools.py` (149): matching what was said, and the tools Claude calls.
- `_timers_words.py` (162): limits, items and every sentence ARVEX says.

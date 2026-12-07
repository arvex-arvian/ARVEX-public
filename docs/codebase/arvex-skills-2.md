# arvex/skills/ (part 2 of 4: face to office updates)

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

## Face layout and screen
- `face_layout.py` (132): the big TV layout of the face, switched by voice for this session.
- `face_screen.py` (186): "move to screen 2" and "which screen are you on?", no Claude.

## Family
- `family.py` (86): who is enrolled, and mark an enrolled voice as family, guest or forgotten.

## Files
- `files.py` (158): find files, show one in Explorer, read one to summarise, tidy them.
- `files_change.py` (115): Recycle Bin, name checks and error lines for changing files.
- `files_change_core.py` (158): checks, the safe copy and the base of the file-changing tools.
- `files_change_tools.py` (182): move, copy, rename, new-folder and delete tools.
- `files_paths.py` (140): the one path check, search roots and the Explorer opener.
- `files_read.py` (151): reads text out of .txt, .md, .pdf and .docx.
- `files_search.py` (109): the limited folder walk that finds files.
- `files_skill.py` (81): the skill's methods as a mixin.
- `files_state.py` (112): what the last search found, shared by the tools.
- `files_tools.py` (144): the find, reveal and read tools.
- `files_words.py` (75): limits, spoken lines, file kinds and patterns.

## Freelance
- `freelance.py` (185): our services, the gig finder and Freelancer bids by voice.
- `_freelance_gigs.py` (135): check a gig, read the best new ones, draft a bid.
- `_freelance_lines.py` (118): what it says, the words it answers to, small helpers.

## GitHub
- `github.py` (139): read-only GitHub: PR checks, merges and reviews.

## Glitches
- `glitches.py` (149): "any glitches today?": what went wrong today.

## Guest mode
- `guest_mode.py` (74): guest mode on, off and status.

## Guide funnel
- `guide_funnel.py` (96): the "comment GUIDE" funnel per channel: on, off and its link.

## Hardware check
- `hardware_check.py` (50): "what can this PC run?" (for example a local brain).

## Heard check
- `heard_check.py` (94): tune the "Did you mean ...?" check by voice.

## Hourly
- `hourly.py` (198): announces the hour out loud, turned on and off by voice.
- `hourly_setting.py` (44): the saved on/off setting.
- `hourly_words.py` (54): its commands and the line spoken at the hour.

## HQ
- `hq.py` (171): opens ARVEX HQ (the one-page office app) on a tab by voice.

## Incidents
- `incidents.py` (90): "any incidents?" and the incident report.

## Keyboard
- `keyboard.py` (81): type text and press one key combo in the focused window.
- `_keyboard_skill.py` (60): setup, tools, match and run.
- `_keyboard_text.py` (29): spoken lines, limits and key words.
- `_keyboard_tools.py` (143): the two confirm-first tools, `type_text` and `press_keys`.
- `_keyboard_types.py` (66): errors, key combo, focus and the adapter protocol.
- `_keyboard_windows.py` (104): the real Windows keyboard adapter.
- `_keyboard_words.py` (58): word parsing and checks.

## Language
- `language.py` (89): switch between Sinhala, English and auto.

## Laptop ready
- `laptop_ready.py` (109): "is the laptop ready?": the Remote Control keep-warm.

## Legiit
- `legiit.py` (95): which Legiit service is next, and mark one as live.

## Meeting notes
- `meeting_notes.py` (134): saves the meeting notes when a meeting stops; ask for them later.
- `_meeting_notes_ask.py` (81): reading notes back, the commitments and opening the file.
- `_meeting_notes_delete.py` (90): delete notes by voice.
- `_meeting_notes_parse.py` (131): parse a request, the day words and the commitments line.
- `_meeting_notes_setup.py` (106): setup, start-up prune, action log, close and save callbacks.
- `_meeting_notes_text.py` (43): phrases, limits and the parsed request.
- `_meeting_notes_tool.py` (25): the delete handle used by the strong confirmer.

## Meetingport
- `meetingport.py` (182): "cover me": ARVEX's face joins the meeting and the mic is muted for it.
- `_meetingport_switch.py` (181): start, stop, face state, cover, back, off and on.
- `_meetingport_words.py` (110): spoken lines, words it answers to, and opening the real camera.

## Meetings
- `meetings.py` (186): free time today and warnings before meetings.

## Message me
- `message_me.py` (122): send a message to Dilshan's phone.

## Mishears
- `mishears.py` (191): opt-in local note of mishears, and an offer to fix a repeat one for good.
- `_mishears_files.py` (90): the file work, run in a thread.
- `_mishears_words.py` (51): what it says and how it reads commands.

## Nova cut
- `nova_cut.py` (158): the Sunday Short cut from the week's long Nova video.
- `nova_cut_words.py` (46): commands, spoken lines and limits.
- `nova_cut_work.py` (104): cuts the Short, queues it for the final OK, sends one push.

## Office alerts
- `office_alerts.py` (199): watches the office and tells Dilshan when it is stuck.
- `_office_alerts_poll.py` (102): the poller: start, stop, save and back off.
- `_office_alerts_words.py` (31): the commands and answers.

## Office control
- `office_control.py` (161): pause or resume the office, "build ticket N next".
- `_office_control_actions.py` (148): the actions on Gitea: pause, resume, status, top-up, steer.
- `_office_control_labels.py` (52): labels, lines, words and ticket helpers.
- `_office_control_start.py` (102): "start working": queue the earning tickets, then resume.

## Office status
- `office_status.py` (166): read-only office status: merged today, waiting on Dilshan.
- `_office_status_checks.py` (72): the alarm's self-check lines and the OK queue read.
- `_office_status_gitea.py` (102): the cached searches and Gitea reads.
- `_office_status_lines.py` (108): the spoken status, merged, waiting and asks lines.
- `_office_status_text.py` (126): settings, phrase patterns and title helpers.

## Office tickets
- `office_tickets.py` (170): create a ticket, list open PRs and pending tickets on Gitea.
- `office_tickets_create.py` (86): "create a ticket": asks for a yes, then creates it.
- `office_tickets_lines.py` (152): what it says about open PRs and pending tickets.

## Office updates
- `office_updates.py` (187): "keep me posted": tells Dilshan about merges and approvals.
- `_office_updates_collect.py` (124): turns one poll's answers into events, no I/O.
- `_office_updates_events.py` (161): settings, the event, its spoken lines and saved state.
- `_office_updates_poller.py` (132): the poller that runs while it is on.

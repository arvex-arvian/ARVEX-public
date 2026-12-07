# arvex/ packages (part 3 of 3: startup to watch)

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

Parts: [1](arvex-packages-1.md) (assistant_parts, autopilot, brain, browser, calls, config) ·
[2](arvex-packages-2.md) (freelance, meetingport, notes, notify, providers, publish, shop) ·
**3** (startup, tools, vault, watch).

## arvex/startup/ (11 files, 968 lines)
The pieces `arvex.main` starts ARVEX with: arguments, checks, wiring, faces, serving and shutdown.
- `__init__.py` (5): marks the package and lists its pieces.
- `args.py` (33): command-line arguments; a new flag goes here.
- `builders.py` (97): builds the memory, lists, transcriber and notes runner.
- `checks.py` (192): start-up checks: `--check`, speech model load, silent-mic warning, priority.
- `demo.py` (42): `--demo`: serves only the face on 127.0.0.1, cycling its four states.
- `errors.py` (7): the error that stops ARVEX from starting.
- `faces.py` (98): opens the face and side screens at start-up and closes them.
- `serving.py` (178): the face server (127.0.0.1 only unless the owner changes it) and shutdown.
- `speaker.py` (41): voice lock and the speaker gate: who ARVEX listens to.
- `voice.py` (84): the voices: stock chain, Dilshan's clone, Sinhala and the local backup.
- `wiring.py` (191): builds the `Assistant` and starts echo cancelling.

## arvex/tools/ (17 files, 2,072 lines)
Tools Claude can call during a reply, each behind one policy gate.
- `__init__.py` (8): marks the package.
- `about.py` (115): ARVEX looks up details about itself in its bundled files (offline).
- `base.py` (117): the `Tool` base class, one small class per tool.
- `camera.py` (172): one webcam photo, only when asked and the camera setting is on.
- `controls.py` (172): tools for ARVEX's own controls, so any wording works.
- `email.py` (175): email tools; read output is treated as untrusted.
- `email_read.py` (113): the read-only email tools (unread list and read one).
- `email_session.py` (130): mail shown this session and the draft built from a send call.
- `email_text.py` (77): cleaning mail for speaking and the read-back.
- `explain.py` (178): explains ARVEX's own code from a keyword index of its modules.
- `lists.py` (92): named lists (shopping, to-do) kept in SQLite.
- `memory.py` (141): long-term memory tools; saving needs the owner's own words.
- `policy.py` (188): decides whether a tool may run: tiers, enabled list, permissions file.
- `policy_overrides.py` (57): reads the enabled-tools setting and the permissions file.
- `registry.py` (31): the set of tools Claude may call.
- `screenshot.py` (187): one screenshot of one screen, only when asked.
- `weather.py` (119): weather from Open-Meteo; only the city is sent.

## arvex/vault/ (8 files, 695 lines)
The password vault and the one redactor for all text ARVEX writes, sends or shows. Not wired to Claude.
- `__init__.py` (8): marks the package and points to the design note.
- `binding.py` (38): checks a name and binding target typed by the user.
- `bitwarden.py` (168): the Bitwarden backend through its official command line.
- `cli.py` (103): `python -m arvex vault add|list|remove`; passwords are typed hidden.
- `credman.py` (121): the Windows Credential Manager backend.
- `redact.py` (134): one redactor for every place ARVEX writes, sends or shows text.
- `select.py` (42): picks the vault backend from a setting.
- `types.py` (81): shared types: secret wrapper, binding, errors, backend protocol.

## arvex/watch/ (38 files, 4,359 lines)
Watchers and office alerts: quiet checks that tell Dilshan when something is true, or when ARVEX gave up.
- `__init__.py` (178): the watcher itself: running conditions and telling Dilshan.
- `alarm_checks.py` (155): the office alarm's own checks, as pure functions.
- `alarm_checks_base.py` (45): the alarm's names, limits and what one run read.
- `alarm_checks_text.py` (79): the alarm's push text in fixed words.
- `conditions.py` (154): what a watcher can wait for (no network or shell).
- `gitea.py` (88): a small client for the office's own Gitea server, for voice commands.
- `github.py` (176): read-only GitHub for PR watchers (checks finished, reviews).
- `incidents.py` (196): one local incident log: each kind of failure is one line with a count.
- `incidents_rows.py` (99): the incident log's rows, ids and merge rule.
- `local_checks.py` (171): the office's check of this PC's own files every five minutes.
- `local_checks_base.py` (82): the local check's names, ids, limits and reads.
- `local_checks_text.py` (64): the local check's push in fixed words.
- `merge_queue.py` (192): approved PRs merge one at a time, each up to date with main.
- `merge_queue_parse.py` (108): reads Gitea's answers and the saved state for the queue.
- `merge_queue_pick.py` (85): which PR goes next, leaving one, bringing one back.
- `merge_queue_types.py` (108): the merge queue's constants, types and protocols.
- `office_checks.py` (162): the office watchdog's health checks as pure functions.
- `office_checks_facts.py` (105): the checks' ids, thresholds and the facts they read.
- `office_checks_lines.py` (58): the checks' spoken lines.
- `office_read.py` (113): reads the office's state from Gitea (GET only).
- `office_read_alarm.py` (118): the alarm's extra reads: health, pause, queue, autopilot.
- `office_read_base.py` (94): the GET-only Gitea client and small parsing helpers.
- `office_read_ci.py` (115): CI, release and compare parsers for the self-check.
- `office_read_files.py` (121): reads from files on this PC and Gitea's database (read only).
- `office_read_jobs.py` (87): job and runner parsers and the two job lists.
- `office_read_office.py` (75): reads the office's four parts and builds a snapshot.
- `office_read_prs.py` (55): PR parsers: merged times, tickets named, open PRs.
- `office_read_self.py` (135): the self-check's reads: open PRs and CI, timers, release.
- `office_requests.py` (133): Dilshan's own requests to the office, steered by voice.
- `office_state.py` (181): what the office alerts remember and when they tell.
- `rc_warm.py` (109): keeps each laptop's Claude Remote Control session warm.
- `rc_warm_beat.py` (126): the keep-warm heartbeat, its files and the voice switch.
- `rc_warm_inbox.py` (61): the PC side of the keep-warm beat route.
- `rc_warm_text.py` (88): keep-warm alarm checks and what ARVEX says about the laptops.
- `self_checks.py` (167): the office self-check: is its own machinery still working?
- `self_checks_base.py` (123): the self-check's ids, thresholds, snapshot and helpers.
- `self_checks_merge.py` (68): the self-check's merge helper and clash checks.
- `self_checks_text.py` (85): the self-check's push text.

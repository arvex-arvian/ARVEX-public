# scripts/: setup, the office tools and helpers

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

**Totals:** 207 files, 22,436 lines. No code file is over 200 lines (the biggest are 199: `office_alarm.py`, `office_board.py`, `gitea/backup.ps1`, `gitea/restore.ps1`). None of these are imported by `arvex/`; most run the automated office.

| Folder | What it is | Files | Lines |
| --- | --- | --- | --- |
| `scripts/` | Windows setup and launchers, doc builders, and the office's tools (dashboard, manager, alarms, merge queue) | 113 | 12,627 |
| `scripts/gitea/` | The self-hosted code server: install, nightly encrypted backup and restore, and the `gh` stand-in | 17 | 1,561 |
| `scripts/gitea/ghlib/` | The code of the `gh` stand-in, which answers GitHub CLI calls from Gitea | 17 | 1,714 |
| `scripts/office/` | The office manager's logic, one module per group | 11 | 906 |
| `scripts/office-pc/` | Guards and loops that run on the office laptop (merges, Docker, disk, battery, alerts) | 49 | 5,628 |

Files whose names share a stem were split from the first one in round 2 or 3 and work together.

## scripts/: setting up and running ARVEX on Windows

- `setup.bat` (4) / `setup.ps1` (195) / `setup-steps.ps1` (42): one-time ARVEX setup on Windows.
- `run.bat` (12): double-click to start ARVEX. `demo.bat` (10): the face cycling its states, no API key needed.
- `install-autostart.bat` (31): start ARVEX at Windows sign-in. `install-starter.bat` (67): the small starter that lets the phone start ARVEX.
- `setup-local-brain.bat` (49): install the free local backup brain. `setup-own-voice.bat` (43): set up ARVEX speaking in the owner's own voice, on the PC only.
- `install-claude-hooks.ps1` (67), `claude_hook.py` (98): Claude Code hooks that tell ARVEX a session stopped or needs an answer.
- `build_installer.py` (193), `installer_offline.py` (98), `offline_bundle.py` (166): build the one-click and offline Windows installers.
- `lock_requirements.py` (85): pin every package to one exact version with hashes.
- `__init__.py` (0): makes `scripts` importable for tests.

## scripts/: building docs and releases

- `build_config.py` (81): builds `.env.example` and the configuration doc from `config.d/` fragments.
- `build_voice_commands.py` (125): builds the voice commands doc from its fragments.
- `build_runbook.py` (106): builds the office runbook from its fragments. `build_runbook_kit.py` (171): prints the runbook kit templates to PDF.
- `changelog_fragments.py` (110), `changelog_parse.py` (126): one changelog file per PR, merged at release.
- `release_due.py` (48), `release_notes.py` (67): whether main needs a release, its version and its notes.
- `feature_list.py` (186): keeps the pinned "New features" issue up to date.
- `docs_only.py` (44): decides whether a PR only changes plain documents.

## scripts/: the office's tools

- `office_manager*.py` (6 files, 734): fills free developer slots with ready tickets and reports why.
- `office_queue_topup*.py` (4 files, 533): keeps ten tickets ready so the office never runs dry.
- `office_health*.py` (7 files, 760): finds what holds the office up and fixes what is safe to fix.
- `office_alarm*.py` (5 files, 574), `install-office-alarm.ps1` (44): pushes a phone alert when the office stops or breaks.
- `office_dashboard*.py` (11 files, 1,290): builds the data for the live office dashboard.
- `office_board*.py` (3 files, 354): keeps the office project board in sync with the tickets.
- `office_cards*.py` (3 files, 381): the HQ CARDS tab (earnings, videos, calendar, reports, accounts).
- `hq_data*.py` (5 files, 674): extra data for HQ's CARDS, INBOX and USAGE tabs.
- `hq_jobs*.py` (3 files, 516): HQ's live JOBS tab, read only, with token-like text hidden.
- `bug_watch_feed*.py` (6 files, 708): the JSON behind HQ's WATCH, VIDEOS and TREE tabs.
- `office_bots.py` (83): who the office's own comments, PRs and runs come from.
- `office_capacity.py` (118): busy and idle time per role for the daily report.
- `merge_queue*.py` (4 files, 431), `install-merge-queue.ps1` (38): merges approved PRs one at a time, each up to date with main.
- `approver_model.py` (119), `approver_read.py` (53), `approver_shortcut.py` (197): pick the approver's model, and skip a repeat approval.
- `triage_action.py` (154): triage actions with their limits enforced in code.
- `platform_safety.py` (188), `speed_alarm.py` (58): keep the office at a calm, human pace on the code host.
- `security_alerts.py` (155): turns open security alerts into office tickets.
- `outside_activity.py` (196), `outside_digest.py` (152): a digest of what people outside the office did on the repo.
- `command_guard.py` (90): a Claude Code hook that refuses chained or heredoc shell calls.
- `usage_watch*.py` (4 files, 493): warns at 70% and 90% of the weekly Claude plan, with a forecast.
- `usage_plan.py` (70), `usage_scope.py` (104), `usage_by_role.py` (74): the weekly usage plan, what it allows, and spend by role.
- `rc_keepwarm.py` (195), `rc_session_task.py` (79), `rc_timing_log.py` (40), `rc_beat_post.py` (59), `rc_timing_hook.py` (50), `install-rc-keepwarm.ps1` (59): keep the laptop's Remote Control session warm.
- `backup_repo.py` (76): daily backup of the whole repo as one git bundle.
- `disk_guard.py` (112): a phone alert when the system drive runs low on space.
- `sinhala_stt_bench*.py` (4 files, 581): compares local speech-to-text models on Sinhala clips.

## scripts/gitea/: the code server

- `install-gitea.ps1` (118), `install-as-admin.ps1` (59), `RUN-ME-AS-ADMIN.bat` (4): first-time install of the code server.
- `join-runner.ps1` (142): adds a laptop as a test runner.
- `backup.ps1` (199), `backup-push.ps1` (18), `backup-setup.ps1` (95): the nightly encrypted backup, its failure alert and its one-time setup.
- `backup_common.py` (99), `backup_night.py` (187), `backup_private.py` (145): shared parts, the 2am encryption step and the private half of the backup.
- `restore.ps1` (199), `restore-helpers.ps1` (42), `backup_restore.py` (115), `RESTORE-ARVEX.bat` (7): bring ARVEX back from the backup, and practise it.
- `gh` (93), `use-gh.sh` (25): the `gh` stand-in and the step that puts it first on the runners' path.
- `milestone_rules.py` (69): which milestone a new ticket belongs in.

## scripts/gitea/ghlib/: the gh stand-in (split out in #1714)

- `__init__.py` (5): package note. `cli.py` (175): the subcommands and flags the workflows use.
- `base.py` (85): settings, errors and HTTP. `client.py` (103): one repository's API with paging and caches.
- `helpers.py` (124): times, links, logins, labels and GitHub names on Gitea answers.
- `issue.py` (137): `gh issue`. `pr.py` (124): `gh pr`. `release.py` (91): `gh label` and `gh release`. `runs.py` (129): `gh run` and `gh workflow run`.
- `lists.py` (143): finding issues and PRs. `search.py` (64): what `--search` text means.
- `fields.py` (120), `runfields.py` (84): `--json` shaping for issues, PRs, runs and releases.
- `rollup.py` (73): a PR's check status rollup. `output.py` (35): `--json` and `--jq` output.
- `api.py` (117), `api_routes.py` (105): `gh api`, mapping GitHub paths to Gitea's.

## scripts/office/: the office manager's logic

- `__init__.py` (8): package note. `model.py` (157): tickets, plans, labels and settings.
- `plan.py` (178), `plan_limits.py` (79): which tickets start now, and the limits on that.
- `eligibility.py` (142): which tickets the manager may start. `queue.py` (54): who queued or paused a ticket.
- `slots.py` (61): developer slots. `runs.py` (110): the circuit breaker and waiting runs.
- `budget.py` (30): Claude spend and the budget note. `quiet.py` (39): quiet hours. `growth.py` (48): the growth hand-over.

## scripts/office-pc/: guards on the office laptop

- `README.md` (125): what runs on the office PC and how to start it.
- `delivery_lead.py` (177), `lead_round.py` (169), `lead_merge.py` (162), `lead_guards.py` (117), `lead_git.py` (57), `lead_calls.py` (65): the Delivery Lead, the only one that hands PRs to be merged, in order.
- `auto_merge2.py` (144), `merge_loop.py` (127), `merge_catch_up.py` (80), `merge_watch.py` (96): the merge helper and its loop, catch-up and merge alerts.
- `fresh_rounds.py` (181), `fresh_pause.py` (67): start fix and conflict rounds when slots sit idle.
- `auto_bug_tickets.py` (199), `bug_problems.py` (68), `bug_state.py` (53), `bug_feeds.py` (47), `bug_milestone.py` (26): turn watcher problems into tickets.
- `red_tickets.py` (169): one ticket per red line on the health page.
- `guard_status.py` (169), `guard_page.py` (145), `guard_rows.py` (98): the guard status page for the phone.
- `heartbeat.py` (164): notices a dead guard.
- `docker_guard.py` (184), `docker_pause.py` (148), `docker_networks.py` (122), `docker_rerun.py` (78): pause the office while Docker is down, then re-run failed checks.
- `disk_watch.py` (172), `disk_docker.py` (93): warn before the disk fills and prune what regrows.
- `shrink.py` (135), `restore_after_shrink.py` (140): shrink Docker's disk and always bring the office back.
- `gentle_runner.py` (161), `runner_change.py` (74), `runner_windows.py` (73): light and full mode for the runners without cutting jobs off.
- `runner_guard.py` (131), `runner_pause.py` (37): alert when jobs can't run; respect a planned pause.
- `battery_guard.py` (186), `battery_power.py` (38): warn before the laptop sleeps on battery.
- `burn_guard.py` (174), `job_failures.py` (101): stop the office when usage climbs but nothing merges; Gitea timeouts are re-run apart, and Docker-down failures don't count.
- `model_guard.py` (47): keeps the office model on the agreed default.
- `speed_guard.py` (118): alert when HQ, the code server or rounds are slow.
- `digest_guard.py` (182), `digest_problems.py` (95): a repeating alert while the office is stuck.
- `promise_guard.py` (162): a promised time that passes undelivered raises an alert.
- `ask_reminder.py` (71): an hourly reminder while something waits on the owner.
- `milestone_guard.py` (141): no open ticket is left without a milestone.
- `claude_app_guard.py` (128), `claude_app_guard_run.py` (56): keep the Claude desktop app running.
- `import_bundles.py` (106): import cloud builders' bundles as branches with one PR each.
- `notify.py` (26): push a short phone alert. `state_file.py` (108): state files written whole or not at all.
- `module_view.py` (17): reads a script's settings at the moment they are used.

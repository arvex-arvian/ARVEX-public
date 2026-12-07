# Office PC scripts

The scripts that run the ARVEX office on the Windows PC next to Gitea. They live in the repo so a new laptop can be
set up from here alone (#1486). On the PC they run from `C:\gitea\office-tools`, a copy of this folder.

No secrets are in these files. They read:

| Secret | Where it lives on the PC (never in the repo) |
| --- | --- |
| Gitea bot token | `C:\gitea\secrets\bot-token.txt` |
| ntfy topic | `ARVEX_NTFY_TOPIC` in ARVEX's `.env` (`C:\Users\dilsh\ARVEX\.env`) |
| Google Drive copy of backups | `C:\gitea\secrets\rclone.conf` |

## What runs, and how

| Scheduled task | Runs | What it does |
| --- | --- | --- |
| ARVEX delivery lead | `pythonw delivery_lead.py`, every 10 min | The only one that hands approved PRs to the merge helper, one at a time, in order; catches up clean clashes (#1477) |
| ARVEX merge helper | `python auto_merge2.py`, at logon, keeps running | Merges what it is handed (`add-*.json` from the Delivery Lead), once CI is green |
| ARVEX merge watch | **Do not create it** (or create it disabled) | `python merge_watch.py` queued every approved PR at once. Stopped on 9 Nov: the Delivery Lead does this now, one at a time |
| ARVEX ask reminder | `pythonw ask_reminder.py`, every hour | One push while anything waits on Dilshan (#1485) |
| ARVEX test checklist | `pythonw test_checklist.py`, every 15 min, "do not start a new instance" | One `Test checklist <date>` issue a day at most of what merged; a tick closes its tickets; a push every 15 min (not 11pm–7am) until done (#2279). Needs `test_checklist_build.py`, `_reads.py` and `_ticks.py` next to it |
| ARVEX boot check | `pythonw boot_check.py --laptop <office\|private> --state <ARVEX>\data`, 10 min after sign-in, not elevated (the runners are then unchecked) | Read-only PASS/FAIL per office piece after a reboot (#1519). Set up, with every piece's start-at-boot setting, by `install-boot.ps1`; the list is `docs/office/boot-inventory.md` |
| (SYSTEM) nightly backup | `scripts/gitea/backup.ps1` at 2am | Gitea dump plus a bundle of every repo, 14 nights kept, copy to Google Drive. Pushes Dilshan when it fails. The live copy is `C:\gitea\backup.ps1` |

`daily_report.py` (#2374) is the short 10am and 5pm push; it needs `daily_report_counts.py`, `daily_report_gitea.py` and `daily_report_repeats.py` next to it: `docs/office-runbook.d/038-office-daily-report.md`.

`decision_alert.py` (#2335) pushes a decision (question, then numbered options; keep it next to `office_push.py` and `state_file.py`): `docs/office-runbook.d/086-decision-alert.md`.

`notify.py` sends a push (`--high` for urgent). `import_bundles.py` holds the shared Gitea client (`call`) the
others use, and imports cloud builders' bundles as PRs. `burn_guard.py` (#1458) and `runner_guard.py` (#1498) are
run by the delivery lead each time, so they must sit next to `delivery_lead.py`, and so must `model_guard.py` (#1562, alerts
once when `OFFICE_MODEL` isn't Sonnet outside a dated window) and `auto_merge2.py`, which reads `drop-<n>.txt` files the
delivery lead writes for a PR stuck 30 minutes. Restart the merge helper after updating its copy. The burn guard makes the
`office-paused` label itself if Gitea doesn't have it yet. Since #1903 it imports `job_failures.py`, which must sit next
to it: jobs that failed on a Gitea timeout or refused call are re-run alone (2, 4, 8 min apart, 3 times) and not
counted as failures. Reading Gitea's `.zst` logs needs Python 3.14 or `zstandard`; without either every failure counts
as real, as before. The delivery lead also calls `auto_bug_tickets.py`
(#1506) and `promise_guard.py` (#1508), which are **not in the repo yet**; until they are, it logs "auto bug tickets
skipped" and "promise guard skipped" each run and carries on. `claude_app_guard.py` (#1514) is run the same way: it
starts the Claude desktop app when it is closed and pushes Dilshan, because a closed app means no office thread on
that laptop can be woken. It never closes a running app. It reopens the app even when Dilshan closed it himself;
an empty file `C:\gitea\office-tools\claude-app-off` keeps it closed until the file is deleted.

Since #1778 some scripts import helper files split out of them; copy the helpers next to them *before* the new script,
or the script fails on import. `delivery_lead.py` needs `lead_round.py`, `lead_merge.py`, `lead_git.py`,
`lead_guards.py`, `lead_calls.py` (#2080) and `module_view.py` (without them no round runs and nothing is merged). `docker_guard.py` needs
`docker_pause.py`, `docker_networks.py`, `docker_rerun.py`, `module_view.py`, and since #2387 `office_resume.py` and
`runner_change.py` (copy both first); it reads `runner_windows.py` and `gentle_runner.py` too, if they are there; `shrink.py` and
`restore_after_shrink.py` import it, so they need them too. `guard_status.py` needs `guard_rows.py`, `guard_page.py`
and `module_view.py` (without them the health page logs "health page skipped" and goes stale). `clash_days.py`
(#1934) counts the PRs that clashed each day and gives the health page its "PR clashes" row; without it the round logs
"clash count skipped" and the page leaves the row out. `auto_merge2.py`
needs `merge_catch_up.py`, `merge_loop.py` and `module_view.py`; restart the merge helper after copying all three.
`gentle_runner.py` needs `runner_windows.py` and `runner_change.py`; without them the runner guard and the health page
treat it as missing and ignore its drain marks. `auto_bug_tickets.py` needs `bug_problems.py`, `bug_state.py`, `bug_feeds.py` and `bug_milestone.py`.
Since #1572 `import_bundles.py`, `auto_merge2.py` and `delivery_lead.py` all need `git_auth.py` (the token reaches git
through `GIT_CONFIG_*` environment variables, not the command line): copy it **first**, and check `git --version` is
2.31 or newer, or every fetch and push fails with an auth error.

`shrink.py` (#1650) compacts Docker's disk by hand and always brings the office back: it starts
`restore_after_shrink.py` detached before it stops anything, so Docker, the runners and the planned pause are restored
(one push) even when Docker hangs, the UAC prompt is declined or the session ends. Keep both next to `docker_guard.py`
and `digest_guard.py`; `docker_guard.py` imports `digest_guard.py` for its low-disk line. `digest_guard.py` imports
`digest_problems.py` (#1779), so copy that next to it too, and copy it *before* the new `digest_guard.py`: without it
`docker_guard.py`, `shrink.py` and `restore_after_shrink.py` fail on import (the round logs "docker guard skipped",
so a planned pause never ends and the battery guard cannot drain the runners).

The digest also reads the newest `Security audit YYYY-MM-DD` ticket, open or closed (#1646). Its pushes end with
"Last security audit: <date>", and the line is a stuck (red) one when that date is over 3 days old or no such ticket
exists ("never"). A failed read keeps the last answer and logs "digest: audit read skipped". The red ticket for it
points at #1131 (the audit itself), so nothing new is filed while that is open. Copy `red_tickets.py` with it.

`speed_guard.py` (#1571) is run by the delivery lead each round (keep it next to `delivery_lead.py`): it pushes Dilshan when HQ or Gitea take over 5 s, a round over 5 minutes, or Gitea's write log `C:\gitea\data\gitea.db-wal` is over 300 MB (#1570), two rounds in a row, and shows a "Speed" row on the health page with the WAL size ("WAL: no data" when the file is missing). It only reads the WAL file's size: it never opens Gitea's database or forces a checkpoint.

`wal_guard.py` (#2357) is run by the delivery lead first in each round (keep it next to `delivery_lead.py` and `state_file.py`): once Gitea's write log `gitea.db-wal` passes 500 MB it pushes Dilshan once, with the size and the "WAL push arrived" section of `docs/gitea-slow-runbook.md`, and again only after the file was back under 500 MB. It only reads the file's size; the 2am backup (`scripts/gitea/backup.ps1`) is what empties the log, with Gitea stopped. Its state is `wal_guard_state.json`; an error logs "wal guard skipped" and the round carries on.

`fresh_rounds.py` (#1659) is run by the delivery lead each round (keep it next to `delivery_lead.py`, `gentle_runner.py`, `runner_guard.py` and `fresh_pause.py`, which it imports since #1779). When fewer than 3 jobs wait and a runner slot is free, it pushes an empty retry commit (no force, from the delivery lead's clone) to the 5 oldest sent-back `office/` PRs whose head has not changed for 6 hours, so office-revise gives them a fresh try, and starts `office-conflicts.yml` when conflicted PRs are open and it has not run for 30 minutes. A PR that has had 4 fresh rounds gets no more; the digest names it as "needs a person". It does nothing while the office is paused on purpose (`OFFICE_AUTOPILOT` off, the `OFFICE_QUIET_HOURS` quiet hours unless an `office-quiet-off` issue lifts them, or the burn guard's `office-paused` ticket open), and logs one "fresh rounds paused: …" line when a pause starts. It skips a PR with a "### revise" fix round started in the last 2 hours (the fix job may still be running) or with 3 revise tries in the last 24 hours. The digest also shows "slots idle with N open PRs" as red, but not while paused or in a round that just started work. Each push and start is one line in `delivery-lead.log`; a failure logs "fresh rounds skipped" and the round carries on.

`gentle_runner.py` (#1617) is the light and full mode: `python gentle_runner.py light --capacity 3` (Dilshan's work hours) and `full --capacity 10` write the runners' new capacity and restart each runner only after its running jobs finish (Ctrl+C, then wait up to 2 hours; nothing is force-stopped; a draining runner takes no new job, and jobs longer than its `shutdown_timeout` of 2h are still cancelled by act_runner). Repeating the command retries a runner left pending. A runner that still has jobs at the limit is left running and shows red on the health page ("Runner mode" row). The digest and the health page also count "jobs cut off mid-way" over the last 24 hours. It does not change the runner address. `runner_mode_async.py` (#2289, keep it next to `gentle_runner.py`, which imports it) gives the Delivery Lead `drain`/`undrain`: the same command started detached with no window, so a round never waits; it starts nothing while a drain mark is live or the Docker guard holds the runners, and the detached run's output goes to `runner_mode_async.log`. The battery guard and the usage pacer's step 3 (`usage_pacer_runners.py`) use it.

**Questions to answer before trusting them (#1478).** Owner of both: the Delivery Lead (#1477).

| | Merge helper (`auto_merge2.py`) | Speed guard (`speed_guard.py`) |
| --- | --- | --- |
| Gitea or the network down | Every call raises. `main()` catches it per PR, logs `#<n> error`, and tries again in 60 s; nothing merges. A failed gate re-run POST is logged, keeps the PR blocked and isn't counted, so the next round tries again (#1562). | A failed or timed-out read counts as 30 s, so it is slow: two rounds in a row push "ARVEX office is slow", then at most every 2 hours. The push itself needs ntfy, so with no network at all nothing arrives. |
| 10× load | One extra GET for each PR whose `Approval gate /` job is red, and at most one gate re-run per commit (kept in memory, so a restart allows one more). PRs still merge one at a time, as the Delivery Lead hands them over. | The same reads each round, whatever the load: one HQ page, one Gitea API read and one file size (the WAL). |
| Stuck | A gate run that never finishes keeps the PR waiting until the Delivery Lead drops it after 30 minutes (`drop-<n>.txt`). | Each read stops at 30 s, so it can't hold up the round for long. An error inside it is logged as "speed guard skipped" and the round carries on. |
| Who notices it stopped | The office alarm's `helper_down` (no `live_plan.json` rewrite) and `helper_quiet` (PRs waiting, nothing in `auto-merge2.log`), pushed to Dilshan's phone. | No push of its own. The Delivery Lead sees "speed guard skipped" in `delivery-lead.log`, and the health page's Speed row stops changing. If the delivery lead itself stops, the other laptop's `heartbeat.py` pushes. |

`disk_watch.py` (#1619) is run by the delivery lead each round (keep it and `disk_docker.py`, its Docker helpers since #1856, next to `delivery_lead.py`): under 25 GB free on C: it prunes Docker build cache older than 3 days and dangling images (never volumes, Downloads, OneDrive, Videos or WSL) and pushes at most every 2 hours naming the biggest place and any it could not measure. Under 20 GB, where the #1529 guard already pushes every hour, it pushes only once per low spell and then only prunes.
Since #1691 it also measures the temp folder, the pip cache, Claude's session logs and Docker's disk file (`docker_data.vhdx`) on C:. A prune frees space only inside that file, so when the file holds 10 GB or more that Docker doesn't use, the push gives the one command to compact it (`python C:\gitea\office-tools\shrink.py`, #1650). It never starts a shrink itself: diskpart needs Dilshan to accept the UAC prompt.
Also since #1691, each round first calls `disk_upkeep.py` (keep it next to `disk_watch.py`): once every 24 hours, however much room C: has, it runs the same two prunes, so Docker's cache no longer piles up inside its disk file while C: still looks fine. A prune that fails is tried again after 6 hours and pushed once until a run works; a state file it can't save means no prune (`DISK UPKEEP could not save its state`). While the Docker guard has the office paused (a shrink), it waits.
Owner: reliability-engineer (thresholds and `PLACES`); the delivery lead only calls it. It needs neither Gitea nor the
network except for the push, and its cost per round is bounded (20 s measuring, 30 s `docker system df`, 120 s per
prune, all only when it pushes), whatever the number of PRs. Its state is saved before the push, so a state file it
can't write logs `DISK WATCH could not save its state` instead of pushing every round. The round log shows
`DISK WATCH ...` or `disk watch skipped: <error>` (for example until the file is copied); the 20 GB guard (#1529) and the
red health page (15 GB) stay as back-stops if it stops.

`milestone_guard.py` (#1594) is run by the delivery lead each round (keep it, and a copy of `scripts/gitea/milestone_rules.py`, next to `delivery_lead.py`) and works once a day: every open ticket with no milestone gets Office wiring, v0.1.0 or Earning, or is closed with a one-line reason (done, or a report or note). Waiting-on-dilshan, crypto, epic and idea tickets are left alone. It pushes Dilshan only for a ticket it can't place. `scripts/gitea/gh issue create` uses the same rules, so a new ticket starts with a milestone. Its numbers (`milestone_guard.summary_line()`, also the "Milestones" row on the health page) are the line "tickets without milestone: N found, N fixed, N closed, N parked" (parked only when there are any) that the 10am and 5pm summaries carry.

`daily_summary.py` (#1594) builds the 10am and 5pm self-check from the guards' state files and sends it with `--push` (keep it next to `daily_summary_guards.py`, `daily_summary_nightly.py`, `nightly_guard.py`, `red_tickets.py`, `notify.py`, `queue_empty.py` and `milestone_guard.py`); how to schedule it is in `docs/office-runbook.d/036-office-daily-summary.md`.

The milestone guard as an office process (#1478): **owner** reliability-engineer (it signs the close comments). **Gitea or network down:** any failed read stops the pass with no change and nothing saved; the next delivery-lead round tries again, and the summary line says "not checked yet today". **10x load:** it reads up to 500 open tickets, makes at most 100 changes a run, and the push names at most 8 numbers; the rest is picked up the next day. **Who notices when it stops:** the 10am/5pm summary shows "not checked yet today", the "Milestones" row on the health page stops updating, and a missing copy in `C:\gitea\office-tools` logs "milestone guard skipped" each round.

`clash_week.py` (#1641) is run by the delivery lead each round (keep it next to `delivery_lead.py`) and works in the
first Monday round of each week: it counts the files touched by 3+ open PRs or changed 20+ times on main in 14 days,
and the code files at 170+ lines, with `scripts/clash_hotspots.py`, and logs "Top clash files this week: ..." and the
170+ list. It only reports: no tickets, no pushes. **Deploy:** copy both `clash_week.py` and `../clash_hotspots.py`
into `C:\gitea\office-tools`; the delivery lead's clone only fetches, so it is never read from there.
**Owner** reliability-engineer. **Gitea or network down:** the git reads are local; a failed `files_of` or git read
logs `clash report skipped: <error type>` and the next round tries again. **10x load:** one files call per open PR
and two local git reads, once a week; the round budget is checked before each files call, and the report waits for
the next round once it is over. **Who notices it stopped:** no Monday "Top clash files this week" line in
`delivery-lead.log`; a missing `clash_hotspots.py` logs "clash report skipped: ImportError" each Monday round.

`stuck_alert.py` (#2353) is run by the delivery lead each round (keep it and `stall_rules.py` next to `delivery_lead.py`): when nothing has merged for an hour while PRs are open it pushes the cause with counts once per stall, and it pushes "queue low" when fewer than 3 tickets can start while a slot sits free for 30 minutes. Details: `docs/office-runbook.d/037-office-stuck-alert.md`.

`heartbeat.py` (#1516) watches the watcher. The delivery lead writes `C:\gitea\www\office\heartbeat.json` at the
end of each run. The **other** laptop runs
`python heartbeat.py watch --url https://<this laptop's tailnet name>/office/heartbeat.json --name DILSHAN --env <its .env>`
from a scheduled task every 10 minutes, and pushes Dilshan when that file is over 30 minutes old or can't be
fetched three times in a row (about 20 minutes), or when nothing has merged for 45 minutes while PRs are open (#2353:
copy `heartbeat_merges.py` and `stall_rules.py` next to `heartbeat.py` on both laptops). Owner and failure modes: "Heartbeat watch" in
`docs/office-runbook.md`. It needs only Python, `ARVEX_NTFY_TOPIC` and a copy of `state_file.py` next to
`heartbeat.py` on that laptop (#1647: office state files are written through it, so a full disk can't zero them).
Open the URL in a browser on the other laptop before creating the task: if the office page is served on a port (such as `:8443`), the URL needs
it too, or the watcher only ever pushes "can't be reached".

`battery_guard.py` (#1655) pushes Dilshan when a laptop running the office goes on battery (again at 50% and 25%) and
drains the runners at 15%. The delivery lead runs it each round. On PRIVATE, copy `battery_guard.py` and
`battery_power.py` (its battery reading, #1779; without it the watch logs "battery guard skipped") next to
`heartbeat.py` and add `--self-name PRIVATE` to the watch task's command. PRIVATE only gets the pushes for now: at
15% it says pausing is needed and does not drain its runners (a follow-up to #1655).

`private_pause.py` (#1665) stops PRIVATE's runner taking new jobs while Dilshan uses PRIVATE (input in the last 5
minutes) or it has under 2 GB free, with the same gentle Ctrl+C as light mode (running jobs finish, nothing is
killed), and starts it again after 15 quiet minutes in a row with 2 GB free. Thresholds sit in
`private_pause_config.py`. When the activity reading is missing or older than 3 minutes (also while nobody is signed
in) PRIVATE runs 2 jobs at once, never 3.

A paused runner shows as offline in Gitea, so PRIVATE reports its pause (#1665 part 2): the RC keep-warm beat it
already posts to DILSHAN every minute (`scripts/rc_keepwarm.py`) carries `{"state", "reason", "since"}` from
`private_pause_state.json`, and ARVEX's phone server keeps it in `data\runner_pauses.json`. While that report says
paused or draining and is under 15 minutes old, the office alarm's "Runner offline", ARVEX's own office alert and the
runner guard's "offline:PRIVATE" leave PRIVATE out. No fresh report (PRIVATE really down, or nobody signed in so the
keep-warm doesn't run): they fire as before. Update ARVEX on DILSHAN first (the old beat route refuses a beat with
the extra field), then on PRIVATE; the keep-warm task (as Dilshan) must be able to read
`C:\gitea-runner\pause\private_pause_state.json` (users can read there by default). Install on PRIVATE:

1. Copy `private_pause.py`, `private_watchdog.py`, `private_pause_config.py`, `activity_probe.py`, `state_file.py`,
   `runner_windows.py`, `runner_change.py` and `runner_pause.py` to `C:\gitea-runner\pause\` (writable by administrators only: SYSTEM runs them).
2. Task "ARVEX activity probe": `pythonw C:\gitea-runner\pause\activity_probe.py`, as Dilshan, at logon, repeat every
   1 minute, "run only when the user is logged on". It writes `C:\ProgramData\ARVEX-office\activity.json` (idle seconds
   and a time only). Create that folder first, so no other account can plant a reading there: in an admin prompt,
   `mkdir C:\ProgramData\ARVEX-office`, then `icacls C:\ProgramData\ARVEX-office /inheritance:r /grant:r
   "<Dilshan's account>:(OI)(CI)M" SYSTEM:(OI)(CI)R Administrators:(OI)(CI)F` (one line).
3. Task "ARVEX private pause": `python C:\gitea-runner\pause\private_pause.py`, as SYSTEM, every 1 minute, "do not start
   a new instance". `python private_pause.py --status` prints `PRIVATE: running` or `PRIVATE: paused (in use) since
   11:55am`; each change is a line in `private_pause.log` next to it.
   This task also starts the runner after a reboot or a crash (#2358), so it must run before anyone signs in. Check
   in Task Scheduler on PRIVATE: "Run whether user is logged on or not" is set, and its trigger is a startup or daily
   trigger repeating every 1 minute, not "At log on". "ARVEX runner" keeps its at-logon trigger and also has "Run
   whether user is logged on or not" (otherwise a start before sign-in logs "could not start its task (watchdog)").
   If any of this is different, ask Dilshan before changing it in Task Scheduler.
4. Check live once: with a job running, move the mouse. Within 2 minutes the log says "asked to finish its jobs", the
   job ends normally and no new one starts. If the runner comes back within a minute after a drain (its task's
   restart-on-failure), the log says "runner came back while paused" and it is drained again: tell the
   solution-architect. Leave PRIVATE alone 15 minutes and the log says "runner started". To undo: disable both tasks and run `schtasks /Run /TN "ARVEX runner"`.
5. Confirm on the health page (`guards.html`): the "Runner pause (PRIVATE)" row says `PRIVATE: paused (in use) since
   11:55am` while you work on PRIVATE and `PRIVATE: running` after the 15 quiet minutes, and no "Runner offline" or
   "offline:PRIVATE" push comes. `PRIVATE: no pause report` means the beat carries none: check the keep-warm task.

A drain that hasn't ended after the
runner's own 2-hour shutdown timeout is logged as "drain did not take" and the next step starts from "running"; "runner came back while
paused" means its task's restart-on-failure brought it back (tell the solution-architect). Nothing writes the Docker
guard's state on PRIVATE, so the guard check before a start always passes there.

The watchdog (`private_watchdog.py`, #2358): when the pause wants jobs and no runner process is there (it died while
running, or the PC rebooted), the log says "runner was not running: started it (watchdog)". At most one start every 5
minutes; after 3 starts that didn't stay up it logs "watchdog gave up" once and tries every 30 minutes. A Docker or
battery guard pause, an in-use or low-memory pause and a drain all keep it from starting the runner. The runner
guard's `offline:PRIVATE` push ends with "Open the PRIVATE thread and type: restart the runner." That request means,
on PRIVATE: run `schtasks /Run /TN "ARVEX runner"`, then send back `python private_pause.py --status` and the last
lines of `private_pause.log`.

Fixed paths in the scripts that a new laptop must match:

- `C:\Users\dilsh\ARVEX\.env` (in `notify.py` and `scripts/gitea/backup-push.ps1`). With another Windows user name, put
  ARVEX there anyway or change that path in both files, or every push fails.
- `C:\gitea\work\ARVEX`: the clone the merge helper and `import_bundles.py` use, with a remote named `gitea`.
- `C:\gitea\work\delivery-lead` and `C:\gitea\work\wt-auto`: made by the scripts on first run.
- `C:\gitea\office-tools\resolve_merge.py`: settles README/CHANGELOG clashes for the merge helper. It is **not in
  the repo yet**; copy it from the old PC. Without it every such clash is logged as "needs the builder".
- `C:\gitea\office-tools\HANDOFF.md`: only named in `C:\gitea\office-state.md`; nothing breaks without it.
- `C:\gitea\dashboard\refresh.ps1`: used by `merge_watch.py` only, which stays off.

## New laptop, step by step

1. Install Gitea and the runners: `scripts/gitea/RUN-ME-AS-ADMIN.bat`, then `scripts/gitea/join-runner.ps1`.
2. Clone ARVEX to `C:\gitea\work\ARVEX` with
   `git clone http://127.0.0.1:3000/arvex/ARVEX.git C:\gitea\work\ARVEX --origin gitea`, and copy this folder to
   `C:\gitea\office-tools` (plus `resolve_merge.py`, see above). Clone ARVEX for the face to `C:\Users\dilsh\ARVEX`.
3. Put the secrets above in place. Ask Dilshan for each; never paste them into a chat or the repo.
4. In Task Scheduler, create the delivery lead, merge helper and ask reminder tasks from the table, running as
   Dilshan, "only when logged on", starting in `C:\gitea\office-tools`. The delivery lead and ask reminder are
   "repeat every N minutes"; the merge helper starts at logon. Do **not** create the merge watch task, or create it
   disabled. Copy `scripts/gitea/backup.ps1`, `backup-push.ps1` and the four `backup_*.py` to `C:\gitea\` and create
   its task as SYSTEM at 2am.
5. Check each:
   - delivery lead: `C:\gitea\log\delivery-lead.log` gets a line every 10 minutes;
   - merge helper: `C:\gitea\office-tools\live_plan.json` is rewritten every minute;
   - pushes: `python notify.py "test"` arrives on the phone;
   - backup: run the backup task once by hand and check `C:\gitea\backups\last-ok.txt`.

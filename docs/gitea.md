# ARVEX code server (Gitea)

While the GitHub account is suspended, ARVEX lives on a small Gitea server on one of Dilshan's laptops.
Only that laptop and devices on Dilshan's Tailscale network can open it.

- Address: the host laptop's Tailscale name, `https://<laptop>.<tailnet>.ts.net` (`tailscale status` on the host shows it; phone: Tailscale on, then open the link). The real name is private: it stays out of this repo, in `C:\gitea\custom\conf\app.ini` on the host and in each runner's `C:\gitea-runner\.runner`.
- Repository: `arvex/ARVEX`. Sign in with the admin account made in step 2 of "Set up a new host".
- Everything lives in `C:\gitea`. Secrets (the office robot's token, the Google Drive link) are in `C:\gitea\secrets`, never in the repo.

## What runs

| Part | How it starts | Notes |
| --- | --- | --- |
| Gitea (service `gitea`) | With Windows | Listens on 127.0.0.1:3000; `tailscale serve` puts it on the tailnet (not the internet) |
| Test runner (task `ARVEX runner`, in `C:\gitea-runner`) | 2 minutes after Windows starts | Runs jobs in Docker Desktop. `-Capacity` sets how many at once (3 on DILSHAN) |
| Backup (task `ARVEX Gitea backup`) | Every night at 2am | First waits (30 min at most) until no runner has a job running and holds this PC's runner tasks, so no job fails (#1455). Then Gitea stops while the dump runs: about 10 minutes on 7 Nov 2026, and each night's real times are in `C:\gitea\backups\last-window.json`. Gitea starts again, then the runners. A Gitea dump, a git bundle of every repo, and ARVEX's `.env`, `data\`, `C:\gitea\secrets`, the office tools and Claude Code's memory, encrypted with age (#1030). 14 good nights kept in `C:\gitea\backups` and, encrypted only, in Google Drive `ARVEX-backups` |

Only `*.age` files go to Google Drive. The 2am job has just the public key; opening a backup needs Dilshan's backup
password (password manager or paper only). Set it up once with `scripts\gitea\backup-setup.ps1`; until then every
night is FAILED and nothing is uploaded. Restore and the monthly drill: [RESTORE.md](RESTORE.md).

## Set up a new host

1. `scripts\gitea\install-gitea.ps1` (it reads this laptop's Tailscale name from `tailscale status`; pass `-HostName <laptop>.<tailnet>.ts.net` to set it by hand)
2. Double-click `C:\gitea\setup\RUN-ME-AS-ADMIN.bat`, type your email and choose a password.
3. Add the host as a runner (next section).
4. `scripts\gitea\backup-setup.ps1` from the ARVEX folder: choose the backup password for the encrypted nightly backup.

## Add a laptop as a runner

Any laptop on the tailnet with Docker Desktop can take test jobs:

1. In Gitea: Site administration, Actions, Runners, Create new runner. Copy the token.
2. On the laptop, PowerShell as administrator:
   `scripts\gitea\join-runner.ps1 -Server https://<host>.<tailnet>.ts.net -Name PRIVATE -Capacity 2`
   and paste the token. It looks up the host's Tailscale IP itself (`tailscale ip -4 <host>`); pass `-ServerIp` to set it by hand.

Each runner keeps pip downloads (`cache` folder), the runner image (no re-pull) and the Python versions that
`setup-python` downloads (Docker volume `arvex-toolcache`) between jobs, so a test job starts in seconds instead
of downloading them again (#990). To apply this to a runner joined earlier, run `join-runner.ps1` again.

DILSHAN's first runner was set up by hand in `C:\gitea\runner`. After `join-runner.ps1` runs there, delete the old
offline runner in Gitea (Site administration, Actions, Runners) and the `C:\gitea\runner` folder.

## Stopping Docker on DILSHAN (cleanup, compact, update)

Pause the runners first, or every job they take fails in seconds and leaves red checks (11 Nov, #1533):

```bash
python C:\gitea\office-tools\docker_guard.py pause
```

It waits up to 20 minutes for running jobs to finish, then stops the `ARVEX runner 2` and `ARVEX runner 3` tasks
and disables them, so no logon, wake or helper starts them again (#1687); the tasks also start through
`runner_start.py`, which does nothing while the pause is on. Jobs wait in Gitea's queue instead of failing. When Docker works again:

```bash
python C:\gitea\office-tools\docker_guard.py resume
```

This starts the runners and re-runs the check jobs that failed, never release or merge runs. A forgotten planned
pause ends by itself (#1650): at 60 minutes the office pushes once, whether or not Docker works, and at 2 hours it
starts Docker if needed and the runners, and pushes. While C: has under 15 GB free it pushes once and keeps the pause.

To compact Docker's disk, run `python C:\gitea\office-tools\shrink.py` instead of doing these steps by hand. It
starts `restore_after_shrink.py` detached first, then pauses, stops Docker and WSL, and runs diskpart (a UAC prompt).
Whatever happens (a hung Docker, a declined prompt, the session ending), Docker, the runners and the pause are
restored with one push: as soon as the shrink and diskpart have ended, and never more than 25 minutes after the
shrink ends. Docker is never started while diskpart may still be compacting its disk.

Once the Delivery Lead round calls the guard (#1523), it also handles a Docker that stops without a pause: when
Docker has refused for 5 minutes (two rounds) it stops the runners and pushes once, and it starts them again when
Docker works. A slow Docker that still answers never pauses the office (#1541). `resume` needs `import_bundles.py`,
which is only in `C:\gitea\office-tools`.

## Move the server to another laptop (for example PRIVATE)

1. On the old host, stop the `gitea` service and copy the whole `C:\gitea` folder to the new laptop.
2. On the new laptop change `DOMAIN` and `ROOT_URL` in `C:\gitea\custom\conf\app.ini` to its Tailscale name,
   run `tailscale serve --bg --https=443 http://127.0.0.1:3000`, then step 2 of "Set up a new host".
3. On every runner laptop, run `join-runner.ps1` again with the new `-Server` and `-ServerIp`. It sees the address
   changed and registers again (it asks for a new token).

## Office roles on Gitea

`anthropics/claude-code-action` only works with GitHub, so on Gitea the role action (`.github/actions/role`) runs each
role on the Claude Code CLI instead (`run-cli.sh`, version pinned in the action's "Install Claude Code" step). It picks
this path when `github.server_url` is not `https://github.com`; on GitHub nothing changes. The role's instructions,
model, allowed tools, turn limit, JSON result, API fallback and cost records (`office-cost-*`, `office-apicost-*`) are
the same on both. The roles' `gh` commands go to `scripts/gitea/gh` from the default branch.

- Secrets (repo Settings, Actions, Secrets): `CLAUDE_CODE_OAUTH_TOKEN`, and `ANTHROPIC_API_KEY` only if the paid
  fallback is wanted (`OFFICE_API_FALLBACK` = `on`).
- The CLI never loads a pull request's `.claude/settings.json` hooks or `.mcp.json` (`--setting-sources user
  --strict-mcp-config`).
- While the role runs, the job log shows one short line per step (#1367): each tool with its file or command, and the
  first line of each message, from `live_lines.py`. Tool results, file contents and env are never printed, token-like
  text shows as `***`, and each line starts with `| ` so it can't act as a workflow command. The raw stream file and the
  CLI's exit code don't depend on it: if it dies, `cat` drains the rest. To turn it off, put the run line in
  `run-cli.sh` back to `>"$raw"`.
- To go back: revert the commit that added this section; GitHub runs were never changed.

## Check the backup works

- `C:\gitea\backups\last-ok.txt` shows when the last good backup finished. If a night fails, `last-failed.txt` says why
  and the older copies are kept.
- `C:\gitea\log\backup-<date>.log` shows the wait and the hold, time-stamped: `waited <s>s for <N> jobs`,
  `runner stopped: <task>`, `gitea stopped`, `dump done`, `gitea started (healthy)`, `runner started: <task>`.
  `WAIT CAP` means jobs were still running after 30 minutes and Gitea stopped anyway; the hourly office self-check
  then names that night if any job failed (#1455).
- Google Drive (the ARVEX account), folder `ARVEX-backups`: one folder per night with `gitea-dump-<date>.zip.age`,
  `bundles-<date>.tar.age` and `arvex-private-<date>.tar.age`, plus `identity.age` (the password-locked key) and
  `restore-kit\` at the top. Prove it opens: `RESTORE-ARVEX.bat -Drill D:\drill` ([RESTORE.md](RESTORE.md)).

## The gh stand-in

The office workflows call the GitHub CLI `gh`, which would talk to github.com. `scripts/gitea/gh` is a small
stand-in (Python, no extra packages) that answers the same commands from Gitea's API. Its code is in
`scripts/gitea/ghlib/`, which `gh` loads from its own folder, so the two always travel together. Every workflow job
that calls `gh` starts with these two steps, which do nothing on GitHub. They take the stand-in from the default
branch (never a pull request's), copy it to `$RUNNER_TEMP` and put it first on PATH, and set `OFFICE_BOTS` (below):

```yaml
- if: github.server_url != 'https://github.com'
  uses: actions/checkout@...
  with: { ref: "${{ github.event.repository.default_branch }}", path: .office-gh, sparse-checkout: scripts, persist-credentials: false }
- if: github.server_url != 'https://github.com'
  run: bash .office-gh/scripts/gitea/use-gh.sh && rm -rf .office-gh
```

On GitHub the office posts as `github-actions[bot]`; on Gitea as Gitea's Actions user `gitea-actions` (and the
robot account `arvex-bot`). `scripts/office_bots.py` holds that list once. Scripts import it, and the workflows'
jq filters read it from `OFFICE_BOTS`; the Gitea names count only when the server is not github.com. `gh ...
--author app/github-actions` finds the same logins.

It reads `GITEA_URL` (or `GITHUB_SERVER_URL`, which Gitea Actions sets), the token from `GH_TOKEN` (or `GITEA_TOKEN`)
and the repository from `--repo` or `GITHUB_REPOSITORY`. `--jq`/`-q` uses the `jq` on PATH (the runner image has it).

What it covers: `issue` list/view/create/edit/comment/close/lock/pin, `pr` list/view/create/edit/comment/diff/
checks/merge/close, `label create`, `run` list/view/rerun, `workflow run`, `release` list/view/create/edit, and
`gh api` with GitHub paths mapped to Gitea's (check runs come from Actions jobs, issue events from the timeline,
branch rules from branch protections). `--json` gives GitHub's field names and UTC times.

What Gitea can't answer: GitHub Pages (answers 404, as GitHub does when Pages is off), deployments and security
alerts (empty lists), GraphQL (no data), a scheduled auto-merge (`autoMergeRequest` is always null) and why an
issue was closed (every closed issue reads as completed). Each logs one line on stderr.

Try it by hand (read-only): `GITEA_URL=http://127.0.0.1:3000 GH_TOKEN=... python scripts/gitea/gh issue list
--repo arvex/ARVEX --limit 3`. To roll back, drop the PATH step and the real `gh` is used again.

## Turning the office on

Secret `OFFICE_DISPATCH_TOKEN` (the office bot's token, with repository write and actions): the office manager needs it to start developers, because Gitea's own job token may not start workflows (#924). It is used only for runs on the default branch.

All workflows except `ci.yml` start disabled on Gitea. Turn them on one at a time, in this order, and run each
one's smoke test before the next. To turn one on: the repo's **Actions** tab, pick the workflow, **Enable
workflow**. To roll back: **Disable workflow** (nothing else changes). Use one test ticket for the whole list, for
example "Test: add one line to docs/gitea.md saying the office is on" (small, docs only, safe to merge).

Before you start: the secret `CLAUDE_CODE_OAUTH_TOKEN`, and the variables `CI_OS`, `CI_PR_PYTHON` and
`OFFICE_HOST_SELF_HOSTED=1`, and `OFFICE_OWNER=<your Gitea login>` (the repo belongs to the `arvex` org, so without it no check recognises you as the owner and your labels and Run presses are skipped). Leave `OFFICE_AUTOPILOT` off until step 7, so only your own clicks start Claude runs.
`CI_PR_PYTHON` (#2177) is the Python versions a pull request's tests run on, the office's dispatched runs too; unset it is `["3.12"]`. Neither runs the tests: they run a smoke check (lint, compile, test modules import). A push to main starts no CI run (#2372). The full suite runs on main every 12 hours, at 12:30am and 12:30pm Melbourne, on 3.10, 3.11 and 3.12 (#2290), and a manual dispatch on main runs it too; a failed scheduled run files a high-priority ticket.
`CI_SHARDS` is optional: CI splits the tests by file into the parts it lists, each its own job (#2088). Unset is `["1/2", "2/2"]`; `["1/3", "2/3", "3/3"]` makes each job shorter on a busy office, `["1/1"]` runs it all in one job.
`OFFICE_RUNNER_LABELS` is optional: leave it unset while the runners are Linux only. When a macOS runner joins, set it to every label the runners have, comma separated (`ubuntu-latest,ubuntu-24.04,ubuntu-22.04,macos-latest`), so iPhone jobs go there and the manager counts them.
Every run's log should show "gh is the Gitea stand-in from the default branch" near the top of each job.

| # | Turn on | Smoke test on the test ticket |
| --- | --- | --- |
| 1 | `labels.yml` (Office labels) | Run it. The Labels page lists `office`, `office-queue`, `ready-to-merge` and one `role: <name>` per role. |
| 2 | `office-triage.yml` (Office triage) | Run it. The delivery lead's run ends green and touches the test ticket at most with a label or one comment. |
| 3 | `office.yml` (Office pipeline) and `office-review.yml` (the desk it calls) | Add the `office` label to the test ticket. The product manager posts a spec, then a PR from `office/issue-<n>` opens and the review desk starts inside the same run. |
| 4 | Review desk starts: `office-review-pr.yml`, `pr-review.yml`, `role-labels.yml`, `office-ci.yml` | Once the test PR has a verdict, run **Office review PR** with its number again: the `scope` job logs "this commit already has a verdict" and no reviewer runs. Then add `role: code-reviewer` to the PR: the run logs "already reviewed this commit" and no Claude run starts. |
| 5 | `approval-gate.yml` (Approval gate), then protect `main` | Run it. The test PR's head commit gets an "Approval gate" status that matches the verdict. Then in Settings, Branches, protect `main` with "Approval gate" as a required status check (`office-automerge` refuses to merge without it). |
| 6 | `office-automerge.yml` and `conflict-check.yml`, variable `OFFICE_AUTOMERGE=true` | Once the test PR is approved and CI is green, run Office auto-merge. The log says "merging it now" and the PR is merged by the office's bot with "Merged by the office" in the commit body. |
| 7 | `office-manager.yml`, `office-revise.yml`, `office-conflicts.yml`, then `OFFICE_AUTOPILOT=true` | Run Office manager with "dry run" ticked: it prints the slots and ready tickets and starts nothing. Then add `office-queue` to a second test ticket and run it for real: an Office pipeline run starts for it. |
| 8 | `office-coo.yml` (Office COO) | Run it. One report comment appears on the "Office ops" issue (opened if missing). |
| 9 | `office-ideas.yml` (Office ideas) | Run it. At most 5 new "Idea: ..." tickets with the `idea` label, each locked and opened by the office's bot. |
| 10 | `office-lessons.yml` (Office lessons) | Run it. Either "Fewer than 2 sent-back PRs this week" or one PR that changes only section 5 of the handbook. |
| 11 | `office-outside-watch.yml` | Run it with "dry run" ticked. It lists outside items (or none) and posts nothing; the office's own comments are not listed. |
| 12 | `office-speed-alarm.yml` | Run it with "dry run" ticked. It says "Our own server (OFFICE_HOST_SELF_HOSTED=1): no speed alarm". |

Leave these off on Gitea: `office-dashboard.yml` (no Pages here; `C:\gitea\dashboard\refresh.ps1` serves the
dashboard on the PC, and the workflow skips itself on Gitea anyway), `claude.yml` (needs GitHub's own Claude action),
`security.yml` and `office-security-alerts.yml` (GitHub code scanning), and the release workflows (`release.yml`,
`office-release.yml`, `publish-release.yml`) until you decide to publish releases from Gitea.

### How the office saves Claude usage here

Dilshan's usage rules come first on Gitea. They are built into the workflows, not left to the roles:

- **One review desk per PR.** Every job that calls the desk queues on `review-desk-<PR>`, and "Role on label" queues
  per label and PR, so label churn or a second start waits instead of running alongside. Nothing is cancelled
  mid-run: a cancelled review throws away what it already spent.
- **One review per commit.** The desk doesn't start on a commit the approver already gave a verdict on, and a reviewer
  that already reviewed a commit isn't run again (its Must fix is read back from its comment). To have the approver
  look again, add `role: approver`; for a new review, push a change.
- **Re-reviews read only the new commits.** A reviewer that reviewed an earlier commit gets that commit's SHA in its
  task and is told to read `git diff <last reviewed> <head>` and check its open Must fix items.
- **Reviewers never run the tests.** CI runs ruff and pytest on every commit; on Gitea reviewers have no pytest or
  ruff tool, nothing is installed for them, and their task says to read `gh pr checks`.
- Gitea writes commit statuses for push and pull_request runs only, not for `workflow_dispatch` runs (#1246). CI started
  by `office-ci.yml` therefore shows nothing on the PR page; the stand-in's `gh pr checks` and `statusCheckRollup` add
  it from the run's jobs, as `CI / test (…) (workflow_dispatch)`.
- **No waiting on CI.** There is one runner slot, so a job that waits for CI holds the slot CI needs. The approver
  reads CI once; if CI hasn't finished it gives no verdict and runs no Claude, and the health check starts the desk
  again later (only the approver runs then). A second runner slot, when RAM allows, makes this faster.
- Role models are unchanged: every role stays on the top model (Dilshan's standing rule, PR #992).

### ARVEX HQ (`/hq/`): two steps on the PC

HQ is the static page in `dashboard/hq/`, built from the frozen v13 design (`prototype-v13.html`) plus the CARDS
ring (`prototype-cards-ring.html`). Apart from the JOBS tab (below), it reads only `/office/data.json`, `/office/history.json` and
`/office/hq-extra.json` and the feed files below, so it needs no new port and no Claude usage. `hq-extra.json` feeds the INBOX (open tickets
labelled `waiting-on-dilshan`, grouped by an `inbox: <GROUP>` first line) and the EARNINGS, VIDEOS, CALENDAR, REPORTS
and ACCOUNTS cards; without it those parts keep their EXAMPLE DATA. Deep links: `/hq/#inbox`, `#map`, `#live`, `#work` (TICKETS), `#cards` and the other tab names.
The office can't do these two steps, so Dilshan or the approver does them once:

1. In `C:\gitea\dashboard\refresh.ps1`, after the data is built, copy the page next to `/office/`, without the two
   prototype pages (they are design sources, not part of HQ):
   ```powershell
   Copy-Item "$repo\dashboard\hq\*" "C:\gitea\www\hq\" -Recurse -Exclude prototype-*.html -Force
   ```
   Once, delete the old `face.js` and `prototype-*.html` from `C:\gitea\www\hq`: the page doesn't use them.
   Then, with the same Gitea environment `office_dashboard.py` uses, write the INBOX and CARDS extras next to
   `data.json` (a plain script, no Claude calls; `--shorts-dir` is optional and only counts uploads, the VIDEOS card
   says "stats not connected" without it):
   ```powershell
   & $Py "$Repo\scripts\hq_data.py" --out "$Site\hq-extra.json" --shorts-dir "C:\Users\dilsh\ARVEX\data\youtube\shorts"
   ```
   Set `OFFICE_OWNER` (your Gitea login) in that environment too: the INBOX's ANSWERED list (#1484) uses it to
   spot your own replies. Without it only the coordinator's `Dilshan:` quotes are seen.
2. Add the path `/hq` to the same `tailscale serve` mapping `/office` uses, pointing at `127.0.0.1:8770` (never
   `funnel`). Then put `https://<pc>.<tailnet>.ts.net/hq/` in `ARVEX_HQ_URL` in `.env`.

Rollback: remove the `/hq` serve path and delete `C:\gitea\www\hq`; `/office/` is untouched.

### "What ARVEX can do" page (`/office/abilities.html`, #2165): one step on the PC

The dashboard menu links to `abilities.html`, which draws `abilities.json` built from the README's
`## What ARVEX can do` groups (a plain script, no Claude calls, no network). Pages builds it in `office-dashboard.yml`;
on Gitea, Dilshan or the approver adds these two lines to `C:\gitea\dashboard\refresh.ps1` once, after `data.json`
is built. Until then the link shows "The list isn't here yet". A failure only prints a warning, so the rest of the
refresh still publishes:
```powershell
Copy-Item "$Repo\dashboard\abilities.html" "$Site\" -Force
& $Py "$Repo\scripts\abilities_page.py" --out "$Site\abilities.json"; if ($LASTEXITCODE) { Write-Warning "abilities page not built" }
```
Rollback: delete those two lines and `abilities.html`/`abilities.json` from `$Site`.

### Bug watch: WATCH tab and standalone page

HQ's WATCH tab and `/hq/bug-watch-full.html` are one dashboard: both call `dashboard/hq/hq-watch.js` (built from `hq-watch-base.js`,
`hq-watch-sections.js` and `hq-watch-charts.js`), use `hq-watch.css`, and read `events.json`, `tickets.json` and `data.json`.
Add a section in `hq-watch-sections.js` only; `tests/test_hq_watch.py` fails if the
two pages differ. The `Copy-Item` above brings all of it to `/hq/`. After that, retire the hand-made `/office/bugs/` page once,
by replacing `C:\gitea\www\office\bugs\index.html` with a redirect to `../../hq/bug-watch-full.html`. Keep the JSON files there.

- **Client impact.** No Claude usage, no new port or service, no database. The page reads 3 small files once a minute, as WATCH
  already did. A full redraw took about 7 ms in the browser on this PC, and the once-a-second tick about 0.3 ms.

### Bug watch on PRIVATE (#1905)

PRIVATE pushes its feed to the office server; the office server never calls out. Outbound only, over the tailnet.

1. On the office PC, in the environment `serve.py` runs in: set `OFFICE_TAILSCALE_LOGIN` to your Tailscale login. In
   `serve.py`, next to the `hq_jobs.respond()` hook, route `POST /hq/api/feed/private` to
   `hq_feed_ingest.ingest(path, headers, body)` (read at most 256 KiB + 1 byte of the body; send back the status and JSON
   it returns). It writes `C:\gitea\www\office\bugs\events-private.json`.
2. Check `tailscale serve status` shows `/hq` as "tailnet only" (never `funnel`). **Confirm once** that the
   `Tailscale-User-Login` header arrives (push a test feed; a 403 means it does not). If it doesn't, use a Tailscale ACL
   instead (a setting you change by hand).
3. On PRIVATE, in `.env`: `ARVEX_WATCH_PUSH_URL=https://<office>.<tailnet>.ts.net/hq/api/feed/private`. ARVEX starts the
   feed with itself (as host `private`, `data/watch/events.json`) and pushes once a minute; Tailscale down: the file stays
   and the next round retries.
4. `auto_bug_tickets.py` reads `events-private.json` next to `events.json`. PRIVATE tickets are titled `Bug: [PRIVATE] …`
   and say `Laptop: PRIVATE`; DILSHAN's keep their title and say `Laptop: DILSHAN`. A PRIVATE feed older than 3 minutes
   or missing is "no data": no ticket. The ticket run must happen at least every 5 minutes for the 10-minute goal.

What travels: laptop name, beat, CPU/RAM numbers, counts, and per problem its time, level, logger and the code's own
first words, kept only when every word is on a fixed list of failure words (`bug_watch_privacy.py`, applied on PRIVATE
and again on the server). Never what was said or answered.
Only PRIVATE pushes: with host `dilshan` the push URL is ignored, so setting it on the office PC does nothing. The
`serve.py` hook must never trust `Content-Length` and must keep port 8770 on 127.0.0.1 (the header is only trusted
when the request came through `tailscale serve`).
Rollback: blank `ARVEX_WATCH_PUSH_URL` on PRIVATE and delete `events-private.json`.

### HQ JOBS tab (`/hq/#jobs`): live jobs and logs

The JOBS tab is the one part of HQ that isn't a static file. Only while the tab is open (the job list every 4 seconds,
an open job's log every 2 seconds, #1367), the page asks `C:\gitea\dashboard\serve.py` for two read-only replies, answered by `scripts/hq_jobs.py`:

| Path | What it gives | Where it reads |
| --- | --- | --- |
| `/hq/api/jobs` | Running and waiting jobs: ticket or PR, job, workflow, runner, minutes | `C:\gitea\data\gitea.db`, opened `mode=ro` |
| `/hq/api/jobs/<id>/log` | The last 200 lines of one job's log, token-like text hidden, and whether the job finished. `<id>` is digits only | Gitea's API on `127.0.0.1:3000` |

- **Safety.** The bot token is read on the PC and goes only to Gitea on loopback: no proxy, no redirects, never in a reply. A
  caller's `Host` must be exactly one of `ORIGINS` in `hq_jobs.py` (HQ's tailnet name, or `127.0.0.1:8770` and
  `localhost:8770`), and any other `Host` or `Origin`, or a cross-site fetch, gets 403. On a new PC, change `HQ_HOST` there.
  Redaction is a best effort on top of Gitea's own masking. It hides too much sooner than too little, so commit hashes also
  show as `[hidden]`, but a short secret with no label on the line can't be told from a word.
- **Never put `/hq` behind Funnel.** A log is the office's private working notes, and redaction can't promise to catch everything. Check with
  `tailscale serve status`: every line must say `tailnet only`.
- **`serve.py` is not in the repo.** It sends `/hq/api/` GETs to `respond()` in `C:\gitea\dashboard\repo\scripts\hq_jobs.py`,
  and loads that file again whenever it changes, so a merge goes live with the next hourly `refresh.ps1` and needs no
  restart. Until the file exists those paths answer 503 and the tab says it can't reach the jobs. To set up a new host:
  `do_GET` passes paths starting `/hq/api/` to `jobs_module().respond(self.path, self.headers)` and writes the status and
  JSON body it returns, with `Cache-Control: no-store`; any exception there becomes a 503, so the static site never notices.
- **Client impact.** No Claude usage and no new port or service. The job list is one indexed read of 3 to 20 ms, the log one
  local API call of about 30 ms plus about 25 ms of redaction, shared between open pages for 2 seconds (the list) and 1 second (a log).
  The log panel's Expand button shows it full-screen; Close or Esc goes back. Logs seen so far
  are at most 210 KB; the server keeps at most the last 4 MB of one.

Rollback: take the `do_GET` and `send_jobs_reply` methods out of `serve.py` and restart it. The rest of HQ doesn't use them.
To restart: `Stop-ScheduledTask 'ARVEX office web'` stops only the launcher, so also stop the `pythonw` process listening on
8770, then `Start-ScheduledTask`. It can take up to a minute to listen again, and all of `/hq`, `/office` and `/reports` are
down until it does.

### HQ feed writer: WATCH, VIDEOS and TREE (`scripts/bug_watch_feed.py`)

WATCH, VIDEOS and TREE read two files that a plain script (no Claude, no network) writes on the PC once a minute:

- `C:\gitea\www\office\bugs\events.json`: the bug watch feed, in the same shape the old `/office/bugs/` page reads
  (`beat`, `health`, `metrics`, `spend`, `events`). Memory comes from `arvex/hardware.py`, CPU and "is ARVEX running"
  from psutil, the rest from today's `logs/arvex.log`, `logs/crash.log` and `data/usage.jsonl`.
- `C:\gitea\www\office\videos.json`: per channel the uploads, posting slots and views (when a YouTube stats report
  exists), and the latest Short's pipeline steps. Steps nothing records yet show as "not tracked yet".

Run it from the ARVEX folder and keep it running (a Task Scheduler task "At log on", or a terminal):

```powershell
C:\Users\dilsh\ARVEX\.venv\Scripts\python.exe C:\Users\dilsh\ARVEX\scripts\bug_watch_feed.py --loop 60
```

Or run it once a minute from Task Scheduler without `--loop`. Options: `--out` (the events.json path), `--videos-out`,
`--no-videos`, `--root` (the ARVEX folder; default: the one the script is in), `--sample` (CPU seconds, default 1).
It only reads ARVEX's files and writes the two outputs atomically. If it stops, WATCH shows "Feed stopped at <time>"
after 5 minutes. An optional `credit.json` next to `events.json` (`{"balance_usd": 20.0, "as_of": "<ISO time>"}`)
fills CREDIT LEFT. SUMMARY needs nothing extra: it counts the tickets and runs in `/office/data.json`.

### WATCH live mic and echo chart (`/levels`, #923)

WATCH's LIVE MIC AND ECHO card reads a WebSocket on ARVEX itself, `ws://127.0.0.1:8765/levels` (`arvex/levels.py`).

- **What it carries.** About 20 frames a second of `{t, mic, echo, threshold, room, state}`: four RMS levels, the time
  and one of idle, listening, thinking or speaking. Never audio, words or transcripts. `mic` is 0 while the mic is muted.
  Messages sent to it are ignored. It does nothing at all while nobody watches, and a page that stops reading is dropped
  after 0.25 s, so it can't slow the mic. At most 4 watchers.
- **Loopback only.** ARVEX's `Host` check applies, and the `Origin` must be the face itself or HQ on this PC
  (`http://127.0.0.1:8770`, `http://localhost:8770`); anything else gets 403. On the tailnet HQ doesn't connect and
  says "Open HQ on this PC to see the live levels." A tailnet relay is a separate decision, not set up here.
- **Using it.** Open `http://127.0.0.1:8770/hq/#watch` on the PC with ARVEX running. When ARVEX isn't running the card
  says "ARVEX not running" and tries again every 5 s, only while WATCH is open and the page visible. If the browser console
  says the socket was blocked, `serve.py` sends a Content-Security-Policy: add `ws://127.0.0.1:8765 ws://localhost:8765`
  to its `connect-src`.

Rollback: revert the PR. Until then, closing WATCH closes the socket and ARVEX sends nothing.

### CARDS with real money, videos and reports (`cards.json`, #1183)

**HQ no longer reads `cards.json` (#1446).** The step below was never added to `refresh.ps1`, so the file never existed
and every HQ load logged a 404. EARNINGS, VIDEOS, CALENDAR, REPORTS and ACCOUNTS now come only from `hq-extra.json`
(`scripts/hq_data.py`). The notes below describe the old route, kept for reference.

EARNINGS, VIDEOS, CALENDAR, REPORTS and ACCOUNTS read `/office/cards.json`, built by `scripts/office_cards.py` from
local files only (no network, no Claude): `data/earnings/ledger.jsonl` (else `data/shop/sales.jsonl`),
`data/youtube/shorts/uploaded.jsonl` and `shorts-settings.json`, `dilshans-requests/daily-reports/` and
`docs/earning/platforms.json` (names and status only). Money totals are in it, so it is built on the PC, git-ignored,
never published to Pages and only served on the tailnet. One-time step by hand (the office can't edit the PC), in
`refresh.ps1` right after `data.json` is built:

```powershell
python "$repo\scripts\office_cards.py" --root "$repo" --out "C:\gitea\www\office\cards.json" --web "<gitea web address>"
```

A card whose file is missing or broken is left out and shows EXAMPLE DATA alone; with no `cards.json` (Pages) CARDS
looks as before. Rollback: delete that line and `cards.json`.

### What can only be checked live

Who the office's comments are by on this Gitea (`gitea-actions` is expected; `arvex-bot` is also accepted),
whether a run started with the workflow token can start another workflow (`gh workflow run`), how Gitea queues
two runs in the same concurrency group, and whether a reusable workflow (`uses: ./.github/workflows/...`) runs its
jobs one by one or as one task. Each smoke test above shows one of these.

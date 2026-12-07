# The automated office

The role agents in `.claude/agents/` also run on their own in GitHub Actions, like staff in an office. Each role does its part, leaves its work as a comment or a pull request, and hands over to the next. You stay the boss: nothing merges until you press **Merge**.

## How work flows

Open an issue describing what you want (for example "Make the face pulse with ARVEX's voice"), then add the **`office`** label.

```
issue + "office" label
  -> product-manager      writes the spec and acceptance criteria, picks who builds it
  -> solution-architect   design notes (only for new components, audio, Claude context, PC tools, privacy)
  -> designer             ui-designer for the face, or conversation-designer for voice and wording (only when needed)
  -> developer            backend, voice, AI or frontend developer builds it and opens a PR
  -> code-reviewer  \
  -> security-reviewer   > review the PR at the same time, each posts its own comment
  -> qa-tester      /
  -> developer            one fix round if anyone found a "Must fix"
  -> approver             final checklist and VERDICT, labels the PR ready-to-merge or changes-requested
  -> you                  read the verdict and merge
```

If the product manager finds the issue unclear, it asks its questions on the issue and stops. Answer them and add the `office` label again.

## Everything that runs, and when

| What | When it runs | Roles | Workflow |
| --- | --- | --- | --- |
| Triage | After each ideas run, and every 3 hours | delivery-lead | `office-triage.yml` |
| Office pipeline | You add the `office` label to an issue | product-manager, solution-architect, a designer, a developer, reviewers, approver | `office.yml` |
| PR review | You open a PR yourself (not a draft) | code-reviewer, security-reviewer, qa-tester, approver | `pr-review.yml` |
| Merge conflict check | A PR changes, or `main` moves | none, plain script, free | `conflict-check.yml` |
| Health check | Every manager run (every 15 minutes). Works out why each open PR hasn't merged and takes the free fixes itself; see "Health check" below | none, plain script, free | `office-manager.yml` (`scripts/office_health.py`) |
| Office self-check | Hourly, inside the office alarm's Windows scheduled task, so it runs on the PC and not on Actions. Pushes Dilshan once on ntfy when a workflow is off, a timer has stopped, a PR has no CI on its newest commit for 6 hours, a release is due and a day late, the merge helper has stopped, its log is quiet with green approved PRs waiting, or a runner has not been seen for 10 minutes, and once when it clears; see `docs/office-runbook.md` | none, plain script, free | `scripts/office_alarm.py` (`arvex/watch/self_checks.py`) |
| Office CI | After each office run and the auto-merge schedule. GitHub holds tests on PRs the office's bot opens until a person approves them, and pushes made with the office's token start no workflows, so this starts `ci.yml` on each same-repo PR that has no tests yet or only a cancelled run | none, plain script, free | `office-ci.yml` |
| Queue top-up | Hourly, inside the office alarm's Windows scheduled task. With under 10 tickets ready it adds `office-queue` to the oldest safe ones, at most 3 a run and 6 an hour, logged with their titles, and pushes once if under 3 are ready, nothing could be added and a slot is free for 2 hours (#1593), or if 3 runs in a row couldn't read Gitea (#1725); see `docs/office-runbook.md` | none, plain script, free | `scripts/office_alarm.py` (`scripts/office_queue_topup.py`) |
| Conflict fixer | After every manager run (and every 30 minutes) outside quiet hours, with the autopilot on. Every office PR that needs it, all at once (no fixed number of fixers). An office PR labeled `merge-conflict` gets one try per commit and `main` commit (so a new try each time `main` moves), at most six a day, approved PRs first. It first tries a plain `git merge` with no Claude run: `.gitattributes` keeps both sides of `.env.example` and `docs/CONFIGURATION.md`, and the merge is pushed if `ruff` and `pytest` pass. Only a real conflict goes to a developer, who resolves it, runs the checks and pushes. If the PR was approved before, the approval carries over when the PR's own change is the same; otherwise the approver looks at the new commit. Nothing is left for Dilshan: the health check flags a PR still stuck | backend-developer, approver | `office-conflicts.yml` |
| Revise | Every 30 minutes and after each manager run, outside quiet hours, with the autopilot on. Every office PR labeled `changes-requested` (and not `merge-conflict`) gets, all at once (no fixed number of fixers), a developer fix round, with the failing CI jobs' logs when CI is red. Then the PR leaves `changes-requested` and the whole review desk looks at the new commit in a run of its own (`office-review-pr.yml`), so the next fix round never waits for reviewers (#624). If the developer finds nothing left to fix (say, the only blocker was a merge conflict that has since been fixed), the approver looks at the current commit again. Only the office's and your comments steer the developer. One try per commit, at most three a day; a try that fails (for example, usage ran out) still counts, so that commit waits for a new push or for you | backend-developer, review desk | `office-revise.yml` |
| One role on request | You add a `role: <name>` label, e.g. `role: prototyper`. A reviewer asked again on a PR it already reviewed reads only the commits since its last `Reviewed: <sha>` (`.github/actions/review-since`), which saves usage | any role | `role-labels.yml` |
| Review desk on one PR | A fix round pushed, or the health check finds a PR whose newest commit has had no verdict for 45 minutes. One run per PR, many PRs at once; a changes-requested verdict starts the next fix round right away | code-reviewer, security-reviewer, qa-tester, approver | `office-review-pr.yml` |
| Ask anyone | You comment `@claude ...`, e.g. `@claude as conversation-designer, write five ways to say good morning` | any role | `claude.yml` |
| Release | The weekly release is due (Office release starts it within 15 minutes: Monday after 10am Melbourne on a clean nightly run, #2298), the COO's daily review decides a phase is finished, or you click Run on the Release workflow in the Actions tab | release-manager, technical-writer, then the review desk and approver | `release.yml` |
| Publish release | A merged release PR changes the version on `main` (also checked after the office's auto-merge and manager runs) | none, plain script, free | `publish-release.yml` |
| Labels | Once, when this lands on `main` | none | `labels.yml` |
| Approval gate | A PR changes, or a review workflow finishes | none, plain script, free | `approval-gate.yml` |
| Ideas | Hourly check with the autopilot on, and when the manager runs out of ready tickets: runs only when fewer than `OFFICE_IDEAS_LOW` (5) tickets are left, on GitHub and on Gitea alike; you clicking Run always runs | product-manager (thinking as the designers too) | `office-ideas.yml` |
| Lessons | Sundays 10:00 UTC (Sunday evening in Melbourne) with the autopilot on, or you click Run. Skips when fewer than 2 PRs were sent back that week | tech-lead, then the review desk | `office-lessons.yml` |
| Outside-activity watch | Every hour with the autopilot on, or you click Run. A plain script looks for new issues, PRs and comments from anyone but you and the office bots, and new stars and forks. Only when something new is due (at most one digest every 6 hours) does the marketing manager run once; see "Outside-activity watch" below | marketing-manager, only when there is something new | `office-outside-watch.yml` (`scripts/outside_activity.py`) |
| Speed alarm | Every hour, always on. Counts the office's own PRs, issues, bot comments and workflow runs; over a platform-safety threshold it pauses the office and posts one alert; see "Platform-safety limits" below | none, plain script, free | `office-speed-alarm.yml` (`scripts/platform_safety.py`) |
| Security alerts | Every hour and after each CodeQL run. Files one "Bug: Security alert: ..." ticket (labels `bug`, `security`) for each open code-scanning alert on `main`, and for each secret-scanning alert when the `SECURITY_ALERTS_TOKEN` secret (a token with read access to secret-scanning alerts) is set. The security reviewer owns these tickets. Never prints a secret's value | none, plain script, free | `office-security-alerts.yml` (`scripts/security_alerts.py`) |
| Security audit | Every second day (counted from 16 Nov 2026), 07:00 Melbourne (06:00 in winter), or you click Run. Runs the free scans and files a "Security audit <date>" ticket with the results; see "Security audit" below | none, plain script, free | `office-security-audit.yml` (`scripts/security_audit.py`) |
| CI | Every PR (a smoke check: lint, compile, imports, security guards), and the full suite on `main` every 12 hours (12:30am and 12:30pm Melbourne) or when you click **Run workflow** on `main`. A push to `main` starts no run (#2372) | none: `ruff check .` and `pytest` on Windows and Ubuntu; a failed test is re-run once by itself and the re-run shows as a warning (#989) | `ci.yml` |
| Live dashboard | Every 10 minutes, and when the page or its script changes on `main`. Publishes the office dashboard to GitHub Pages; see "Live dashboard" below | none, plain script, free | `office-dashboard.yml` (`scripts/office_dashboard.py`, `dashboard/index.html`) |

### What is automatic and what is on request

- **Automatic**: the review desk on every PR and the merge conflict check.
- **Automatic once you say go**: the whole office pipeline, started by the `office` label. It does not start on every new issue, because each run uses your Claude usage and some issues are just notes.
- **On request**: prototyper, devops-engineer, release-manager, technical-writer, and the designers outside the pipeline. Use a `role:` label or an `@claude` comment.
- **Never automatic**: anything on your own PC. Merging is automatic only with auto-merge on and the approver's APPROVE (see "Auto-merge"), and so is publishing a release (see "Releases").

## The approval gate

Rule: **no PR merges unless the approver role has approved it.**

The **Approval gate** status on each PR is:

- **pending** until the approver has posted a verdict on the PR's latest commit,
- **failure** if that verdict is CHANGES REQUESTED,
- **success** only for `VERDICT: APPROVE`.

A verdict counts only if its `Reviewed: <sha>` line names the PR's current head commit, so any push after an approval needs a fresh approval, and a review that started before a push can't approve the newer code. The `VERDICT: APPROVE` line must stand on its own line; quoting it inside other text doesn't count. To ask for one, add the `role: approver` label to the PR (remove it first if it's already there).

GitHub enforces the gate once **Approval gate** and the CI checks are required on `main`:

1. Open **Settings > Rules > Rulesets > New ruleset > New branch ruleset**.
2. Name it `main`, set **Enforcement status** to **Active**, and under **Target branches** choose **Include default branch**.
3. Tick **Require status checks to pass**, then add `Approval gate` and the CI checks `test (windows-latest, 3.12)` and `test (ubuntu-latest, 3.12)` with **Add checks**. For each one, set the source to **GitHub Actions**, so only a workflow, and not a person or another app, can set it. Don't require the 3.10 or 3.11 checks: a pull request runs only the versions in `CI_PR_PYTHON` (3.12 when unset, #2177), so it would wait for them forever.
4. Tick **Block force pushes**, then **Create**.

The gate runs from `main` (`pull_request_target`), so a PR can't change the gate to pass itself.

**What it trusts:** every role comments as `github-actions[bot]`, so the gate trusts any bot comment that starts with `### approver`. If text in an issue or PR tricked another role into writing a fake approver comment, the gate could be fooled. It stops honest mistakes and stale approvals. It is not a defence against prompt injection, so still read what you merge.

## Limits worth knowing

- GitHub Actions runs on a Linux server with no microphone, speakers or browser. The QA tester runs the automated checks and checks the code against the acceptance criteria, and lists what only you can check on the real PC (wake word, voice, the face on your screen).
- The roles never call the real Claude API from tests, and never get your `ANTHROPIC_API_KEY`. They only use the Claude Code token below.
- Only the repository owner can trigger the roles: `@claude` comments, `role:` labels and the `office` label from anyone else are ignored. The automatic PR review still runs on PRs opened from branches in this repo. Still read an issue from a stranger before you add `office`: the roles read the issue text.
- Every GitHub Action is pinned to an exact commit, so an upstream change cannot alter what runs. Update the pins on purpose when a new version is out.
- PRs from forks are not reviewed, because GitHub does not give fork PRs your secrets.
- A PR the office opens does not trigger the other workflows (a GitHub rule for bot-made PRs), which is why the pipeline runs its own reviews. The conflict check still covers it every time `main` moves.
- The office's token cannot change files in `.github/workflows`, so a ticket that needs that fails its office run and needs a Claude session or you.
- The automatic PR review skips PRs authored by `github-actions[bot]` or opened from an `office/` branch, because the office pipeline already reviews them. Human-authored PRs are still reviewed, whoever pushes to them.

## Auto-merge

So you don't have to press **Merge** on every PR, the office can merge approved PRs itself (`office-automerge.yml`). When a review finishes, and every 30 minutes, it turns on GitHub auto-merge (squash) for each open PR labeled `ready-to-merge` (the approver said APPROVE) that has no `changes-requested` or `merge-conflict` label. GitHub then merges the PR only when every required check on `main` passes. GitHub refuses to turn on auto-merge for a PR that can already be merged, for example when the Approval gate failed first and then went green. In that case the workflow merges it straight away, but only if the Approval gate passed on that exact commit. Before that, any PR still labeled `changes-requested` whose latest approver verdict on its current commit is APPROVE gets the label swapped for `ready-to-merge`, so a stale label never blocks an approved PR (#835).

It is off until you set it up, and it refuses to run unless `main` requires the **Approval gate** check, so nothing can merge without the approver's APPROVE on the PR's latest commit:

1. Merge the approval gate PR (#27) so the **Approval gate** check exists.
2. **Settings > General > Pull Requests**: tick **Allow auto-merge**.
3. **Settings > Rules > Rulesets**: add the `main` ruleset with **Approval gate** and the CI checks as required status checks (the steps are in "The approval gate" above).
4. **Settings > Secrets and variables > Actions > Variables**: add `OFFICE_AUTOMERGE` = `true`.

To stop it, delete the variable or set it to `false`. PRs that already have auto-merge on keep it until you click **Disable auto-merge** on them.

A merge GitHub makes for the office's own token doesn't start other workflows, so every 30 minutes the workflow also starts the merge conflict check, and the office manager when the autopilot is on, after any auto-merge. Such a merge also does not close the ticket its PR names, so the office manager closes any open ticket whose PR is merged before it plans.

## Cost

- **GitHub Actions**: free. The repo is public, and public repos get unlimited Actions minutes on standard runners.
- **Merge conflict check and labels**: free, no AI involved.
- **The AI roles**: need Claude Code, through either a **Claude Pro or Max subscription** (runs count against your normal usage limits, no extra bill) or an **Anthropic API key** (pay per use). One feature through the full pipeline is roughly 7 to 9 Claude runs, and each role has a turn limit to keep runs small.
- **Developers first**: developers get the most turns (80, and 60 for a fix round; at xhigh or max effort 90, the cap that many other roles reach too, see `OFFICE_EFFORT`) and review their own diff against the issue before opening a PR, because every problem they catch saves a whole review round.
- **Models** (#1217, Dilshan's rule): main features and hard work run on Opus; reviews, tests and everything else run on Sonnet. `.github/actions/role/office_model.py` holds the rules. A ticket with the `opus` label runs its spec, design, build and fix rounds on `OFFICE_STRONG_MODEL`, and so does its approver. **Reviewers (#1935)**: when the PR or a ticket it closes has `opus`, the code-reviewer, security-reviewer and qa-tester run on `OFFICE_STRONG_MODEL` too (the review workflow passes the PR as `ticket`); plain PRs stay on Sonnet, and a label that can't be read means Sonnet, never a guess. The manager adds `opus` to [P1] tickets, feature epics and HQ tickets, and anyone can add it by hand, to a ticket or a PR. The `model: fable` trial label (#1512) wins over `opus`: that ticket's spec, design, build and fix rounds run on `claude-fable-5-2` (`FABLE` in `office_model.py`), while its approver and reviewers keep their usual models. If a ticket a PR links to can't be read, the PR's own labels still count. The approver also stays on the strong model for risky paths and after a security Must fix (`scripts/approver_model.py` and `scripts/docs_only.py`, read from `main` so a PR can't pick its own approver). Everything else runs on `OFFICE_MODEL`, and conflict fixes and first fix rounds of ordinary tickets on `OFFICE_LIGHT_MODEL`. Unset, those two mean Sonnet and the strong one means Opus. **All-Opus window**: until Mon 9 Nov 2026, 8:00am AEDT every role runs on `claude-opus-5-5` at max effort, whatever the variables say; then the rules above come back by themselves. The date is `ALL_OPUS_UNTIL` at the top of `office_model.py`, the only place it is set. Each job's log says which model and effort it used. **Model guard (#1562)**: once a day the Delivery Lead (`scripts/office-pc/model_guard.py`) reads `OFFICE_MODEL` and pushes Dilshan once if it isn't `claude-sonnet-5-5` and no dated window covers today. It never changes the variable. Dated windows are listed in one place, `DATED_WINDOWS` in `model_guard.py` (the 6–9 Nov Opus window is there); add a line for a new window and remove it after. A PR that only changes plain notes under `docs/` skips the security review; if a fix round then adds other files, the approver does the security review itself.
- **The approver reads CI**: CI already runs ruff and pytest on every commit, so the approver doesn't install anything or run them again. It reads the `test (…)` checks on the commit it reviews (`.github/actions/ci-result`), and waits up to 15 minutes while they run. When a push made with the office's token started no CI, a small job of its own (`.github/actions/start-ci`) starts it first, so no Claude role ever holds a token that can start workflows. A failure, CI still running after the wait, or no CI at all blocks an APPROVE.
- **No approver run when the answer is known**: when a reviewer found a Must fix and no fix round pushed a change (or the fix round failed), or CI isn't green, the review desk posts a plain approver comment for that commit with `VERDICT: CHANGES REQUESTED` and the list of blockers, without a Claude run. The approval gate reads it like any other verdict. Claude's approver runs only when the reviewers passed, or a fix round pushed a new commit, and CI is green.
- **One approval per commit**: when the approver is asked again about a commit it already approved (the review desk and a `role: approver` label both asking, say), it doesn't run. The workflow re-applies `ready-to-merge` and the gate stays as it was (`scripts/approver_shortcut.py`, which reads verdicts the same way the gate does). The desk's approver and the label's approver share one queue per PR, so a request made while the other is running waits for its verdict first. A CHANGES REQUESTED is always looked at again when asked, and a new commit always gets a fresh look. To force a fresh look at an approved commit, push a commit. The queue holds one waiting request per PR: a third request while one runs and one waits replaces the waiting one, which then shows as cancelled (a verdict still comes from the run that goes ahead).
- **Approval kept over a main merge**: when an approved PR's new commits only merge `main` in (the conflict fixer, or the Update branch button followed by a `role: approver` label) and the PR's own change is byte for byte the approved one (same verbatim patch id of its diff from the merge base, whitespace included), the approval is re-posted for the new commit without a Claude run, once CI is green on it. A real conflict resolution, or any other commit, still gets a review.
- **Re-reviews read only what changed**: on a revise round or any later desk run, the code reviewer, security reviewer, QA tester and approver each find the commit they last reviewed (their `Reviewed:` line) and read only the diff since then, checking that their earlier Must fix items are resolved (`.github/actions/review-since`). A first review is unchanged, and the security reviewer still reviews in full when the new commits touch the office, PC tools, secrets, the server or audio.

Until a token is added, the PR review skips quietly and the other AI workflows fail with a message pointing here.

## Parallel work: the office manager

Before, the office built one ticket at a time, and only when you added the `office` label to it. The product manager wrote a spec for that one ticket and stopped: nothing ever read the whole board, checked which tickets were unblocked, or started several at once. That is why the manager never assigned work in parallel.

Now the **Office manager** workflow (`office-manager.yml`, a plain script in `scripts/office_manager.py`, no AI and no cost) does that:

1. It reads every open ticket you wrote. A ticket is **ready** when every issue or PR in its `**Depends on:**` and `Starts after` lines is closed.
2. It considers every ticket that has a milestone (or only the milestones listed in `OFFICE_MILESTONES`, if you set it) or is labeled `office-queue`, and skips epics, tickets with an open PR that closes them, and tickets labeled `needs-info` or `blocked`.
3. It fills every free **developer slot** (default 8) with the oldest ready tickets, `priority: high` first, and **at most one ticket per area at a time**, so parallel PRs don't edit the same files.
4. Each ticket it starts gets the `in-progress` label, a developer name (`dev: Ava`, `dev: Ben`, ...; see [Board](#board)) and its own office pipeline run, so 8 tickets means 8 developers and 8 review desks (code reviewer, security reviewer, QA tester, approver) working at the same time. iPhone tickets go to the `ios-developer` and are tested by the `mobile-qa-tester`, on a macOS runner when there is one. Our Gitea server has none, so both run on Linux there and say what they could not compile, until `OFFICE_RUNNER_LABELS` lists `macos-latest`. The manager holds new tickets once `OFFICE_MAX_WAITING_RUNS` runs wait for a runner, and skips (and names in its log) a queued run whose label no runner has.
5. If the developer pushed its branch but couldn't open the PR, the pipeline opens it; with no branch at all the run fails instead of sending reviewers an empty PR.
6. When a run ends, the ticket's slot is handed back: `in-review` when its PR is up, `needs-info` when the product manager asked questions, `office-failed` when it failed. A `needs-info` ticket isn't parked for good: while fewer than the ready target (40 unless `OFFICE_NEEDS_INFO_READY_TARGET` says otherwise) are ready, the hourly top-up sends it back to the product manager for a re-spec, and if the PM still has a question after that it moves to `waiting-on-dilshan` (see `OFFICE_NEEDS_INFO_SWEEP` below, #2373). A failed ticket is retried once (`office-retried`); after a second failure it waits for you. A ticket marked `in-progress` with no run behind it for 30 minutes is freed the same way.

It never stops on its own: when a phase's last tickets close, the tickets that wait on them become ready, so the office rolls straight into the next phase or milestone. Only the daily cap, the review backlog, the circuit breaker and the pause label slow it down.

### When it runs

| Trigger | Needs `OFFICE_AUTOPILOT` = `true`? |
| --- | --- |
| You press **Run workflow** on *Office manager* in the Actions tab (tick *Only show what would start* for a dry run) | No |
| You close a ticket or merge a PR that closes one | Yes |
| An office run finishes (refills its slot at once) | Yes |
| Every 15 minutes | Yes |

### Usage safety

Each started ticket is roughly 7 to 9 Claude runs, so 8 slots can use your Claude plan quickly. The manager protects it:

- **Full Max week (Dilshan, 28 Oct)**: the office workflows set the caps themselves, so the repo variables are not read: every cap is `0`, which turns it off: no dollar budget (`OFFICE_BUDGET_5H_USD`, `OFFICE_BUDGET_WEEK_USD`), no daily run cap (`OFFICE_DAILY_CAP`), no merge-first caps (`OFFICE_MAX_OPEN_PRS`, `OFFICE_MAX_TOTAL_PRS`) and no review backlog cap (`OFFICE_MAX_OPEN`) (#1008). Dilshan, 28 Oct: "don't set anything a limit unless I tell you". Work stops only at the real Max plan limit, through the circuit breaker, which with `OFFICE_PAUSE_HOURS` at `0.25` (also set in the manager workflow) tries one ticket every 15 minutes until usage is back. The usage watch (#994) warns Dilshan at 70% and 90% of the week. **Emergency stop**: add the `office-paused` label to any open issue (or `office-small` to slow down); no PR needed. To go back to the repo variables, put each of these workflow lines back to `${{ vars.<NAME> }}` (search the workflows for "28 Oct"). The settings below still describe each knob.
- **Daily cap**: at most `OFFICE_DAILY_CAP` office runs a day (default 40).
- **Weekly plan percent**: HQ and the office page show a plan percent only from a measured reading: a `plan-reading.json` file next to `data.json`, holding `{"percent": 45, "checked_at": "2026-11-06T16:54:00+11:00"}`. Without one, or if it is over a day old or from before this plan week, they say "not checked". A file that is there but ignored also puts a warning on the office page, so a broken writer shows. The dollars below are an estimate and never become a percent of the plan (#1411).
- **Spend budget**: GitHub can't read your Claude plan's usage percentage, so every role run records Claude Code's own cost estimate (an `office-cost-<cents>c-...` artifact, kept 8 days). The manager adds them up and starts nothing new once the last 5 hours reach 85% (`OFFICE_BUDGET_STOP`) of `OFFICE_BUDGET_5H_USD` (default $40), or the last 7 days reach 85% of `OFFICE_BUDGET_WEEK_USD` (default $400). It resumes by itself as older runs leave the window. The estimate is in API prices, not plan percent, so the defaults are a starting guess: the COO's daily report shows the spend, and what it was when a real usage limit hit, so you can tune them. A run cut off by a usage limit may record no cost, so the real spend near a limit can be a little higher than shown. If the costs can't be read, the manager starts nothing that hour.
- **Merge first**: no new tickets start while PRs that wait on a developer (`changes-requested` or `merge-conflict`) plus tickets in progress reach `OFFICE_MAX_OPEN_PRS` (default 6). A PR that only waits for reviewers or the merge doesn't count, so developers keep building while reviews run (#624). A second cap, `OFFICE_MAX_TOTAL_PRS` (default 12), counts every open PR, drafts and PRs not linked to a ticket too, so the pile can't grow without end. Review fixes, conflict fixes and merges carry on as normal. `0` turns either cap off.
- **Review backlog**: no new work while `OFFICE_MAX_OPEN` tickets (default 16) are in progress or waiting for review and merge. Merging frees slots.
- **Circuit breaker**: if 3 of the last 4 office runs failed (often a usage limit, a rate limit or an expired token), it stops starting work. Claude usage resets every few hours, so `OFFICE_PAUSE_HOURS` (default 5) after the last failure it starts one ticket to check. If that works, the office picks up again; if not, it waits another 5 hours. Runs that failed before a person lifted a pause don't count, so stopping runs during a pause doesn't look like a usage limit, and the log says when that happened.
- **Quiet hours**: Dilshan's Claude plan is for his job during work hours, so from `OFFICE_QUIET_HOURS` (default `Mon-Fri 09:00-17:00 Australia/Melbourne`) the manager starts nothing new (the ideas run still files tickets, which uses little usage). It starts at 9:00 so most running work is done by 10:00 (reviews of a ticket already running can carry on a while), and daylight saving is handled by the time zone. Running work is never cancelled, and the office picks up again by itself after 17:00 and at weekends. The manager checks the time on every run, so it doesn't depend on a timer firing. To keep working through one day's quiet hours, open an issue yourself that day with the `office-quiet-off` label (it only counts on the day you open it). Set `OFFICE_QUIET_HOURS` to `off` to turn quiet hours off. The window can't cross midnight; one that does counts as unreadable.
- **Running small**: an `office-small` label on any open issue caps the office at 2 developer slots (1 of them for bugs), to save weekly usage. Reviews and merges carry on as usual. Remove the label for full speed.
- **Pause switch**: add the `office-paused` label to any open issue and nothing new starts. Remove it to resume. Running work is never cancelled. When the COO added the label to the Office ops issue for a usage limit, the manager lifts it by itself after `OFFICE_PAUSE_HOURS` and starts one ticket to check. Any other pause stays until a person removes the label, also when the bot added it for you on another ticket (#1383), and no one-ticket check follows.

The manager runs every 15 minutes (it costs nothing), so the office resumes soon after usage resets, with no one needed. Set `OFFICE_PAUSE_HOURS` to `0.25` to try one ticket every 15 minutes after a usage limit: while usage is still out, Claude refuses the job at once, so the check uses none of your plan (once usage is back, that ticket runs as normal).

### Platform-safety limits

**Where they apply (Dilshan, 28 Oct):** on a code host we don't own (github.com, gitlab.com) every limit below is on. On our own server (Gitea on Dilshan's PC) nobody can suspend us, so the office runs at full speed: set the repo variable `OFFICE_HOST_SELF_HOSTED` to `1` there and the pace caps and the speed alarm turn off. It must be set on purpose; unset or anything else means calm, and on github.com (`GITHUB_SERVER_URL`) it is ignored, so the caps stay on even if it is set there by mistake. When the speed alarm can't count the office's activity (a `gh` error or a bad answer), it prints a warning naming the error type, sends one ntfy push when `NTFY_TOPIC` is set, and fails the run. The Claude usage warnings at 70% and 90% (usage watch) stay on everywhere, and a mirror push from our server to GitHub or GitLab goes in calm batches (`platform_safety.mirror_batches`, 10 branches an hour).

GitHub suspended the account in October 2026, probably for too much automation. So on 28 Oct Dilshan approved limits that keep the office at a calm, human pace. They live in `scripts/platform_safety.py` and **stay on even under "no limits"**: the other caps can be `0` (off), these can only be lowered (with a repo variable of the same name in capitals, for example `MERGED_PER_DAY=30`), never raised or turned off.

| Limit | Value | Where |
| --- | --- | --- |
| Merged PRs in any 24 hours | 45 | The manager starts no new ticket above it ("Calm pace" in its notes) |
| Open PRs at once | 12 | The manager's total-PR cap; `OFFICE_MAX_TOTAL_PRS` of `0` or more still means 12 |
| New office tickets in any 24 hours | 30 | The ideas run skips, and files fewer when close to it |
| Speed alarm | over 15 PRs in an hour, 60 issues, 150 bot comments or 400 Claude role runs in 24 hours | `office-speed-alarm.yml` |

- **No Claude run when there is nothing to do**: the hourly ideas check starts the product manager only when the backlog is low (or you press Run); triage, lessons, the outside watch and the COO already skip before calling the model.
- **The speed alarm** (hourly, plain script, always on) counts only what the office's bot did. Over a threshold, it adds `office-paused` and `speed-alarm` to the Office ops issue and posts one alert that mentions you, plus an ntfy push when `NTFY_TOPIC` is set. After an alert it waits 24 hours before it can pause again, so lifting the pause isn't undone an hour later. Free scheduled runs don't count toward it, only Claude role runs (one `office-cost` record each). The manager lifts the COO's usage pauses on its own, but never one with `speed-alarm`: look at what ran, then remove both labels.
- The limits and the alarm's decision are plain functions with no GitHub calls, so they work on GitLab too; only the counting and labelling speak to GitHub.

### Usage watch

With no dollar stop, the office runs until the real Max limit, so `office-usage-watch.yml` gives Dilshan a heads-up. Every hour a plain script (`scripts/usage_watch.py`, no AI, no cost) works out how much of the Max week is used, and at **70%** and again at **90%** posts a comment on the Office ops issue that mentions Dilshan (so GitHub notifies his phone), once each per plan week. It says the percent, when 100% will hit at the pace of the last 6 hours, and when the week resets (Monday 10:00), all in Melbourne time. With the `NTFY_TOPIC` secret set it also sends an ntfy push (use a long random topic: anyone who guesses it can read the pushes, which carry only the percent and times).

- **Where the percent comes from**: the plan's own weekly figure (the one `/usage` shows), read with the `CLAUDE_CODE_OAUTH_TOKEN` secret, which counts Dilshan's own sessions too. If the token can't read it, an estimate: the office's cost records since Monday 10:00 Melbourne against `OFFICE_PLAN_WEEK_USD` (default $2500, a guess of a full Max week at API prices). The comment says which one it used. The two are kept apart: each has its own readings for the forecast and its own sent warnings, and while the plan figure was read in the last 24 hours the estimate never warns (so one failed read can't send a false alarm). If the plan read stays broken for longer, the estimate warns again, skipping any level the plan already sent. With the plan figure, the reset time is the plan's own; with the estimate, Monday 10:00 Melbourne.
- A "Usage watch" comment on the same issue shows the latest figure and forecast, edited in place.
- **Week plan rules (#1169)**: `scripts/usage_plan.py` holds the plan (days run 10:00 to 10:00 Melbourne, running totals 13, 26, 39, 52, 65, 81, 99 that already include the weekday 2% day job; the line rises in a straight run over each real day, so a daylight saving day is 23 or 25 hours). The watch checks once at 10am and once at 9pm Melbourne (plain arithmetic, no Claude) and saves `plan_rules` (actual, line, drift, mode) in its state comment; the HQ USAGE tab shows it. Modes: more than 3% over means no ideas or research; more than 6% over means only HQ, stall alert, security and earning tickets start (reviews, merges and open PRs go on); more than 3% under means 2 extra developer slots and Fable overflow; exactly +3, +6 and -3 count as the milder mode. The figure is the plan's own (read within 24 hours) or Dilshan's newest reading in `dilshans-requests/usage/readings.json`, never the dollar estimate; with neither, or when the plan's week doesn't start Monday 10:00 Melbourne (2 hours' leeway), the mode is `off` and the rules do nothing. The rules stay `off` until the watch has `OFFICE_USAGE_RULES=on`. `scripts/usage_scope.py` tells the manager (and, later, workflows) what the mode allows, trusting only an office bot's comment.
  - **Owner (#1478)**: automation-engineer. **Gitea, GitHub or the plan endpoint down**: no fresh figure, or no state comment can be read, gives mode `off`, so nothing starts or stops because of the rules; the office runs as it would without them. **At 10 times the load**: still two checks a day of plain arithmetic, no Claude, so the cost stays flat; only the manager's one read of the state comment per run grows with the runs. **When the 10am/9pm check stops**: `usage_scope.py` treats a `plan_rules` older than 24 hours as `off`, so a dead check can only switch the rules off, never hold a stale mode. HQ's Plan rules card shows when the last check ran. Nothing alarms on a stopped check today: the automation-engineer looks at that card when on the usage-watch work, and Dilshan sees it on the HQ USAGE tab.
- **Fable guard**: `.github/actions/role/office_model.py` runs Fable (`claude-fable-5-1`) only for developer roles in an overflow run (`OVERFLOW=true` and `USAGE_MODE=boost`). Any other role given a Fable model, from any variable, fails the job with an error: the approver, security reviewer and merge roles never use it. The one exception is the `model: fable` trial (`claude-fable-5-2`): its spec, design, build and fix roles (`TRIAL_ROLES`) may run it, and every other role on that ticket keeps its usual model. Only the label can pick the trial model: set in a variable, it is refused like any other Fable.
- **Fable overflow wiring**: off until the repo variable `OFFICE_FABLE_OVERFLOW` is `on` (Dilshan's sign-off). In boost mode the manager labels the tickets it starts past the normal developer slots (at most the 2 boost slots) `fable-overflow`, and takes the label off a ticket that later starts in a normal slot. Slots held are counted as the plan counts them (tickets building with no PR yet), so a live run on a ticket whose PR is open never pushes a start into a boost slot. With the switch on, the developer job runs `scripts/usage_scope.py --overflow-for <issue>`: `overflow=true` only when the recorded mode is boost (from the office bot's comment, never the ticket) and the ticket has the label. The role action passes `OVERFLOW` and `USAGE_MODE` to `office_model.py`, which still allows Fable for developer roles only. The label is for one run: the `wrap-up` job takes it off, so a Run button or `office` label later can't bring Fable back.
  - **Owner (#1478)**: automation-engineer, with the answers of "Week plan rules" above. **Gitea down or hung**: each `gh` read gives up after 30 s and prints a `::warning::`; no answer is `overflow=false`, so the job builds on its usual model. **At 10 times the load**: still at most the 2 boost slots on Fable, and one label read per developer job. **When it stops**: the developer job's log shows the warning; Dilshan's after-switch-on check is that overflow tickets' developer logs name `claude-fable-5-1`.
- To slow the office down after a warning, add `office-small` to any open issue; to stop it, add `office-paused`.

### Security audit

Every second day `office-security-audit.yml` runs the same free scans as `security.yml`, with the same pinned versions: Gitleaks over every branch (values redacted, nothing in the log), pip-audit on both lock files and `requirements-own-voice.txt`, Bandit on `arvex` and `scripts`, plus a licence check from pip's own install report (the lock filtered by its markers for Windows, Python 3.12; `requirements-own-voice.txt` is not locked and is resolved on the Linux runner from wheels only, so if a package there has no wheel, that line shows error). It costs nothing: no Claude runs until the office picks the ticket up.

- **When**: the cron fires every morning at 07:00 Melbourne (06:00 in winter); a gate runs the scans only when the Melbourne date is an even number of days from 16 Nov 2026 (16, 18, 20 Nov and so on, straight over month and year ends), and an off-day ends green with "skipped: off-day" (Dilshan's "every 2 days", #1131 update of 21 Nov). A by-hand run always runs; tick **dry run** to only print the ticket.
- **The ticket**: `scripts/security_audit.py` (reports read in `security_audit_scans.py`, body built in `security_audit_ticket.py`) files "Security audit YYYY-MM-DD" (labels `feature`, `office-queue`) with the audit checklist, a result line per scan (pass, the number of findings, or error when the scan didn't finish), each scan's output in a collapsed block, the run link, where the report goes (`dilshans-requests/security/<date>-security-audit.md`) and "file one ticket per must-fix". If an audit ticket from the office or Dilshan is still open, the results go on it as a comment instead. A scan that didn't finish still files the ticket and turns the run red.
- **Must-fix**: any Gitleaks finding, a pip-audit finding that has a fix version, a Bandit HIGH, or a GPL/AGPL licence (LGPL is fine) in `requirements.lock` or `requirements-own-voice.txt`. The ticket marks them **MUST-FIX**, and one ntfy push goes to the `NTFY_TOPIC` topic with only the title and the link. No must-fix, no push. Packages with no licence named are listed to check by hand.
- **Least privilege**: the scans run in a read-only job with no secrets. Only the filing job, which runs nothing but the stdlib script on the reports, may write issues and reads `NTFY_TOPIC`. Of a Gitleaks finding only the rule, file, line and short commit are kept, even in the run's artifact.
- **Starting the work**: the office manager does not start tickets that the bot queued, so for now Dilshan starts the audit ticket by hand (removes and re-adds `office-queue`, or adds the `office` label). Letting the manager start it on its own loosens an office safety gate and waits for Dilshan's yes (#1131).
- **Owner and failure answers**: security-reviewer. Gitea or the network down: the scans or the filing fail, the run is red, and no ticket arrives that day; dispatch it by hand. At 10 times the load: still one run every second day and one ticket or comment; only the scans get slower (15-minute cap). Who notices: a failed run shows in the health "Failing" lines, and a schedule that stops firing shows as "Timer late" after 3 days with no run (the gate runs daily, so off-days count).

### Paid API fallback (off by default)

When the Max week runs out, the office can keep going on the Claude API, which costs real money, so it is **off** until Dilshan says he is happy to pay. When it is on, a role run whose final result is the Max plan's usage limit runs once more with the `ANTHROPIC_API_KEY` secret (`.github/actions/role`), with the first try's uncommitted edits dropped (same branch, `.office/` kept), told that the first try may already have pushed or posted. Any other failure, including running out of turns, never falls back.

- **No spending cap unless Dilshan sets one** (his rule, 28 Oct: no limits unless he asks). The repo variable `OFFICE_API_DAILY_USD` caps API spend per Melbourne day, and `OFFICE_API_RUN_USD` caps one run (enforced inside Claude Code with `--max-budget-usd`). Empty or `0` means no cap. API runs record their real cost as `office-apicost-*` artifacts, apart from the plan estimates, and the daily cap adds those up. With a daily cap, each paid run first reserves its budget (an `office-apireserve-*` artifact) and its real cost replaces the reservation when it ends, so runs still going count in full. Runs starting in the same few seconds can still miss each other, so with only a daily cap set each run gets at most a quarter of what's left. When a cap is used, runs fail as before and the breaker waits for the Max plan to reset.
- **Same turn limit as the Max run**: at xhigh or max effort that is up to two or three times the workflow's number, at most 90 (see `OFFICE_EFFORT`). Without `OFFICE_API_RUN_USD`, the turn limit is what stops a paid run that goes wrong.
- **Switched on by two things together**: the repo variable `OFFICE_API_FALLBACK` set to `on`, and the `ANTHROPIC_API_KEY` repo secret. Without both, workflows pass no key to the role action at all.
- **To switch it on**, Dilshan says in the project chat: "Turn on the office API fallback, I OK paying for it" and, if he wants a limit, "up to $N a day". Then, in [Settings > Secrets and variables > Actions](https://github.com/arvex-arvian/ARVEX/settings/secrets/actions), he adds the secret `ANTHROPIC_API_KEY` (a key from [console.anthropic.com](https://console.anthropic.com/settings/keys)) and, on the Variables tab, `OFFICE_API_FALLBACK` = `on` (plus `OFFICE_API_DAILY_USD` = N for a daily limit). To switch it off, delete the variable or set it to `off`. Optional, only if Dilshan wants a limit: create the key in its own Console workspace with a monthly spend limit, which Anthropic enforces whatever the office does.

### Health check

So nobody has to ask why the office is stuck, every manager run also runs `scripts/office_health.py` (plain script, no AI, no cost). For each open PR it works out why it hasn't merged:

- **Merge conflict**: the conflict fixer handles it; flagged so you can see it.
- **Approved, but the Approval gate is missing or red**: it starts `approval-gate.yml`, which re-reads the approver's verdict on every open PR.
- **Approved, the Approval gate and every other check green for over 30 minutes, not merged**: it starts `office-automerge.yml`. The auto-merge accepts a start from any office workflow now, and it still only merges what the required gate passed on the head. Failed checks are flagged instead.
- The gate is restarted only when it was set before the approver's verdict (or never), so a gate that already read the verdict isn't restarted every run.
- **Changes requested, no new push for over an hour**: flagged.
- **No approver verdict on the newest commit for over 45 minutes** (a merge conflict doesn't hold it back, #998): it starts the review desk on that PR (`office-review-pr.yml`), at most once in 2 hours per PR and never in quiet hours, over budget or while paused.

It also checks the office itself:

- **Timers**: GitHub often skips scheduled runs. When a scheduled office workflow's newest run is older than 3 times its interval, it starts it (`office-release.yml`, `office-ci.yml`, `office-automerge.yml`, `office-ideas.yml`), or flags it when a start from here would spend Claude usage outside the workflow's own checks (`office-triage.yml`, `office-coo.yml`).
- **Releases** (#991): the weekly release (#2298) has been due for over 9 hours, counted from Monday 10am Melbourne or the first clean nightly after it, and no healthy release PR or Release run is moving it. 9 hours because quiet hours hold a Monday release until 5pm. A red nightly or a week with no merges raises nothing. The line says why (a stuck release PR, a failed Release run, or none at all) and becomes a ticket after 3 checks, like the others.
- **Failing runs**: a workflow that failed its last 3 runs, or more than 25% of the office's runs failing in the last 6 hours.
- **Idle capacity**: free developer slots while ready tickets wait, the merge-first cap holding ready tickets back, or under 25% of the 5-hour budget used while work waits. The merge-first cap holding ready tickets is idle developers, not idle on purpose: it starts the fix rounds and the conflict fixer at once, and becomes a ticket if it lasts (#624). Quiet hours, the budget and a pause are idle on purpose and not flagged. The manager writes its plan to `OFFICE_PLAN_FILE` for this.

The result is kept in one **Ops health** comment on the Office ops issue, edited in place on every run (never a new comment each time), with how long each problem has been there. A problem still there after 3 checks in a row (about 45 minutes) becomes one `Bug: Office health: <problem>` ticket, searched first so it is never filed twice. The office doesn't build those on its own; they need a Claude session or the on-call manager. Merge conflicts and change requests are the fixers' normal work, so they never become tickets.

The same report (the "PR pile": open PRs, the oldest, and each stuck PR with its reason, then the office checks) is in the run's summary, and the COO copies it into the daily report. With *Only show what would start* ticked, it only reports.

8 slots is about what the free GitHub plan carries: a public repo runs at most 20 jobs at once, and each ticket can use 3 or 4 of them (its developer or review desk, plus CI on 6 runners per push). More slots would mostly queue and cause more merge conflicts.

GitHub Actions minutes are free here because the repo is public (including macOS runners for the iPhone app). If the repo ever goes private, Linux minutes count once, Windows twice and macOS ten times against the free allowance, so keep iPhone work and the slot count small.

### Settings (Settings > Secrets and variables > Actions > Variables)

| Variable | Default | What it does |
| --- | --- | --- |
| `OFFICE_AUTOPILOT` | off | `true` lets the manager run on its own |
| `OFFICE_AUTO_QUEUE` | on | `false` stops the hourly queue top-up (#1586). Unset or any other value leaves it on. With fewer than 10 tickets ready and the office not paused, the top-up adds `office-queue` to at most 3 safe tickets a run and 6 in any hour (counted from `data/office_topup.log`), oldest first, then `priority: high`. It skips tickets labelled `opus`, `needs-info`, `waiting-on-dilshan`, `blocked`, `on-hold`, `in-review` or `in-progress`, release tickets, and tickets older than 60 days with no design note, and only uses the milestones in `OFFICE_MILESTONES` / `OFFICE_BOT_QUEUE_MILESTONES`. Each one gets a `### office` comment saying so. Say "ARVEX, stop topping up the queue" to switch it off |
| `OFFICE_NEEDS_INFO_SWEEP` | on | `false` stops the needs-info sweep (#2373); `OFFICE_NEEDS_INFO_SWEEP=false` in the office alarm PC's `.env` (`config.d/`) does the same. Unset or any other value leaves it on. It runs inside the hourly top-up (so `OFFICE_AUTO_QUEUE=false`, autopilot off or the office paused stop it too) while fewer than `OFFICE_NEEDS_INFO_READY_TARGET` tickets are ready. Each run it takes at most `OFFICE_NEEDS_INFO_SWEEP_MAX` open `needs-info` tickets, and never more than the target is short by, `priority: high` first, then the oldest, skipping epics, tickets labelled `blocked`, `waiting-on-dilshan` or `on-hold`, tickets with an open PR, and any the top-up itself would never queue (outside the allowed milestones, an open dependency, its hold words). For each it adds `office-queue`, removes `needs-info` and posts one `### office` comment saying the ticket is back for a PM re-spec. A ticket it sent back once that has `needs-info` again gets `waiting-on-dilshan` instead (and loses `office-queue`), so it can't loop. A ticket whose newest `### product-manager` comment from the office says "nothing left to build" only waits for a live check: it keeps `needs-info`, is neither re-queued nor sent to you, takes no place in the run, and is named once in the run's note and once a day (this PC's day) as a `BUILT` line in the log ("ARVEX, how many tickets wait for a live check?"). A ticket whose comments can't be read is left out and named in the note; one run reads at most 3 × `OFFICE_NEEDS_INFO_SWEEP_MAX` comment lists, and the note says when it stopped there. Every move is written to `data/office_needs_info_sweep.log` first; "ARVEX, how many needs-info tickets moved today?" reads it. Say "ARVEX, stop clearing needs-info" to switch it off |
| `OFFICE_NEEDS_INFO_READY_TARGET` | 40 | The ready tickets the needs-info sweep fills up to (#2373): it runs while fewer than this many are ready, and one run never moves more than the gap. "ARVEX, set the ready target to 30" sets it. The office alarm PC's `.env` (`config.d/`) can set it too; this repo variable wins. Not a whole number from 1 to 500: 40 is used, and the top-up's run note says so. Each run writes "ready N of T" to `data/office_needs_info_sweep.log`, and "how many needs-info tickets moved today?" ends with "N ready of target T" |
| `OFFICE_NEEDS_INFO_SWEEP_MAX` | 10 | The most `needs-info` tickets one hourly sweep moves (#2373). The alarm PC's `.env` can set it too; this repo variable wins. Not a whole number from 1 to 25: 10 is used, and the run note says so |
| `OFFICE_SLOTS` | 8 | Tickets built at the same time. `0` means no fixed number: every ready ticket starts, within the budget and the caps. The manager workflow sets `0` (Dilshan, 27 Oct), so the repo variable is not read. A ticket whose PR is open (in review) holds no slot, so its developer takes the next ticket |
| (runner queue rule) | always on | Whatever `OFFICE_SLOTS` says, the manager starts no new ticket once `OFFICE_MAX_WAITING_RUNS` office runs have status `queued` (no runner has picked them up; a `waiting` run held by its concurrency group or an approval doesn't count), and notes "N office runs wait for a runner (oldest: ...); not starting more (limit 25)." Under the limit it starts tickets up to the limit and notes "new tickets still start", so a ticket can show `in-progress` while its run still queues (#1383). The voice answer "how's the office?" counts the same status. A runner capacity raise needs no setting change (#1153) |
| `OFFICE_FAST_RUNNER` | not set | The runner label for the jobs that finish a merge and the short steps `scope`, `start-ci` and `follow-up` (#1432), so they don't queue behind builds and reviews (#1328): every approver job (`office-review`, `office-conflicts`, the `recheck` in `office-revise`), the Approval gate and the auto-merge. Not set, they run on `ubuntu-latest`. Set it to `office-fast` only once a runner with that label is online: nothing else can run these jobs then, so merges stop while it is down. The label must point at the same Docker image as `ubuntu-latest` (`scripts/gitea/join-runner.ps1`) |
| `OFFICE_LIGHT_RUNNER` | not set | The runner label for two small jobs that run no PR code and install no packages (#2293): the merge conflict check (`conflict-check.yml`) and the labels sync (`labels.yml`). Not set, they run on `ubuntu-latest`. Set to `oracle-light`, they run on the free 1 GB Oracle runners. Delete the variable to move them back, no PR needed; do that too when those runners are down, because no alarm watches this label yet and the conflict check then waits. `tests/test_workflows.py` pins which jobs may use it: never one that checks out PR code or installs packages. The label must point at the same Docker image as `ubuntu-latest`, so register it on the Oracle hosts as `oracle-light:docker://docker.gitea.com/runner-images:ubuntu-latest` (the `ubuntu-latest` label in `scripts/gitea/join-runner.ps1`): both jobs need `node` for `actions/checkout` and `python3` for `scripts/gitea/use-gh.sh`, so on host mode or a slim image every "Merge conflict check" goes red at that step, which looks like a real conflict |
| `OFFICE_DAILY_CAP` | 40 | Office runs a day at most |
| `OFFICE_MAX_OPEN` | 16 | In progress plus waiting for review or merge |
| `OFFICE_MAX_OPEN_PRS` | 6 | Office PRs (`office/` branches) waiting on a developer (changes requested or a merge conflict) plus tickets in progress; at the limit, those PRs are fixed before new tickets start (0 = no limit) |
| `OFFICE_MAX_TOTAL_PRS` | 12 | Every open PR plus tickets in progress; at the limit, open PRs are merged before new tickets start (0 = no limit) |
| `OFFICE_MILESTONES` | every milestone | The one milestone list (#1593), comma-separated: the milestones the manager may build, and where an `office-queue` label added by the office bot (`OFFICE_QUEUE_BOT`, default `arvex-bot`) counts like yours; the top-up keeps them topped up. Empty: the manager looks at every milestone, the bot queues nothing. Only you change it |
| `OFFICE_BOT_QUEUE_MILESTONES` | none | A mirror of `OFFICE_MILESTONES` for the developer, role-label and bug watcher workflows only (the manager and the top-up no longer read it; the workflows need `OFFICE_QUEUE_BOT` set as a variable too). Keep it equal to `OFFICE_MILESTONES` until those are changed by hand. Anywhere else only your own label counts |
| `OFFICE_BUDGET_5H_USD` | 40 | Estimated Claude spend allowed per 5 hours (0 = no limit) |
| `OFFICE_BUDGET_WEEK_USD` | 400 | Estimated Claude spend allowed per 7 days (0 = no limit) |
| `OFFICE_BUDGET_STOP` | 0.85 | Share of a budget at which new work stops |
| `OFFICE_MODEL` | claude-sonnet-5-5 | Model for everything that isn't an `opus` ticket: developers, reviews, tests, ideas, docs, growth, content, managers, and the approver on ordinary PRs |
| `OFFICE_STRONG_MODEL` | claude-opus-5-5 | Model for `opus` tickets (spec, design, build, fix rounds), and the approver on their PRs, on risky PRs and after a security Must fix |
| `OFFICE_LIGHT_MODEL` | claude-sonnet-5-5 | Model for merge-conflict fixes and first fix rounds a workflow marks light |
| `OFFICE_EFFORT` | max until the all-Opus window ends, then Claude Code's own default | Effort for every role run: low, medium, high, xhigh or max. xhigh doubles and max triples a role's turn limit, up to 90 turns, on the API fallback too, and after the all-Opus window as well while this is xhigh or max. A workflow's own limit above 90 stays as it is, and one under 20 is not raised (the outside watch's 15 turns must end inside its 20-minute job). Each job's log prints its model, effort and turn limit |
| `OFFICE_QUIET_HOURS` | Mon-Fri 09:00-17:00 Australia/Melbourne | No new work in these local hours (`off` to turn off) |
| `OFFICE_PAUSE_HOURS` | 5 | Hours to wait after a usage pause before trying one ticket again |
| `OFFICE_MAX_WAITING_RUNS` | 25 | New tickets hold once this many office runs wait for a runner. Empty or a typo means 25, `0` means no limit |
| `OFFICE_IDEAS_LOW` | 5 | The hourly ideas run and the manager's ask only start the product manager when fewer tickets than this are left to build, on GitHub and on Gitea. You pressing Run always runs |
| `OFFICE_BUILD_IDEAS` | true | Build the office's own ideas without waiting for you |
| `OFFICE_BUILD_ROLE_TICKETS` | false | Build the bugs and features the roles file without waiting for you |
| `OFFICE_BUILD_ROLE_BUGS` | true | Build the bugs the roles file ("Bug: ...") without waiting for you, under the same checks as ideas |
| `OFFICE_BUG_SLOTS` | 2 | Developer slots kept for bug tickets (the `bug-fix-engineer`); the rest build features and other work. A kind with nothing ready lends its slots to the other. 0 turns this off |
| `OFFICE_IDEAS_MAX` | 40 | No new ideas while this many wait for you (or for the office to pick them up) |
| `OFFICE_PROJECT_TITLE` | ARVEX office | Name of the project board the manager keeps in sync |

Only your own tickets (or ideas you queued) can be started, only you (or the autopilot you switched on) can run the manager, and nothing merges without the approver's APPROVE.

## Board

Every developer slot has a name: Ava, Ben, Cleo, Dan, Eve, Finn, Gia, Hugo, Iris, Jay, Kai and Lena (past 12 slots they are numbered, `Dev 13` and up). When the manager starts a ticket it picks a developer who is free and adds a `dev: <name>` label, so you can see on any ticket who built it. A developer is free again as soon as their ticket leaves `in-progress`.

The manager also keeps a GitHub Project board called **ARVEX office** in sync every time it runs. Every open ticket is on it, epics and new tickets included, plus tickets closed in the last 7 days. Each one shows:

| Field | From |
| --- | --- |
| **Stage** (Ideas, Backlog, In progress, In review, Blocked, Done) | The ticket's labels and state |
| **Developer** | The `dev: <name>` label |
| **Kind** (Epic, Feature, Bug, Docs, Idea, Task) | The labels (not "Type", which GitHub uses for issue types) |
| **Size** (S, M, L) | The `size:` label or the ticket's "Size:" line |
| **Epic** | The "epic #N" the ticket names |
| **Area** | The ticket's "area: **...**" line |
| **ETA** | The ticket's "ETA:" line |
| **Milestone** (the phase) | GitHub's own field, shown on every project |

GitHub's own workflow token can't write to your projects, so the board needs a token from you. Until you add it, the manager skips the board and only the labels show the names.

1. Go to <https://github.com/settings/tokens/new> (Settings > Developer settings > Personal access tokens > **Tokens (classic)** > Generate new token (classic)).
2. Note: `ARVEX office board`. Expiration: pick one you're happy with (you'll redo these steps when it expires). Tick only **project**. Click **Generate token** and copy it (it starts with `ghp_`).
3. In the repo, go to **Settings > Secrets and variables > Actions > New repository secret**. Name: `OFFICE_PROJECT_TOKEN`. Secret: paste the token. Click **Add secret**.
4. In **Actions**, open **Office manager** and click **Run workflow**. The first run creates the board, links it to the repo and fills it.
5. Open the repo's **Projects** tab and then **ARVEX office**. GitHub doesn't let a script make views, so set up these once (each is **+ New view** next to the view tabs):
   - **Board**: layout Board, **Column by: Stage**. In the view menu, under *Fields*, show Developer, Kind, Size and Milestone on the cards.
   - **By phase**: layout Table, **Group by: Milestone**, and show Stage, Developer, Kind, Size, Epic and ETA as columns.
   - **Developers**: layout Board, **Column by: Developer**, to see what each developer is on.
   - **Roadmap**: layout Roadmap, then *Markers: Milestones*. It shows each phase's due date on a timeline.

The board only changes when the manager runs (after each office run, when a ticket closes, and every 15 minutes), so it can be a few minutes behind.

## Live dashboard

One page, made for a phone, that shows the whole office at a glance: <https://dilshan.example-tailnet.ts.net/office/>. All times are Melbourne time.

- **Who is working right now**: every AI job running at this moment, its role, the ticket and how long it has been on it.
- **Tickets and ETAs**: every open ticket with its stage, its developer (`dev:` label) or the role at work, its PR, and its ETA (the ticket's "ETA:" line; a date that has passed shows as late). Filter by stage or search.
- **Claude usage and cost**: the spend estimate from the `office-cost-*` artifacts against `OFFICE_BUDGET_WEEK_USD` with the pause line at `OFFICE_BUDGET_STOP`, the plan week that resets Monday 10:00 in Melbourne, cost per hour and per day, and by kind of work and role.
- **Earning tracks and epics**: done tickets out of all tickets for each epic, the earning epics first with their launch dates.
- **The office over time**: line charts of PRs opened and merged, tickets opened and done, AI jobs and Claude cost by kind of work, AI workers busy, open work, and failed jobs, with releases marked. Pick the last 6 hours to 30 days, type a custom from/to, or drag sideways across any chart (or the whole-history strip) to zoom; double-tap or Reset goes back. A table view under the charts has the same numbers.
- **Review queue, finished work, activity and problems**: open PRs by where they're stuck, merges and closed tickets per day, AI jobs per hour, failed runs and stuck tickets.

How it stays live, for free: `office-dashboard.yml` runs `scripts/office_dashboard.py` every 10 minutes (no AI, so no Claude usage; public-repo Actions minutes are free) and publishes `dashboard/index.html` with a fresh `data.json`. The time charts need more than one moment, so each publish also reads `history.json` back from the live page, adds this run (a snapshot of who is busy and what is open, plus PRs, tickets, AI jobs, failures and releases, each counted once), keeps the last 30 days and publishes it again; if the old history can't be read, that publish is skipped rather than losing it.

Keeping each refresh short (#1441): a refresh longer than its 10 minutes makes the next one be skipped. Each run prints a `Timings:` line with the seconds each part took (open and closed lists, runs, jobs, artifacts, cost logs, releases, earning, milestones) and the total. On Gitea the cost-log reading stops after `LOG_SECONDS` (2 minutes), and the logs it didn't reach wait for the next refresh. With `--gitea-db`, the job count for that scan and the closed earning tickets come from Gitea's database, opened read only. If it can't be read, they come from the API as before. The office alarm pushes when HQ's `data.json` is over 20 minutes old (`hq_stale`, `docs/office-runbook.md`). While the page is open it reloads itself every 10 minutes (the header shows "next refresh in N min"), reloads that file every 2 minutes and asks GitHub's public API for the running jobs every 3 minutes, so "Who is working right now" moves between snapshots. GitHub often runs or skips this repo's timers late, so the end of an Office auto-merge, Approval gate or Office CI run also starts it; a small gate job skips the publish when the page went out less than 9 minutes ago. The page opens in a dark night theme; the "Light" button switches it, and the browser remembers the choice.

The page and its `data.json` are public, like the repo: anyone with the link sees ticket titles, the spend estimates and the office budget settings (the COO's daily report already posts the same numbers on the public "Office ops" issue). Refresh and coming back to the tab each make two more public API calls; if GitHub's limit of 60 an hour per phone is reached, the page quietly shows the 10-minute snapshot instead.

To switch it on (once): in the repo go to **Settings > Pages**, under **Build and deployment** set **Source** to **GitHub Actions**. Then in **Actions** open **Office dashboard** and click **Run workflow**. Until Pages is on, the workflow skips publishing and says so in a notice.

## Setup (once)

1. **Get a Claude token** (needs Pro or Max). On your computer, install Claude Code and run:
   ```
   npm install -g @anthropic-ai/claude-code
   claude setup-token
   ```
   Sign in in the browser when asked, then copy the token it prints (it starts with `sk-ant-oat`).
2. **Add it to GitHub.** In the repo, go to **Settings > Secrets and variables > Actions > New repository secret**. Name: `CLAUDE_CODE_OAUTH_TOKEN`. Secret: paste the token. Click **Add secret**.
3. **Let the office open PRs.** Go to **Settings > Actions > General**, scroll to **Workflow permissions**, tick **Allow GitHub Actions to create and approve pull requests**, and click **Save**.
4. **Try it.** Open an issue such as "Add a startup greeting" and add the `office` label. Watch it in the **Actions** tab and on the issue.

On the self-hosted Gitea the same secrets go under the repo's **Settings > Actions > Secrets**; see [gitea.md](gitea.md#office-roles-on-gitea) for how roles run there.

## The COO's daily ops review

Once a day (07:30 in Melbourne, before the quiet hours, only with `OFFICE_AUTOPILOT` = `true`), or whenever you press **Run workflow** on *Office COO*, the `chief-operating-officer` reviews the whole office (`office-coo.yml`) and posts a short report on the **Office ops** issue: what got done, what is in flight, what is blocked and what unblocks it, and what it needs from you.

It owns usage safety. Claude usage can't be read from GitHub, so it judges it from the runs: if failed runs mention a usage limit, a rate limit or an expired token, it adds the `office-paused` label to the Office ops issue, and the office manager starts nothing new until the label comes off. It also retries a failed run once when the failure looks temporary, starts the manager when slots sit empty, and adds missing `Depends on:` lines to tickets.

Each day it also runs a **gaps check**: outside comments from the last 7 days that nobody answered (`python scripts/outside_activity.py unanswered`), tickets not updated for 3 days or more, and kinds of work no role owns. Each real gap becomes one "Feature: New role ..." or "Feature: <role> should also ..." ticket, searched first so it is never filed twice. It never answers outside comments itself; the outside-activity watch drafts those replies for you.

It never merges, approves, pushes code or changes settings. Anything that changes cost or policy (more slots, a higher daily cap, new roles) it recommends to you instead. The review itself is one Claude run a day.

## Outside-activity watch

Every hour, a plain script (`scripts/outside_activity.py`, no AI) checks what people other than you and the office bots did on the repo: new issues, pull requests and comments, and new stars and forks. It is built to stay quiet, because GitHub once suspended the account, probably for too much automation:

- **An idle hour costs nothing and writes nothing**: no comment, no edit, no Claude run.
- **One digest, not a comment per item**: new items wait and go out together as one comment on the **Office ops** issue, at most once every 6 hours. A hidden line in that comment remembers how far it got, so nothing is reported twice.
- **Drafts only**: the `marketing-manager` sorts each item (question, bug report, idea, spam or self-promotion, star or fork) and drafts short replies marked "not posted". It gets no `gh` access at all; the workflow posts its file. Nothing is ever posted on the outside thread: you paste the replies you like.
- **Strangers' text is data**: the script fences it, and every @-mention in the digest is broken so it can't ping anyone.
- While the office is paused (`office-paused`), the digest still goes out as a plain list of links, with no Claude run.

## Releases

Each release is a version tag (`v0.0.1`) and a GitHub release whose notes come from `CHANGELOG.md`, with install steps and the test checklist in [TESTING.md](TESTING.md).

1. **Deciding.** One release a week (1 Dec, #2298; this replaces the 6 Nov rule of #1402, where closing a `release-feature` ticket started a release). The *Office release* workflow (`office-release.yml`, no AI) checks every 15 minutes, and `scripts/release_due.py` starts a patch release (0.0.5) when all of these hold: it is Monday 10am or later in Melbourne; no release was cut earlier that Melbourne week (Monday to Sunday); `main` has a commit since the last tag; and the newest finished nightly full test run (`ci.yml` on its schedule, #2290) passed after the last release, on the commit being released or an ancestor of it that the last tag does not already hold. A red nightly, or one from before the last release, holds it: its ticket is fixed first and the next clean nightly that week releases. A week with no merges, or no clean nightly by Sunday night, has no release. One exception: until 0.0.15 exists, the first clean nightly cuts it on any day. Quiet hours still apply, so with the default ones a Monday release starts at 5pm. Updating the laptops stays a separate step. The manual Release workflow is for you or an urgent fix. The COO's daily review starts a minor release when a phase is finished. 0.1.0 is the Phase 2 base build: it goes out once the 0.1.0 scope in `.claude/agents/release-manager.md` (the earning features and what they need) works end to end, not when every Phase 2 ticket is perfect. Until then patches stay 0.0.x. Fixes after it are 0.1.1, 0.1.2 and so on (#1025). Only one release PR is open at a time, and it follows the autopilot, quiet hours and the spend budget like the rest of the office. You can also click **Run workflow** on *Release* with a version.
2. **Preparing.** `release.yml` runs the release manager (changelog entry, version bump) and the technical writer (docs, then the release PR), then the review desk and the approver review the PR.
3. **Publishing.** Once the approver says APPROVE and the checks pass, auto-merge merges it, and `publish-release.yml` tags the commit and publishes the GitHub release. Without auto-merge, it publishes when you merge.

## Lessons

So the office stops repeating the same mistakes, the `tech-lead` once a week reads the review comments on every PR that was sent back that week (a CHANGES REQUESTED or Not ready verdict), including each reviewer's Must fix list (`office-lessons.yml`). When the same kind of problem shows up in two or more PRs, it adds a one-line lesson to section 5 of the [engineering handbook](engineering-handbook.md), which every developer checks their work against before review. It opens one small PR on an `office/lessons-...` branch, and the review desk reviews it like any other office PR. Because every agent reads the handbook, a lessons PR may change only section 5 of `docs/engineering-handbook.md` and add at most 40 lines; the workflow closes it otherwise. The scheduled run also keeps to the office's quiet hours. It runs once a week on the strong model and skips when the office is paused or over budget.

## Ideas

So the office thinks ahead and not only builds, the `product-manager`, thinking as the `ui-designer` and `conversation-designer` too, proposes new features, face and voice designs and everyday routines (`office-ideas.yml`). It files them as issues titled "Idea: ..." with the `idea` label, at most 5 a run, and keeps one "Proposal: Phase 6 and later" issue for the phases after Phase 5 (the TV).

It runs every hour with the autopilot on, quiet hours included (filing tickets uses little usage, and nothing is built in quiet hours), and also when the manager has free slots but no ready tickets left (at most once an hour). Both only start the product manager when fewer than `OFFICE_IDEAS_LOW` tickets are left to build, on GitHub and on Gitea alike; you pressing Run always runs. Features come first: at least half of each run's ideas are new features, picked from the "Product themes" in [ROADMAP.md](ROADMAP.md), from Dilshan's notes in [product/field-notes.md](product/field-notes.md), and from asking what Iron Man's JARVIS can do that ARVEX can't yet. Each feature names its theme and its voice command, and a bigger feature is filed as an epic plus small steps. With the room left, it fills voice-command gaps (anything Dilshan can change that has no voice command yet), then reads the code like a reviewer and files bugs ("Idea: Fix ..."), polish ("Idea: Polish ...") and cleanup ("Idea: Clean up ...") with the file and line. It skips while the office is paused, while `OFFICE_IDEAS_MAX` ideas are open, or while Claude spend is over the `OFFICE_BUDGET_*` limits the manager keeps to. You can press **Run workflow** on *Office ideas* any time.

With `OFFICE_BUILD_IDEAS` on (the default), the office builds its own ideas as they come, with no `office-queue` needed. The manager and the pipeline accept only an issue the ideas run filed itself: author `github-actions[bot]`, a title starting "Idea: ", the `idea` label, no `office-ops` label, never retitled or edited, and no comments from anyone but you or the office. The ideas run locks each new idea so strangers can't comment on it, because every role reads the comments as part of the spec. The phases proposal ("Proposal: ...") is never built. Ideas from anyone else, or ones that fail these checks, still need you to add `office-queue`, and every PR still needs the approver's APPROVE and green checks. Built ideas no longer count toward `OFFICE_IDEAS_MAX`, so with this on, the manager's daily cap (`OFFICE_DAILY_CAP`) and the `OFFICE_BUDGET_*` limits are what keep usage in check: leave them set. The hourly ideas run skips itself while spend is over the `OFFICE_BUDGET_*` limits too. Set `OFFICE_BUILD_IDEAS` to `false` if you'd rather read each idea first and queue it yourself.

**New features: live list.** A pinned issue lists, in three short sections, new feature ideas (newest 10), features being built, and features shipped in the last 7 days, each one line with its ticket. `scripts/feature_list.py` (no AI) rewrites the issue's body after every ideas run and every manager run, only when the list changed, so it is always current and sends no notifications. It lists only features you or the office filed: no bugs, docs, cleanup or office work. It creates and pins the issue if it is missing.

Every other role files tickets too. When a developer, reviewer, QA tester or the COO spots a real bug or a worthwhile improvement outside the change it is working on, it files a "Bug: ..." or "Feature: ..." ticket (label `bug` or `feature`), at most 2 a run, after checking that no ticket already covers it, and none while 10 such tickets are open. It writes them in its own words, never copies text from issues, comments or web pages, and never files tickets for new tools, shell commands, network access, secrets, the microphone or workflows. Problems in the change itself stay in the review comments. Bugs ("Bug: ...") are built on their own by the `bug-fix-engineer` (`OFFICE_BUILD_ROLE_BUGS`, on by default), and with `OFFICE_BUILD_ROLE_TICKETS` set to `true` (off by default) features are too, under the same checks as ideas: the matching label and title prefix, never edited or retitled, and no comments from anyone but you or the office. Because the roles read text from other people and any role can file a ticket with any label, an office ticket (ideas included) that mentions workflows, secrets, tokens, the shell, webhooks, the network or server binding, the microphone, recordings or ARVEX's tools is never built on its own; it waits for your `office-queue`. The manager locks each office ticket before it starts it and checks it again after the lock. The rule lives in one place, `office_ticket_ok()` in `scripts/office/eligibility.py`, which the manager and the pipeline both use.

## Triage

With ideas filed every hour, someone has to keep the board clean. After each ideas run where the product manager ran, and every 3 hours when an issue changed, the `delivery-lead` triages the board (`office-triage.yml`):

- Closes duplicates ("Duplicate of #N"). It links them but never copies one ticket's text into another, because the office builds tickets from their comments.
- Closes tickets not worth doing, already done, or against the rules in CLAUDE.md, as "not planned" with a one-line reason.
- Comments on tickets that look stuck or stale, and adds `needs-info` when only you can answer or `blocked` when a ticket waits on something outside the office.
- Puts `priority: high` on the most valuable ready tickets (at most 5), which the manager builds first.

It never closes, labels or edits a ticket you wrote (it comments instead), never touches epics, "Proposal:" or `office-ops` issues, tickets you queued (`office-queue`) or tickets with an open PR, only sets those three labels, only posts fixed sentences (it picks the kind of comment; only closing comments add issue numbers, so ticket text can't slip into another ticket's spec), and closes at most 10 tickets a run. These limits are enforced in code: the delivery lead can't run `gh issue edit` or `close` itself, only `scripts/triage_action.py`, which checks each action first. Every close has a comment, so you can reopen anything. It runs only with `OFFICE_AUTOPILOT` on and skips while the office is paused or over the Claude budget; you can press **Run workflow** on *Office triage* any time.

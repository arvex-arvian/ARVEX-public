**Hourly self-check (#1246).** Once an hour the same task also checks the office's own machinery (`arvex/watch/self_checks.py`, state in `data/office_selfcheck.json`). These are told **once**, not hourly, and once when they clear, naming the workflow file or PR number:

| Problem | When | Urgent |
| --- | --- | --- |
| Workflow switched off | any workflow Gitea doesn't call `active`, apart from `OFF_ON_PURPOSE` (empty: Dilshan wants them all on) | yes |
| Timer stopped | `office-ci`, `office-automerge`, `office-conflicts` or `office-release` has no run that wasn't cancelled for 3 times its schedule | yes |
| PR with no CI | an open PR whose newest commit is over 6 hours old and has no `ci.yml` run that wasn't cancelled | no |
| Release overdue | the newest release is over 24 hours old, and the weekly release became due over 24 hours ago (`scripts/release_due.py`'s rule, #2298: Monday 10am Melbourne, or the first clean nightly after it). A red nightly or a week with no merges never trips it | no |
| Merge helper stopped (#1301) | the file it rewrites at the top of every loop (`ARVEX_MERGE_HEARTBEAT`, else `C:\gitea\office-tools\live_plan.json`) unchanged for 15 min, whether or not a PR is waiting. This is the check that sees the helper itself: approvals reach it as `add-*.json` files, and it only adds `ready-to-merge` just before it merges, so no label shows up while it is down | yes |
| Merge helper quiet (#1301) | the helper is alive, but its log (`ARVEX_MERGE_LOG`, else `C:\gitea\log\auto-merge2.log`) has been unchanged for 30 min and a PR has sat ready for that long: labelled `ready-to-merge`, based on `main`, no clash, with the newest `ci.yml` run on its head finished green. That points at `merge_watch`, which feeds it. The helper says nothing while it waits for CI, so a quiet log with CI queued, running or red, a stacked PR, or nothing to merge is fine | yes |
| Backup failed jobs (#1455) | a job failed or was cancelled between the nightly backup stopping Gitea and 15 min after it had Gitea and the runners back (`ARVEX_BACKUP_WINDOW`, else `C:\gitea\backups\last-window.json`, and `gitea.db` read only). Gitea can't tell a lost connection from a red test, so any failure in that window counts. Rerun the jobs it names in the backup log. It clears after the next clean night | no |
| Clash pile (`clash_pile`, #1476) | more than 5 open PRs labelled `merge-conflict` (#883 left out, as in the office checks): the merge queue and the fixer can't keep up | yes |
| Clash stuck (`clash_stuck:<pr>`, #1476) | a PR has carried `merge-conflict` for 2 hours or more, and `office-conflicts.yml` has had no run that wasn't cancelled since the label went on. The label time comes from the PR's timeline; when that can't be read it says nothing. Any fixer run counts, even one that skipped this PR (one try per head and main), so this mostly catches a fixer that has stopped | no |
| Upload failed (`upload_failed`, #1303) | role runs in the last 24 hours whose job log shows a cost (the dashboard's cost cache, `ARVEX_COST_CACHE`) but that have no `office-cost-*` artifact on Gitea for that run and role. Jobs under 15 minutes old are left out (still uploading). The number is how many runs. Blank `ARVEX_COST_CACHE` skips it; a path that can't be read, or a cache not rewritten in 3 hours, says "uploads unknown" | no |

Runners are no longer checked here: the five-minute local check below watches them (#1378).

It counts CI runs, not commit statuses: Gitea writes no status for a run started by `office-ci.yml`, so a commit with green dispatched CI shows nothing on its PR page. `gh pr checks` shows those runs as `CI / test (…) (workflow_dispatch)`. A part it can't read says nothing and clears nothing, and that includes a helper log or database that isn't there, as on any other PC. Its output line then says "helper unknown", so a wrong path doesn't look like everything is running. `--dry-run` runs it at once.

**When the helper push comes.** Nothing restarts it after a reboot or at `merge_watch`'s 8-hour limit, so start it again by hand.


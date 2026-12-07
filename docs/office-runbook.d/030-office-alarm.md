## Office alarm (phone push when the office stops)

`scripts/office_alarm.py` is a plain script (no Claude) that a Windows scheduled task runs every 5 minutes, also while ARVEX is down. It only reads Gitea (GET) and writes `data/office_alarm.json` (check ids and times). It sends one ntfy push (`ARVEX_NTFY_*` in `.env`) when:

| Problem | When | Urgent |
| --- | --- | --- |
| Gitea down | `/api/healthz` fails twice, 20 s apart | yes |
| Office paused / autopilot off | an open `office-paused` issue, or `OFFICE_AUTOPILOT` is not true (skipped if the token can't read the variable) | yes |
| Office idle | tickets queued (not in review) and no office job started for 30 min | yes |
| Runner offline | DILSHAN-2 or PRIVATE offline for 5 min (one of the seven below: the alarm tells it only while ARVEX isn't polling) | yes |
| Fast-lane runner offline (`fast_runner_offline`, #1334) | `OFFICE_FAST_RUNNER` is set and no runner with that label has checked in for 5 min, or none has the label at all. The push names the label. Only that runner takes the approver and merge jobs then, so merges stop. Not set (Gitea answers 404): not checked. Runner labels and check-ins come from `gitea.db` (`ARVEX_GITEA_DB`), read only; unreadable means unknown, and the output line then says `fast lane: unknown` | yes |
| Runner idle | a runner online but not busy while a job has waited 5 min | no |
| Merge helper quiet | the file at `ARVEX_MERGE_LOG` unchanged for 15 min (skipped if unset) | no |
| CI on main red (`main_red`, #1154) | the newest finished `ci.yml` push run on main, or the newest nightly run (since #2290 the only one that runs the tests), failed and main has been red for 30 min. Each kind is judged on its own: a green push never clears a red night, so re-run the nightly run or wait for the next one. Unreadable or still running: the output line says `main ci: unknown` | no |
| Review desk reviewing nothing (`reviews_paused`, #1173) | for 60 min every `office-review-pr.yml` run skipped its review, PRs wait without a verdict, no `office-paused` issue is open and autopilot is on. Runs in quiet hours (`OFFICE_QUIET_HOURS`) don't count | no |
| The seven office checks (merges, queue, PRs) | only while ARVEX isn't polling (its last poll over 10 min ago); otherwise ARVEX tells those itself | as in ARVEX |

**The test queue (#1334).** Waiting jobs come from `/actions/jobs?status=queued` (Gitea's count, `total_count`), not `/actions/tasks`: Gitea makes a task only once a runner takes a job, so the old list never showed a waiting one. A queued job whose `runs-on` labels no registered runner has (say `macos-latest`) waits forever: it is left out of the queue, merge and wait checks and shown as "(unrunnable: N)" on the queue lines and in the output line. If the queue can't be read, the output line says `queue: unknown`, never 0.


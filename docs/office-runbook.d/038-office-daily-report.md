**Short office report (#2374).** `scripts/office-pc/daily_report.py` is the push Dilshan reads at 10am and 5pm Melbourne: at most 10 lines, MEASURED numbers only, one link. The long COO report stays as the archive, and `daily_summary.py` (above) stays as the health self-check. The 10am report covers 17:00 yesterday to 10:00, the 5pm report 10:00 to 17:00; a late run (the PC was asleep) keeps those fixed bounds, so nothing is counted twice.

| Line | From | Unknown when |
| --- | --- | --- |
| Window, then **tickets ready to build** | `starve_guard_state.json` (`ready`, through `daily_summary.ready_count`) | the reading is over 25 min old |
| PRs merged, tickets created | `C:\gitea\www\office\history.json` (`events.pr_merged`, `events.ticket_opened`), counted inside the window (`daily_report_counts.py`) | the file is missing, broken or over 1 h old |
| PRs sent back / parked now | one Gitea GET of open PRs, counted with `stuck_alert.pr_counts` (a count now: no history keeps it) | Gitea fails or takes over 5 s |
| Main-red breaks, fixed or still red | one Gitea GET of the `Bug: main is red: ` tickets `main_red_watch` filed in the window; closed is fixed. Only the workflow name and ticket number go out | Gitea fails or takes over 5 s |
| Usage against the week plan | `daily_summary.usage_line` | as in the daily summary |
| Up to 3 issues | repeats (below), then main still red, then red guards that need Dilshan (`daily_summary_guards`); "Issues: none." when there are none | "Repeats: unknown." when the incident folder can't be read |

Each run saves the lines (without the link) to `daily_report_last.json` next to the script, for "ARVEX, office report" (`ARVEX_OFFICE_REPORT_FILE`). No titles, paths or log text go out, and no Claude call is made.

**Repeats.** The report reads the incident files in `C:\gitea\work\ARVEX\docs\office-runbook.d\incidents` (or `--incidents <folder>`) dated on a day the window touches, and lists each one with **Repeat of** as `Repeat of incident <NNN>: guard <the earlier incident's Guard> missed: <Guard missed, 12 words>` ("incident", so it isn't read as a Gitea ticket; `10` finds `010-…`). It reads the checkout on DILSHAN, so an incident shows only once it is merged and that checkout is pulled (`git -C C:\gitea\work\ARVEX pull` before the report, or the repeat waits for the next one). Repeats go by the incident's date, not its time, so one dated today shows in both today's 10am and 5pm reports, on purpose: a repeat is worth reading twice.

**Sending it.** Copy `daily_report.py`, `daily_report_counts.py`, `daily_report_gitea.py` and `daily_report_repeats.py` into `C:\gitea\office-tools`, next to `daily_summary.py` and its helpers, `clash_days.py`, `state_file.py`, `import_bundles.py`, `git_auth.py` and `notify.py`. The "PRs sent back" line also uses `stuck_alert.py` and the files it imports, already there for the Delivery Lead round; if one is missing, only that line says unknown. Then add the two Windows scheduled tasks on DILSHAN, once, in PowerShell (they run as soon as possible after a start missed while the PC slept):

```
$a = New-ScheduledTaskAction -Execute "python" -Argument "daily_report.py --push" -WorkingDirectory "C:\gitea\office-tools"
$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
Register-ScheduledTask -TaskName "ARVEX office report 10am" -Action $a -Settings $s -Trigger (New-ScheduledTaskTrigger -Daily -At 10:00)
Register-ScheduledTask -TaskName "ARVEX office report 5pm" -Action $a -Settings $s -Trigger (New-ScheduledTaskTrigger -Daily -At 17:00)
```

Try it: `python daily_report.py` prints the report and saves it, without a push. `--push` sends it by `notify.py`, titled "ARVEX office report" at normal priority. A failed push prints `push failed: <error>` and exits 1. Roll back: `Unregister-ScheduledTask -TaskName "ARVEX office report 10am" -Confirm:$false`, and the same for 5pm.

**Two pushes at once.** The daily summary's own 10am and 5pm tasks (above) still push too. Keep them until Dilshan has read a few short reports, then he decides whether to unregister them; nothing here removes them. If the PC sleeps through both 17:00 and 10:00, both tasks run on wake and both send the same last window (17:00 to 10:00); the 10:00 to 17:00 window before it is not sent, and its numbers are only in the full report.


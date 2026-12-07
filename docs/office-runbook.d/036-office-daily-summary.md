**Daily summary (#1594).** `scripts/office-pc/daily_summary.py` builds the 10am and 5pm self-check, so Dilshan reads the office's state instead of asking about speed, queue or usage. It reads only files the office already writes on DILSHAN, calls neither Gitea nor Claude, and prints seven lines:

| Line | From | Not OK means |
| --- | --- | --- |
| Usage against the week plan | `C:\gitea\www\office\hq-extra.json` (`usage.rules`, the usage watch's last check, #1169) | boost, no-ideas or essential mode: says what the manager does about it |
| Slots busy of all | `delivery_lead_state.json` (`fresh_rounds.now`: `free`, `slots`) | slots idle while tickets are ready: the starve guard watches it (#2277) |
| Queue | `starve_guard_state.json` (`ready`) and the top-up's `office_topup.json` | under 5 ready: the hourly top-up adds more (#1725); when the top-up has nothing safe to add, **needs Dilshan** |
| Merges in the last 24 h | `C:\gitea\www\office\history.json` (`events.pr_merged`) | none: see #1562 |
| Red guards | `C:\gitea\www\office\guards.json`, and `red_tickets` in `delivery_lead_state.json` (`daily_summary_guards.py`) | each red row's own open ticket from `red_tickets.py`; any red row without one (not a row it files for, over its cap, or a ticket that waits for Dilshan): **needs Dilshan** |
| Tickets without milestone | `milestone_guard_state.json`, through `milestone_guard.summary_line()` | some could not be classified: **needs Dilshan** |
| Last night's full run (#2338) | `nightly_result.json` next to `nightly_guard_state.json` (`at` finish epoch, `passed`, `jobs`, `ticket`), which `nightly_guard.py` writes for each new finished nightly run before it calls Gitea; read by `daily_summary_nightly.py` | failed: the guard's ticket is first in the queue, or **needs Dilshan** when none was filed; newest result over 24 h old: did not run, **needs Dilshan** |

Each line starts ✅ (OK), 🔧 (the office acted, or a ticket covers it), ❗ (needs Dilshan) or ❔ (unknown). A missing, broken or old file (usage check over 24 h, round readings and the guard page over 25 min, `history.json` over 1 h) makes its line unknown; the block still prints. Only numbers, guard names and ticket numbers go out.

**Sending it.** No sender for the 10am and 5pm summaries is in the repo, so add two Windows scheduled tasks on DILSHAN, at 10:00 and 17:00, that run in `C:\gitea\office-tools` (next to `daily_summary_guards.py`, `daily_summary_nightly.py`, `nightly_guard.py`, `red_tickets.py`, `notify.py`, `queue_empty.py`, `milestone_guard.py` and `milestone_rules.py`):

```
python daily_summary.py --push
```

`--push` sends the block as the body by `notify.py`, titled "ARVEX office summary" at normal priority, or "ARVEX office: needs you" with `--high` when at least one line says needs Dilshan. Without `--push` it only prints the block, for a summary written by hand. A failed push prints `push failed: <error>` and exits 1.


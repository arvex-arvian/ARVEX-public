**Stuck alert and queue low (#2353).** On 3 Dec nothing merged from 3:29am: no ticket was ready to build and 6 sent-back PRs were parked waiting on Dilshan, but the night's pushes never named that. `scripts/office-pc/stuck_alert.py` runs in each Delivery Lead round (an alarm, after the runner guard) and sends two pushes:

| Push | When | Says |
| --- | --- | --- |
| `ARVEX office: why nothing merges` | nothing merged for 60 minutes (the office alarm's 45-minute "stuck" plus 15) while PRs are open; once per stall, a merge ends it | `Nothing merged for 62 minutes with 9 PRs open. Counts: 6 PRs sent back, 6 of them parked waiting on you; 0 approved; 0 tickets ready to build.` and a likely cause |
| `ARVEX office: queue low on buildable work` | fewer than 3 tickets a developer can start (the starve guard's rule) while a runner slot has been free, with no job waiting, for 30 minutes (fresh_rounds' reading); once per episode | the ready count, the minutes free, the parked sent-back PRs, and asks the product manager for real tickets |

Both go out at any hour. One that went out between 11pm and 7am is pushed once more in the first round after 7am if it is still on; one that cleared overnight is not. "Turn off office alerts" (ARVEX's `data\office_alerts.json`, mode `off`) silences both; "urgent only" silences the queue-low push. The last merge comes from the round's merge audit; when that audit hasn't finished in the last 20 minutes (Gitea slow, round budget spent) the merge time is unknown and no "why nothing merges" goes out, so a skipped audit never reads as a stall. The thresholds live once in `scripts/office-pc/stall_rules.py`. State: `stuck_alert_state.json` next to it (state_file; deleting it is safe: an open alert is told once more). Deploy: copy `stuck_alert.py` and `stall_rules.py` to `C:\gitea\office-tools` next to `delivery_lead.py`; without them the round logs "stuck alert skipped" and carries on.

The office alarm (`scripts/office_alarm.py` and its local check) now sends what went wrong and what is back to normal as two pushes, never one.


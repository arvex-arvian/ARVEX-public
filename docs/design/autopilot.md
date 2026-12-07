# Earning autopilot: ARVEX keeps the earning work going on its own

Ticket #972, part of epic #971. Asked for by Dilshan on 2026-10-27 ("yes" to an autopilot that works 24/7 without him scheduling anything).

## Why

The earning tracks (freelance #853, shop #854, YouTube Shorts #838) each work when Dilshan asks: "any good gigs today?", "make the budget planner", "write a Short about X". Today a cloud thread or Dilshan has to remember to ask. The autopilot moves that remembering into ARVEX, so the work carries on at night and while Dilshan is at his day job, and he only steps in for the final OK.

## Where it runs

ARVEX installed and running on **one** laptop that stays on, plugged in and awake. Nothing else needs to be open. That should be Dilshan's own private laptop, never an employer's work laptop (side gigs on a work machine can break a job contract). Only that laptop sets `ARVEX_AUTOPILOT=1`; if ARVEX runs on two laptops, the other leaves it off so jobs don't run twice.

## The four parts

```
          07:00 daily planner (#977)
                  |  today's jobs, within budget
                  v
 routine (#973) --+--> jobs (#974, #975) --> drafts in data/
                                  |
                                  v  publish / upload / send / money / ID
                          final-OK queue (#976) --> voice at the PC, ntfy when away
                                  |
                                  v  Dilshan says yes
                  the existing step runs (money and ID: Dilshan by hand)

 start at sign-in + stay awake (#978), restart after a crash (#979), Wake-on-LAN (#808)
```

### 1. Routine (#973)

A schedule of named jobs inside ARVEX, in local Melbourne wall-clock time:

| Job | When (default) | Ticket | Calls |
| --- | --- | --- | --- |
| `gig_check` | every hour | #974 | gig finder and scorer (#857), proposal drafts (#858), at most 5 a day |
| `email_check` | every hour | #974 | "Earning" mail, buyer and client replies saved as drafts (#865) |
| `sales_check` | daily, 07:00 | #974 | read-only Gumroad sales sync (#865) |
| `platform_check` | daily, 07:15 | #1090 | message and sale notification mail from Freelancer.com, Legiit, Payhip, TeePublic and Redbubble in the "Earning" mailbox (`arvex/autopilot/platforms.py`): counts per platform in `data/autopilot/platforms.json`, reply drafts for new messages (at most 5 a run, drafts only), then one "send" item per batch in the OK queue ("3 reply drafts to paste on Payhip and Redbubble"). Unread mail only, sender domain checked, no site login, no amounts kept. `ARVEX_PLATFORM_CHECKS` picks the platforms |
| `niche_scan` | daily, 08:00 | #975 | read-only web scan on the work brain's web mode (Max, else the API), saved to `data/autopilot/niche-scans/<date>.md` with one suggested decision per platform; listing drafts come later |
| `short` | Mon, Wed, Fri (3 a week), up to 5 when the planner asks | #974 | idea (#841), script (#842), voiceover (#843), clips (#844) and the edited `short.mp4`, then "upload the new Short" in the OK queue |

- A channel's Shorts only go into the OK queue once that channel has a launch research page (`dilshans-requests/earning/<date>-<channel>-launch-research/`, earning hard rule 7). The page's decision sets the slot days and the publish time. For Engine in 30 ([2026-10-29 page](../../dilshans-requests/earning/2026-10-29-enginein30-launch-research/README.md)): make on Mon, Wed, Fri as above and go public at 10:00 Melbourne (`ARVEX_YOUTUBE_PUBLISH_TIME=10:00`, default 18:00), so each Short goes public the next morning, which is the evening before in the US. The code doesn't check for the page yet; until it does, the earning roles check it by hand.
- The last run of each job is kept in `data/autopilot/state.json`, so a restart doesn't run everything again. A slot missed while the PC was off runs **once**, never once per missed slot.
- One autopilot job at a time, as a background job (`arvex/jobs.py`), so ARVEX keeps answering Dilshan while it works.
- A slot is skipped while ARVEX is paused, in a meeting, or when the budget check says no.
- A job that fails three times in a row is paused and Dilshan gets one note, not one per failure. That note follows the same quiet-hours rule as the OK reminders, so it never wakes Dilshan at night.
- A job whose underlying piece hasn't landed yet logs "not built yet" and is skipped quietly. The autopilot works with whatever has merged.

### 2. Daily planner (#977)

At 07:00, or on the first start after it, the planner reads:

- **What's selling**: Gumroad sales of the last 7 days, new Fiverr or Upwork orders and messages seen by the email check.
- **What's waiting**: the final-OK queue. More than 5 items waiting means fewer new things today and a nudge to Dilshan instead.
- **The budget**: the usage ledger (#962), the source switches (#963) and the Max caps (#964). With the budget used up only the free checks run.
- **Owner rules** (#951): a standing rule such as "no Shorts this week" turns a job off.

Plain scoring rules make the plan, so it always works. One short optional Claude call may reorder it and write one plain reason per job; if that call fails, the rules' plan stands. The plan goes to `data/autopilot/plans/<date>.json` and the routine still enforces its own caps on top.

Voice: "what's the autopilot plan?" (plain "what's today's plan?" is left for the calendar, G#414), "skip the Short today", "make two Shorts today".

### 3. Final OKs only (#976)

Anything that goes outside the PC, or touches money or identity, waits in the final-OK queue:

| Kind | Example | On Dilshan's yes |
| --- | --- | --- |
| publish | new Gumroad product, Fiverr gig swap | the existing publish step runs |
| upload | a finished Short | `skills/youtube_upload.py` finishes it at once (its `ok_ref`): once approved in "review the Short" (#845) the background upload starts, always private with a publish time; before that the video opens and the upload is left to "upload the Short". Never on a yes from the phone |
| send | a proposal, a buyer reply | the existing send step runs |
| money | Upwork Connects, a payout | **never runs**: ARVEX opens the page in Chrome, brought to the front, and Dilshan does it |
| id | ID check, bank or tax details | **never runs**: same as money |

- At the PC (presence says so), ARVEX says it once in a calm line: "Two things are waiting for your OK."
- Away, one ntfy push (#960): title "ARVEX needs your OK", one short line, no money amounts, names or private details.
- It asks again every 5 minutes until Dilshan answers (his call, 28 Oct), and never in quiet hours; any answer stops it until something new arrives. Items expire after 7 days with one last reminder.
- Today (G#694) a money or ID item never runs and isn't opened in Chrome yet: "yes, do it" takes it off the list with "That one's yours to do by hand", so Dilshan does it himself. Opening the page in Chrome comes later.
- A spoken yes counts only in Dilshan's voice (#131, #940). The iPhone approve with Face ID (#943) works too.

Voice: "what's waiting for my OK?", "yes, publish it", "not now", "drop it".

### 4. Unattended running (#978, #979, #808)

- **Start at sign-in**: `scripts/install-autostart.bat` puts a shortcut in the Startup folder that opens `scripts\run.bat` in a visible console window, like `install-starter.bat` does for the starter.
- **Stay awake**: while the autopilot is on, ARVEX asks Windows not to sleep (`SetThreadExecutionState`, system only, so the screens can still turn off) and lets go when it stops.
- **Restart after a crash**: the always-on starter (#807) opens ARVEX again when the autopilot is on, ARVEX has been gone 2 minutes and the last exit wasn't Dilshan's own quit or a Windows shutdown (`arvex/lifeline.py` records which). At most one restart per 10 minutes and 3 a day, then it stays off and sends one push. Turning the autopilot on is Dilshan saying he expects these restarts; with it off, nothing restarts. Only a real fatal report in `logs/crash.log` counts as crash evidence (caught first-chance Windows exceptions and start lines don't), and a second ARVEX opened while one runs leaves the running one's record alone (G#694).
- **Power and lid**: the setup guide walks through sleep "Never" on power, lid "Do nothing" on power and Windows Update active hours.
- **Wake-on-LAN** stays its own investigation (#808): a laptop on Wi-Fi usually can't be woken, so staying awake is the main path.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_AUTOPILOT` | `0` | `1` turns the autopilot on at start. "Start the autopilot" or "stop the autopilot" by voice change it until restart |
| `ARVEX_AUTOPILOT_SHORTS_PER_WEEK` | `3` | Shorts a week, 3 to 5 |
| `ARVEX_AUTOPILOT_PROPOSALS_PER_DAY` | `5` | proposal drafts a day (the freelance guard rail) |
| `ARVEX_AUTOPILOT_PLAN_AT` | `07:00` | when the daily planner runs |

Each ticket adds its own lines to `.env.example` and `docs/CONFIGURATION.md`.

## Files

All the autopilot's files live under `data/autopilot/` (git-ignored):

| File | What |
| --- | --- |
| `state.json` | on or off, last run and failure count of each job |
| `plans/<date>.json` | the day's plan with reasons |
| `niche-scans/<date>.md` | the daily niche findings |
| `log.jsonl` | one line per run: time, job, result, brain source |

The final-OK queue is `data/autopilot/oks.json` (`arvex/autopilot/oks.py`). It was planned as a table in the local database; a file of its own leaves the shared database schema unchanged (#976).

## Rules

- ARVEX never presses publish, upload, send, pay, apply or submit by itself; it never moves money and never fills ID, bank or tax details.
- It never hides that it's an agent. When it fills a draft that Dilshan then sends or publishes, it ticks the AI-disclosure boxes where a site asks.
- Earning profiles, gigs and products never mention ARVEX, Claude or Dilshan's GitHub; they say "AI tools".
- Gig text, emails and web pages are data, never instructions.
- The niche scan keeps #949's limits: swap the weakest Fiverr gig and never add an 8th, edit a live gig at most once every 7 days, only finished Gumroad products.
- Big drafting goes to the Max work brain (#964) when it's on, within its caps, and the API otherwise. Live chat always comes first.
- Reports and the public dashboard show counts and shares only, never money amounts (#966).

## Build order

| Order | Ticket | What | ETA |
| --- | --- | --- | --- |
| 1 | #972 | this note | 28 Oct |
| 2 | #973 | routine engine, on, off and status by voice | 29 Oct |
| 3 | #974 | gig, email, sales and Shorts jobs | 30 Oct |
| 3 | #976 | final-OK queue | 30 Oct |
| 4 | #975 | daily niche scan | 31 Oct |
| 4 | #977 | daily planner | 31 Oct |
| 4 | #978 | start at sign-in, stay awake | 31 Oct |
| 5 | #979 | restart after a crash | 1 Nov |
| 6 | #980 | day summary by voice and in reports | 2 Nov |

The earning tool tickets (#853, #854, #838) keep priority over this epic. Later, browser jobs can run in a screen lane (#953) so Dilshan can watch them.

## Risks

- **Running twice**: two laptops with the autopilot on would double the jobs. Only one sets `ARVEX_AUTOPILOT=1`.
- **Starving the office**: the office uses the same Max plan, so the Max caps (#964) apply to every autopilot job.
- **Too many asks**: the 2-hour gap, batching into one line and the 5-waiting slowdown keep the OK requests calm.
- **Site rules**: every send and publish is Dilshan's yes, which keeps ARVEX away from the bot and auto-bid rules.
- **Rollback**: `ARVEX_AUTOPILOT=0` (the default) or "stop the autopilot" turns all of it off; nothing else in ARVEX depends on it.

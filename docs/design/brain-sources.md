# Brain sources: API for live chat, Max plan for work jobs, free models

Ticket #961, part of the hybrid brain track (#684). Asked for by Dilshan on 2026-10-27.

## In plain words

ARVEX thinks with three "sources". Live voice chat uses the Claude API (or a free model). Bigger work jobs, like earning drafts and product drafts, go to Claude Code on the PC, which uses Dilshan's Max plan instead of API credit. Every call is counted, Dilshan can see the split, and he can turn each source on or off in settings or by voice.

## Why

- The $100 Claude API promo credit ends on **2026-11-28**. Work jobs (long drafts) use far more tokens than a spoken reply, so moving them off the API makes the credit last.
- Dilshan already pays for the Max plan. Claude Code on the PC is signed in with it.
- Free models (#685, #168, #686, #689) cover the rest, and keep ARVEX answering if both Claude sources are off.

## Which job goes where

| Job | First choice | If that is off, capped or broken |
| --- | --- | --- |
| Live voice chat, tools, quick questions | Free rules (#685), then the hybrid brain order in `hybrid-brain.md` (local, Claude API, free cloud) | next source in that order |
| Work jobs: shop product drafts, Shorts scripts, YouTube ideas, summaries, proposals | **Max plan** through Claude Code (`claude -p`, text only) | Claude API, then free cloud backups |

Live chat stays off the Max plan on purpose: starting Claude Code takes a few seconds, and ARVEX must never be slow.

## Usage breakdown (#962, #966)

- One local ledger line per call: time, source (`api`, `max`, `free`), job kind (`chat` or `work`), model, token counts, cost. No conversation text, only numbers. Git-ignored, capped in size.
- API cost comes from token counts and one price table. Max runs record Claude Code's own API-equivalent cost, so the report can say "the Max plan saved about $X". Free models cost 0.
- **Money figures are private.** Dollars show only on the local page (127.0.0.1) and by voice. Daily reports in the public repo and the public office dashboard show shares only (percent of jobs per source).
- Built (#966): "how much have you used today / this week / this month?" (`arvex/skills/usage_report.py`), the
  private page `http://127.0.0.1:<port>/usage` and its JSON `/api/usage` (loopback Host and same Origin only),
  and `public_shares()` / `python -m arvex.usage --shares [today|week|month]` for a public report line such as
  "Brain sources today: API 60% · Max 30% · Free 10%".

## On/off switches (#963)

- Settings: `ARVEX_SOURCE_API`, `ARVEX_SOURCE_MAX`, `ARVEX_SOURCE_FREE`.
- Voice: "ARVEX, stop using the API", "start using the Max plan", "turn off free models", "which brains are on?". Kept across restarts.
- ARVEX never turns off its last working brain for live chat. Until the free backups exist, "stop using the API" explains that and keeps the API on.

## Max cap: never starve the office (#964)

The office on GitHub runs on the **same Max plan** (`CLAUDE_CODE_OAUTH_TOKEN` in the workflows). Max limits are shared, so ARVEX's work jobs come out of the office's budget.

- `ARVEX_MAX_JOBS_PER_DAY` (default 10) and `ARVEX_MAX_MINUTES_PER_DAY` (default 60), one Max job at a time.
- At the cap, or if Claude Code is signed out, missing or rate limited, the job falls back to the API and the log says why.
- If the office starts hitting its limits, lower the caps first (or say "stop using the Max plan").
- Built in `arvex/workbrain.py`: `work_brain(prompt, system=...)` uses the shared `WorkBrain` made at startup.
  The prompt goes on stdin, `--tools ""`, `--max-turns 1`, no session kept, `cwd` an empty `data/work_brain/`.
  Every started run (a failure or timeout too) writes one `max`/`work` ledger line; signed out backs off 30
  minutes and rate limited an hour. "How much Max plan is left today?" answers from the same count. #965
  moves the callers over.

## Check the terms first

Before `ARVEX_SOURCE_MAX` is turned on, someone must read Anthropic's **current** terms for using a Claude subscription with Claude Code this way (one person, their own PC, automated `claude -p` runs started by their own assistant). Terms and limits change, so check them at the time, not from this note:

- [Consumer Terms of Service](https://www.anthropic.com/legal/consumer-terms)
- [Usage Policy](https://www.anthropic.com/legal/aup)
- The Claude Code docs and help centre pages on using Claude Code with a Pro or Max plan

The Max source therefore ships **off by default**. If the terms don't allow it, it stays off and work jobs use the API and free models.

Personal use only: Max output is for Dilshan's own earning work. ARVEX itself is never sold, and the Max plan never runs jobs for anyone else.

## Safety

- The Max runner reuses the Claude Code job rules (#72): fixed argument list, the prompt is never a flag, no `claude.cmd` shim, `clean_env()` so none of ARVEX's keys reach the child.
- Work runs are text only: no tools, no web, no file edits. Output is untrusted data.
- Every outside call has a timeout.

## Tickets

| # | Ticket | Depends on | ETA |
| --- | --- | --- | --- |
| 1 | #961 This plan | | 2026-10-28 |
| 2 | #962 Usage ledger per source | #961 | 2026-10-29 |
| 3 | #963 On/off switch per source, settings and voice | #962 | 2026-10-30 |
| 4 | #964 Work brain on the Max plan, with a cap | #962, #963 | 2026-10-31 |
| 5 | #965 Move shop, Shorts, YouTube ideas, summaries onto the work brain | #964 | 2026-11-01 |
| 6 | #966 Usage breakdown in reports, dashboards and by voice | #962 | 2026-11-01 |
| 7 | #967 Beginner chart report and on/off guide | all above | 2026-11-02 |

Earning tickets (#853, #854, #838) keep priority over this track. #223 (monthly Claude cap) builds on the #962 ledger.

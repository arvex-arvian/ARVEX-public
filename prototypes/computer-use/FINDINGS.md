# Computer-use spike: findings (#75)

**Status: built, not yet run on a real PC.** The runs need Dilshan at the Windows machine with a real API key, so every
result below is still empty. Fill in the table from `results.json` after the three runs, then decide go / no-go.

**Recommendation: pending the runs.** Go if all three tasks work in at most 10 steps, and a task costs well under USD 0.50.

## How to run

```
pip install -r requirements.txt     # in a venv, spike-only deps
set ANTHROPIC_API_KEY=...           # or put it in .env (git-ignored)
python run.py notepad               # then calc, then darkmode
```

Close mail, chat and banking windows first: screenshots go to the Anthropic API. Esc stops a run (exit code 2).

## Setup used

- Model `claude-sonnet-5-5` (override with `ARVEX_MODEL`). Tool `computer_toolset_20260801` on the Claude API, no beta
  header, no display size (checked in the computer use docs). `computer_20251124` / `computer_20250124` are rejected by
  Claude 5.5+ models on the Claude API. The block `name` is the action (`left_click`, `type`, ...).
- Screenshots downscaled to at most 1568 px on the long edge. Model coordinates are scaled back in `screen.to_real`.
- Limits: 20 steps, 120 s, USD 0.50 per task. Action allow-list in `screen.py` (no Esc, Alt+F4, Win+R, drag, right or
  double click; typed text up to 200 characters).
- Price used: USD 3 / 15 per million input / output tokens for Sonnet 5.5. **Unverified assumption**: check the pricing
  page and write the date here before trusting the cost column.

## Results

| Task | Worked? | Seconds | Steps | Input / output tokens | Est. USD |
| --- | --- | --- | --- | --- | --- |
| notepad | | | | | |
| calc | | | | | |
| darkmode | | | | | |

Real resolution, scaling and monitor count: _fill in_.

## Failure modes

Expected, to confirm or cross out on the real run: wrong click from DPI scaling or a second monitor; the Start menu
search picking the wrong result; loops that re-screenshot without progress (the step cap stops them); Settings layout
differing by Windows version. Add what actually happened.

## What a real build (#77) would need

- An approval step before acting (read the task back, wait for "yes"), plus a spoken "on it" and the thinking state on
  the face, since each step is a 3 to 8 s round trip.
- Voice commands: "ARVEX, do X on screen" to start, "ARVEX, stop" to cancel at once (same kill switch as other tools).
- A registered tool with the `strong confirm` tier, the same action allow-list, step / time / cost caps, and screenshots
  never saved by default.

# Veo / Flow handover (#1064, #1109)

How ARVEX turns an approved Short storyboard into video clips. Part 1 is the free storyboard (#1064). Part 2 is the Flow clip chain (#1109), a capped test.

## 1. Storyboard (free)

"Storyboard a Revo Short about ..." writes the script and one Veo prompt per spoken line, draws a still per shot, and waits for your OK ("approve the storyboard", or the OK button on the phone). The OK is tied to the exact files: any later change makes it stale. No Flow, no credits.

## 2. Flow clip chain (#1109)

**Status: built and tested against a fake Flow page only. The page steps have never run on the real Flow site.** The first real run is the real test; the results go in the box at the bottom.

### Method

1. Model **Veo 3.1 Lite**, 8 seconds, 9:16, **1 output per prompt**. Cost per clip (non-subscriber, from third-party summaries of Google's pricing, not Google's own page): Lite 10, Fast 20, Quality 100 credits. Free accounts get 50 credits a day, unused ones don't roll over. So 5 Lite clips = 40 seconds. Fast covers only 2 clips (16 s), Quality none. If Flow makes 2 outputs per prompt the cost doubles, which is why outputs are pinned to 1.
2. Clip 1 is made from the shot's prompt alone. Clip N+1 uses the **last frame of clip N** as its start image ("Frames to Video"). The frame is grabbed locally with ffmpeg (`-sseof -0.1`) as a PNG, `clips/shot-NN-last.png`, and fed back through Flow's file input. Only a file inside the Short's `clips/` folder can be attached.
3. Before the first clip ARVEX reads the credits and the cost shown in Flow, says the plan and waits for a spoken "go ahead". The cap is the smallest of: the balance Flow shows, `ARVEX_FLOW_DAILY_CREDITS` (never above 50) minus what `flow_log.json` already spent today, and what the plan needs. It is checked again before every clip, together with the storyboard OK and the cost.
4. The steps are fixed (no model drives the page). A payment dialog, a sign-in page or a human check stops the run without a click. A failed or timed-out clip (6 minutes) is never retried, and counts as spent. A shot with a row in the ledger is never made again on its own; delete its row from `flow_log.json` to allow it.

### Files in the Short's folder

- `clips/shot-NN.mp4`, `clips/shot-NN-last.png`
- `flow_log.json`: one row per shot: `shot`, `state` (`started`, `ok`, `failed`), `cost`, `credits_before`, `credits_after`, `seconds`, `at`
- `flow_report.md`: clips made, length, credits, time, why it ended and a continuity line per join. The joins say "not checked" until someone looks (or the automatic vision check from the follow-up ticket exists).

### Known risks

- **Selectors are unverified.** They are all in one table in `arvex/youtube/flow_driver.py` (`SEL`). When Flow changes, a failed lookup stops the run with "Flow's page has changed" and nothing else happens.
- Some sources say free users can be blocked around 01:00 to 04:00 Melbourne time. A daytime run avoids it.
- A frame taken from a frame can drift or pick up compression artefacts; a visible watermark would carry into the next clip. Check `clips/shot-NN-last.png`.
- Automating Flow on your own account is low risk at this pace (one run a day), but Google's terms on automated use aren't clear-cut. ARVEX never signs in for you, never sees your password, and never tries to get past a CAPTCHA.

### Try it on the real PC

1. Sign in to Google once in ARVEX's own Chrome (`ARVEX_CHROME_DIR`), open `https://labs.google/fx/tools/flow` and check you can make a clip by hand.
2. Approve a Revo storyboard ("read me the storyboard", then "approve the storyboard").
3. Say "how many Flow credits are left". If it says it can't read the credits or the cost, the selectors need fixing; that costs nothing.
4. Say "make the clips for the storyboard", listen to the plan, say "go ahead".
5. Watch the first clip. Say "stop the clips" if anything looks wrong.

### Result of the first real run

Not run yet. Fill in: clips made, credits per clip, total time, continuity per join (same car, colour, lighting), anything Flow did differently from the steps above.

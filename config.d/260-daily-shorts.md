
## Daily Shorts (#1850)

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_DAILY_SHORTS` | (blank = off) | `1` adds the autopilot's two daily Short jobs (7:30 and 8:30 AM) and lets "two Shorts a day for Nova" turn daily Shorts on for one channel, "stop the daily Shorts" turn them off. The channel is kept in `data/autopilot/daily-shorts.json` across a restart. Each run makes the next missing one of today's two through the free path (Edge voice, stock clips, ffmpeg; no Veo or Flow) and waits for your OK; nothing uploads without it. "Skip the Short today" skips both, and more than 5 items waiting for your OK holds them back. |
| `ARVEX_DAILY_SHORTS_SLOTS` | `12:00,19:00` | The daily channel's two posting slots, A and B, in Melbourne time. Two approved daily Shorts go public on A and B of the same day (the earliest free slot at least an hour away). "move Nova A to 1 PM" or "move Nova B to 8 PM" changes one and is kept in `shorts-settings.json`. Revo keeps its own A/B slots. While daily Shorts are on, the plain autopilot Short (3 to 5 a week) makes nothing, so the OK queue doesn't double. |

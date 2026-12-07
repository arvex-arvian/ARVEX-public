## Reminders

| Setting | Meaning |
| --- | --- |
| `ARVEX_TIMERS` | `0` turns timers and alarms off (no tools, no voice commands, no ring on the face). On by default. They live in memory only and are gone after a restart. Alarms are sent as urgent, so quiet hours never hold them. |
| `ARVEX_YOUTUBE_DIR` | Where Short scripts are saved. Default `data/youtube` (git-ignored). Scripts stay on this PC. |
| `ARVEX_YOUTUBE_LONG` | `0` turns Nova's weekly long video off ([design](design/youtube-shorts.md#long-videos-1114)). On by default. Drafts go in `<ARVEX_YOUTUBE_DIR>/nova/long/` (default `data/youtube/nova/long/`), at most 20, none deleted. Needs ffmpeg, Playwright (`requirements-browser.txt`) and Edge or Chrome; without them the first request says so and the skill turns itself off. Nova's picture for the corner is `data/private/characters/nova/host.png` (git-ignored); without it a Nova badge is drawn. Nothing is uploaded. |
| `ARVEX_REMINDERS` | `0` turns reminders off. On by default. They are kept in the local database (`ARVEX_DB_PATH`). When you are away from the PC, the notifier may send a reminder's words to your phone. |


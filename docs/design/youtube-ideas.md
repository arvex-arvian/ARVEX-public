# YouTube Shorts ideas (#841)

One skill, `arvex/skills/youtube_ideas.py`. No change to `assistant.py`, `main.py`, `brain.py` or the face. Part of epic #838.

## Pieces

| Piece | What it does |
| --- | --- |
| `YoutubeIdeasSkill` | `match()` (strict, anchored, no I/O) and `run()`; the spoken wording lives in module constants |
| `IdeaStore` | `data/youtube/ideas.json`: load, dedupe, save, set status. Blocking, so it runs in `asyncio.to_thread` behind one lock |
| Sources | `IdeaSource = Callable[[], Awaitable[list[Seed]]]`. `changelog_source` (newest 3 releases of `CHANGELOG.md`, bold names under `### Added`) and `rss_source(urls)`. The YouTube search/analytics source (#840) is one more entry in `YoutubeIdeasSkill.sources` |
| Generator | `Generate = Callable[[str, str], Awaitable[str]]`. By default one `beta.messages.create` call with the brain's client and model, no tools, no history, text passed through `REDACTOR` |

## File

`{"version": 1, "ideas": [...], "last_list": [...], "last_touched": null}`. Each idea has `id` (`yt-0001`, counting up, never reused), `title`, `hook`, `source`, `status` (`new`, `picked`, `made`, `posted`, `skipped`) and `created` (ISO date). Written to `ideas.json.tmp`, then `os.replace` (one retry after 0.2 s for Windows). A corrupt file is renamed to `ideas.json.bad-<stamp>` and a new one started. Later script/voiceover tickets call `IdeaStore.set_status(id, "made" | "posted")`.

## Flow

"Give me Short ideas": yield a filler line, read the file, gather the sources in parallel (each 5 s at most; a failure is skipped), ask Claude (12 s), drop titles that match an existing one (`key()`: case and punctuation ignored). With fewer than 5 new, ask once more (8 s) with the rejects added to the "already used" list. Save, then read the whole list out as one piece. Worst case is about 26 s, under the 30 s skill cap.

If Claude is missing, fails, times out or returns something that is not a JSON array, ARVEX says one line and saves nothing. If the save fails, the list is read anyway with a note that it cannot be picked later.

"Skip that idea" acts on the last picked idea, or on the only idea of a one-idea list. Right after a longer list it asks "Which one?" and changes nothing. A new list forgets the old pick.

## Safety

- RSS is opt-in (`ARVEX_YT_FEEDS`, empty by default), `https://` only, at most 5, 4 s per feed, no redirects, 512 KB cap, feeds that declare entities are refused.
- Seed text (feed titles, changelog lines) goes to Claude wrapped as `<untrusted_content>` and is never spoken. The call has no tools; the output is only stored and read aloud, with titles cut to 15 words and hooks to 25.
- Only the changelog, past titles, feed titles and (#1118) up to 3 "did well" and 3 "did poorly" titles of the signed-in channel's own Shorts go to Claude. Titles pass `clean_title`, are cut to 120 characters and wrapped as `<untrusted_content>`. No view counts, watch time, retention, subscriber numbers, video IDs, channel IDs or dates are sent. No audio is involved.

## Stats (#1118)

`stats_source` is one more source in the 5 s budget. `recent_shorts` (in `arvex/youtube/analytics.py`) answers from the 10-minute `CACHE`, then from `insights.json` if under 24 hours old (and it has a `channel_id`), else makes one fetch and rewrites the file. A slow fetch is shielded: it finishes in the background and fills the cache for the next request. "Did well" titles are seeds labelled `stats` (so an idea can be sourced `stats`); "did poorly" titles are a separate "Did poorly" block, never a seed. A channel's stats are used only when `YOUTUBE_CHANNEL_ID_<NAME>` equals the signed-in channel. Read-only: no new host and no new scope. `ARVEX_YT_IDEAS_STATS=0` drops it.

## Cost

One call per request (two at most), about 3k tokens in and under 700 out, on the main model. Pick and skip cost nothing. If it adds up, point `generate` at `summary_model` (Haiku).

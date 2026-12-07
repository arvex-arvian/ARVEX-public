# arvex/skills/ (part 4 of 4: TV to YouTube)

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

## TV
- `tv.py` (181): the TV by open protocols only: Wake-on-LAN, DIAL apps, UPnP volume.
- `_tv_base.py` (83): fixed settings, spoken lines, the adapter interface and address checks.
- `_tv_lan.py` (114): the LAN adapter's calls and its cache.
- `_tv_tools.py` (82): what each TV tool says and does.
- `_tv_upnp.py` (183): discovery, HTTP, SOAP, URL check and XML helpers.
- `_tv_voice.py` (64): the fast path from a short TV command to a tool, without Claude.

## TV duck
- `tv_duck.py` (100): turns the show down while we talk.

## TV screen
- `tv_screen.py` (94): alerts on the TV by voice, no Claude.

## Usage report
- `usage_report.py` (79): what ARVEX's thinking cost today, this week, this month.

## Vocabulary
- `vocabulary.py` (129): teach ARVEX words and fix-ups by voice.

## Voice check
- `voice_check.py` (148): tests ARVEX's own voices at start and hourly, warns if one is gone.

## Voice enrol
- `voice_enrol.py` (153): "learn my voice": a guided enrolment screen on the face.
- `_voice_enrol_screen.py` (157): face messages, clicks and spoken commands of that screen.
- `_voice_enrol_steps.py` (153): record the lines, save once, test "Hello ARVEX".

## Voice lock
- `voice_lock.py` (89): voice lock status, on, for everything, off.

## Voicegate
- `voicegate.py` (113): "only listen to enrolled voices": who was ignored, anyone or only me.

## Watch
- `watch.py` (175): watchers ("tell me when the download finishes").
- `watch_feed.py` (156): keeps the HQ watch feed running.

## Web
- `web.py` (168): open or search a website by voice.
- `_web_browser.py` (98): the default browser or a Chrome window, and the open steps.
- `_web_phrases.py` (71): spoken phrases and how they are matched.
- `_web_run.py` (55): the tool list, running a matched request and its gate.
- `_web_sites.py` (101): the fixed site table, host allow-list and URL checks.
- `_web_tool.py` (85): the `open_site` tool and its screen argument.

## Weekly Shorts
- `weekly_shorts.py` (188): the weekly free Shorts batch.
- `_weekly_shorts_batch.py` (115): time limit per Short, planning call and saving.
- `_weekly_shorts_one.py` (126): one Short from script to the final-OK queue, and the push.
- `_weekly_shorts_text.py` (160): lines, prompts, phrases, batch result and status line.
- `_weekly_shorts_voice.py` (89): voice commands and the autopilot's guard.

## Why slow
- `why_slow.py` (75): "why are you slow?" and what is slowing ARVEX down.

## Window trails
- `window_trails.py` (96): turns the particle trail on the face off and on.

## Windows
- `windows.py` (176): switch, minimise and arrange windows by voice.
- `_windows_desk.py` (198): the window actions shared by voice and tool.
- `_windows_match.py` (106): phrase matching.
- `_windows_text.py` (105): fixed lines, patterns and helpers.
- `_windows_tool.py` (146): the `arrange_windows` tool and the gate both paths use.

## YouTube auth
- `youtube_auth.py` (157): connect, check and disconnect YouTube.
- `_youtube_auth_account.py` (98): the token store, status and disconnect.
- `_youtube_auth_said.py` (31): what it says, and the grant it keeps.

## YouTube banners
- `youtube_banners.py` (194): make, show and pick channel banners.
- `_youtube_banners_jobs.py` (116): the drawing job, preview page and notes.
- `_youtube_banners_words.py` (39): what it says and listens for.

## YouTube comments
- `youtube_comments.py` (187): new comments, reply drafts and sending them.
- `_youtube_comments_check.py` (157): the "any new comments?" check, Claude sort, reading drafts.
- `_youtube_comments_guides.py` (95): fetch, hold and GUIDE drafts.
- `_youtube_comments_lines.py` (107): drafts, batch, confirm-gate tool and count lines.
- `_youtube_comments_words.py` (80): files, timeouts, lines, sorting prompt and phrases.

## YouTube crosspost
- `youtube_crosspost.py` (180): which live Shorts still need cross-posting, marked by hand.

## YouTube ideas
- `youtube_ideas.py` (169): Short ideas: give ideas, use one or skip one.
- `youtube_ideas_chat.py` (188): setup, matching, pick and skip.
- `youtube_ideas_feeds.py` (99): the seed sources, the changelog and feeds.
- `youtube_ideas_make.py` (91): the autopilot's Short and the Claude call.
- `youtube_ideas_prompt.py` (72): building the prompt and reading Claude's answer.
- `youtube_ideas_store.py` (152): the seed, stats and idea records and their store.
- `youtube_ideas_words.py` (103): settings, spoken lines and prompt text.

## YouTube long video
- `youtube_long.py` (175): Nova's weekly long video.
- `_youtube_long_files.py` (122): draft folders, the chapters line and the job's parts.
- `_youtube_long_job.py` (148): starting the background job and status answers.
- `_youtube_long_render.py` (61): wait for idle, scenes, assembly and the ready push.
- `_youtube_long_review.py` (74): the guided "review the long video" session.
- `_youtube_long_text.py` (64): settings, phrases and spoken lines.
- `_youtube_long_voice.py` (76): setup, phrases and the job's wrapper.

## YouTube options
- `youtube_options.py` (176): options A to C for the newest Short, pick or change one.

## YouTube postcheck
- `youtube_postcheck.py` (57): "did today's uploads go live okay?".

## YouTube review
- `youtube_review.py` (180): review and approve a Short, read the credits.
- `_youtube_review_lines.py` (36): the checklist card rows and the credits line.

## YouTube stats
- `youtube_stats.py` (181): channel numbers by voice and the report.
- `_youtube_stats_spoken.py` (106): what the stats skill says aloud.

## YouTube upload
- `youtube_upload.py` (172): upload an approved Short by voice.
- `_youtube_upload_send.py` (161): the final-OK yes, sign-in, sending and the "it's up" note.
- `_youtube_upload_words.py` (122): what it says and "what's ready to upload?".

## YouTube visuals
- `youtube_visuals.py` (163): visuals for a Short: stock, recorded lines, the edit.
- `youtube_visuals_words.py` (49): commands and the spoken report.
- `youtube_visuals_work.py` (98): making clips, recording a line and the edit step.

# arvex/youtube/ (part 1 of 2)

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

`arvex/youtube/` makes ARVEX's YouTube Shorts and long videos: script, voice, visuals, edit, review, upload and the
numbers afterwards. Part 2 is [arvex-youtube-2.md](arvex-youtube-2.md).

## Package
- `__init__.py` (5): marks the package; its docstring describes the visuals step of a Short.

## Analytics
- `analytics.py` (168): weekly channel numbers and progress towards the Partner Program.
- `analytics_cache.py` (77): the shared numbers cache and the week's best and worst Shorts.
- `analytics_numbers.py` (63): pure number sums used by the analytics.
- `analytics_report.py` (137): writes the insights file and the dated channel report.
- `analytics_types.py` (97): analytics errors, data shapes and the client interface.

## Banners
- `banners.py` (186): channel banners for Nova, Byte and Revo made from photos on the PC.
- `banners_draw.py` (177): draws the banner options: size, safe area, layouts and the image file.
- `banners_files.py` (101): where banner photos and saved options live, and the local preview page.

## Channels
- `channels.py` (98): the three Shorts channels with their character, default template and posting slot.

## Characters
- `character.py` (151): the AI character's videos: profile, script rules, line cards and post pack.
- `character_cards.py` (95): the character's poses and the line cards shown on screen.
- `character_profile.py` (164): the character's public profile, script limits and prompts.
- `character_rules.py` (131): the rules a character script must keep, and its recent history.
- `character_script.py` (125): the character script's shape and reading Claude's reply into it.
- `characters/__init__.py` (1): marks the folder of public character profiles.
- `characters/byte.json` (28): Byte's public profile.
- `characters/revo.json` (22): Revo's public profile.

## Comments
- `comments.py` (94): YouTube comments: sorting them and checking reply drafts.
- `comments_google.py` (134): the real YouTube comments client.
- `comments_store.py` (69): the comment lists saved on the PC.
- `comments_types.py` (70): a comment's shape, the client interface and a fake for tests.

## Cross-posting
- `crosspost.py` (181): builds a Reel and TikTok pack for each live Short, posted by hand.
- `crosspostpack.py` (91): what a pack holds: caption, files and its `crosspost.md` text.

## Cut (Sunday Short from the long video)
- `cut.py` (120): makes the Sunday Short by cutting a tip out of the week's long video.
- `cut_find.py` (93): finds the week's long video and its sentences.
- `cut_make.py` (178): cuts the chosen part into a Short.
- `cut_model.py` (130): names, prompts and data shapes of a cut.
- `cut_pick.py` (117): asks Claude which tip to cut.

## Dialogue
- `dialogue.py` (40): the two-voice dialogue Short: cast, voices and who says each line.

## Edit (one finished `short.mp4`)
- `edit.py` (182): joins clips, voiceover and burned-in captions into the final Short.
- `edit_captions.py` (141): caption looks for each style template.
- `edit_command.py` (169): caption files, overlays and the ffmpeg commands.
- `edit_model.py` (109): edit names, limits, caption styles and result types.
- `edit_script.py` (103): reads clips, lines, hook, template and speakers from the Short's folder.
- `ffmpeg.py` (54): runs the bundled ffmpeg with a time limit; tests use a fake.

## Flow (Google Flow clip chain)
- `flow.py` (175): one clip per storyboard shot, each starting from the last frame, within free daily credits.
- `flow_driver.py` (187): drives Flow in ARVEX's own Chrome with fixed steps.
- `flow_ledger.py` (122): Flow settings, errors, file names and the credit ledger.
- `flow_page.py` (159): what the Flow driver may read and click on the page.
- `flow_plan.py` (48): how many clips fit today's credits.
- `flow_report.py` (139): credits a run really used, and the run report file.

## Guide funnel
- `guide.py` (44): the "comment GUIDE" line and pinned comment that lead viewers to the guide.

## Long video (Nova's weekly video)
- `host.py` (171): Nova as the corner host, a picture that pulses while she speaks.
- `longedit.py` (159): puts scenes, host and voice into `long.mp4`, plus captions and description.
- `longscript.py` (166): the long script prompt, its parser and the problem check.
- `longscript_rules.py` (156): the rules a long script must keep.
- `longtext.py` (111): the description with chapters, the chapter check and captions.
- `longtimeline.py` (66): the timeline file with chapter times and step reveals.
- `longvoice.py` (186): Nova's voice, one take per chapter, joined into one file with word timings.

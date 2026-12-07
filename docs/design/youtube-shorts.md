# YouTube Shorts pipeline (design for #839)

Part of epic #838. This note, `arvex/youtube/policy.py` and its tests are all that exists today. Nothing imports the package yet.

## Pipeline

Steps 1 to 6 run as one background job (`arvex/jobs.py`) at below-normal priority, only while ARVEX is idle, and leave the face idle.

| # | Step | Free tool | Built by |
| --- | --- | --- | --- |
| 1 | Idea (told the last 20 topics) | Claude, small model | ai-engineer |
| 2 | Script and sources, in the channel style | Claude | ai-engineer, conversation-designer |
| 3 | Voice | ARVEX's own TTS (stock voice) to WAV | voice-engineer |
| 4 | Visuals | ffmpeg `gdigrab`, Pillow cards and thumbnail, Pexels b-roll, YouTube Audio Library music | automation-engineer |
| 5 | Edit: 1080x1920, 30 fps, H.264/AAC, captions burned in (words from `script.md`, timings from faster-whisper) | ffmpeg | voice-engineer, backend-developer |
| 6 | Policy check | `arvex/youtube/policy.py` plus a runner over the manifest | backend-developer |
| 7 | Review (#845) | ARVEX face | frontend-developer |
| 8 | Upload (`arvex/youtube/upload.py`, "upload the Short"): resumable `videos.insert`, always `private` plus `publishAt`, `containsSyntheticMedia` always true, approved Shorts only, after a spoken yes | YouTube Data API | integrations-engineer |
| 9 | Analytics: weekly report | YouTube Analytics API | integrations-engineer |
| 8a | The autopilot's Short (#974) runs steps 1 to 5 on its own (a screen line becomes a title card, since nobody is there to record it) and ends as "upload the new Short" in the final-OK queue (#976). A yes after the review starts step 8 for that Short in the background; a yes before it opens the video and leaves the upload to "upload the Short". Never from the phone | `arvex/autopilot/jobs.py`, `skills/youtube_upload.py` | backend-developer |
| 10 | Comment drafts: Claude drafts, Dilshan OKs each reply at CONFIRM tier | `commentThreads.list` | integrations-engineer, ai-engineer |

## Files

All under `data/`, which is git-ignored.

```
data/youtube/<channel>/
  channel.toml          settings
  drafts/<id>/          script.md, manifest.json, voice.wav, short.mp4, thumb.png, meta.json
  approved/<id>/        the approved queue
  uploaded.jsonl
  analytics/<date>.json
  comments/drafts.jsonl
data/youtube/music/     Audio Library tracks downloaded by hand, each with a licence note
```

- `manifest.json` lists each asset with its source and licence, and each claim with its source. The auto checks read only this file.
- A channel slug is lowercase letters, digits and dashes, at most 40 characters. It is validated and never built from speech text.
- At most 20 unreviewed drafts per channel. At the cap the generator stops; it never deletes.
- The OAuth refresh token lives in Windows Credential Manager via `arvex/vault`. `token_key` names the entry, so no token file is on disk. #840 adds `ARVEX_YOUTUBE_CLIENT_SECRETS=` to `.env.example`; this PR adds no secret.
- Scopes: `youtube.upload`, `youtube.readonly`, `yt-analytics.readonly`; `youtube.force-ssl` for comment replies (#849, asked for by "connect YouTube" since 28 Oct 2026).

## Channel settings

A second channel is a new folder, with no code change. Start from `docs/examples/youtube-channel.example.toml`.

| Key | Meaning |
| --- | --- |
| `name`, `niche` | The first channel is `ai-tips`, "AI assistant tips" |
| `tone` | Calm, dry, British; one practical tip per Short |
| `length_seconds` | `[30, 50]`, about 75 to 125 words |
| `hook` | A rule for the first 3 s (8 words or fewer), not a fixed line, so `not_repetitive` can compare hooks |
| `end_line` | "That's the tip. Follow for the next one." Added word for word by the pipeline, never written by Claude |
| `posts_per_week` | 3 to 5, enforced on load |
| `publish_time`, `voice` | Stock voice by default; the clone of Dilshan's voice only if he chooses it |
| `token_key` | Credential Manager entry for this channel |
| `review_second_channel` | 2027-01-27: review adding a second channel after about 3 months of numbers |

Out of scope niches: AI drama or story channels and fake craft channels, which YouTube's inauthentic-content policy targets.

Script rules: hook, the tip in two to four short steps, one line on why it helps, the end line. Say keys the way they are spoken. No URLs aloud. Every factual claim needs a manifest source. Banned: "you won't believe", "stop scrolling", "game changer", "this changes everything", "hi, I'm ARVEX", "sir", film references.

## Policy checklist

`arvex/youtube/policy.py` holds `CHECKLIST` as plain data: `id`, `question`, `check` (`auto` or `needs_owner`) and `why`. #845 owns the result shape (`CheckResult(item_id, passed: bool | None, note)`; None means waiting for Dilshan).

| id | check |
| --- | --- |
| `real_value` | needs_owner |
| `not_repetitive` | auto (last 20 Shorts) |
| `licensed_media` | auto |
| `facts_sourced` | auto |
| `content_rules` | auto (#1025: our own cast, no real accounts, no money promises) |
| `synthetic_label` | needs_owner |
| `honest_title_thumbnail` | needs_owner |
| `no_private_info` | needs_owner (extra, because this niche shows Dilshan's screen) |

## Review and approval (#845)

`arvex/youtube/review.py` runs the auto checks and keeps the answers in the Short's own `review.json`;
`arvex/skills/youtube_review.py` is the voice side.

- "Review the Short" shows the checklist on the face (the list card, a tick per passed item) and says what the
  auto checks found. A failed auto check ends it there: the Short stays a draft.
- Then each `needs_owner` question, one at a time. Only a clear yes counts; a no, silence, stop or a new request
  keeps the draft. `no_private_info` is asked only when the Short has a screen clip.
- Last, "Approve it for upload?". A yes saves `status: approved` with a fingerprint of `script.json`,
  `credits.json`, the clips and the edited `short.mp4`. If any of them changes later, the approval no longer
  counts (`approved_shorts(root)` is the upload queue and skips it).
- Auto checks: `not_repetitive` compares the hook (word overlap 0.6 or more) and the topic with the 20 Shorts
  before it; `licensed_media` needs a `credits.json` entry with a licence and link for every stock clip
  (screen, face and title clips are ARVEX's own); `facts_sourced` needs an http(s) link for every fact in
  `script.json`; `content_rules` (`policy.content_problems`) fails a script whose `speakers` aren't Revo, Nova,
  Byte or USER, that names an @handle or a source account from `docs/earning/style-library.md`, or that promises
  money ("make you rich", "earn $X a day", "guaranteed income" and similar). It reads the saved `script.json`, so
  a hand edit can't get past it. The script writer runs the same check before saving (one fix pass).

## Preview and options (#1052)

Every new draft carries three openings, `options` A, B and C in `script.json` (each a `hook` of 8 words or fewer
and a `title` of 1 to 60 characters), from the same Claude call as the script. They pass the hook-length and
channel-rule checks like the script; still missing or broken after the one fix pass, the draft fails ("Nothing
saved"), the autopilot's too. Until a pick, `hook` is option A's and `title` is `null`.

- **The pick:** `arvex/youtube/preview.py` `choose(folder, letter)` copies that option's hook and title into
  `script.json`, then writes `choice` and `chosen_at` to `review.json`. The fingerprint changes, so any earlier
  approval is stale. A per-folder lock (`review.folder_lock`) keeps the phone and the voice review apart, and
  `Review.save()` keeps `choice` and `changes` as they are on disk.
- **The gate:** `Review.approve()` and `Review.approved()` refuse a Short with no `choice`, missing or broken
  `options` (every Short from before #1052), or a `hook`/`title` that no longer matches the pick (a hand edit).
  The upload queue, the upload itself and the autopilot's OK all go through `approved()`. "Review the Short"
  and "upload the Short" say "Pick option A, B or C first." A pick changed during a review keeps it a draft
  (`approve(expected)` checks the letter under the folder lock). A Short already uploaded can't be picked again.
- **Stale voice and video:** the autopilot voices and edits option A straight after the draft. A pick that changes
  the hook after that leaves `voice.wav`, `words.json` and `short.mp4` saying the old one, so `media_matches`
  (the words in `words.json` equal the script's spoken words, and `short.mp4` is newer than `words.json`) is part
  of `approve()` and `approved()`. "Review the Short" says to make the voiceover and put the Short together again,
  and the preview hides the old captions and video until then.
- **Change notes:** `review.json` `changes` keeps the last 5 (`{at, note, from: voice|phone}`, 500 characters
  at most). Nothing is redrafted, the note is never logged or sent to Claude.
- **The upload title** is the picked `title` plus " #Shorts" (the topic for a Short without one).
- **Phone routes** (`arvex/phone.py`, all behind the pairing token, `Cache-Control: no-store`):
  `GET /api/shorts/{id}` (the preview JSON, built on the PC from `script.json`, `words.json` and
  `credits.json`), `GET /api/shorts/{id}/video` (`short.mp4` only, Range works, 60 MB cap),
  `POST /api/shorts/{id}/choice` `{"choice": "B"}` and `POST /api/shorts/{id}/changes` `{"note": "..."}`. The id
  must be a `<date>-<slug>` folder directly under the Shorts folder; anything else, and any symlink, is 404 with
  one body. One pick or note per phone every 2 s, none while paused. A tap can only make an approval stale.
- **The page** `web/phone/preview.js` opens from `#short=<id>`: the three tiles, a status strip ("Picked B · not
  approved yet"), the video as a blob (the token stays in the header), muted and never autoplayed, the script,
  captions, credits and AI label, and "Ask for changes". There is no approve button.
- **The push:** after a new draft is saved, one `notify(..., budget="shorts")` (6 an hour, ntfy first): "Byte
  Short ready: password managers. Pick A, B or C." plus `https://<ARVEX_PHONE_HOST>/#short=<id>` when that is
  set. Channel, topic and link only. `shorts/pushed.json` stops a second push for the same Short within 10
  minutes, across restarts.
- **Voice** (`arvex/skills/youtube_options.py`, no Claude call): "read me the options", "go with option B"
  (CONFIRM tier, asks "Use option B for ...?"), "pick B" and "B please" only while the newest Short has no pick,
  "change the Short: ...", "show me the preview" (the link on the face's list card).
- `channel` comes with slice 1 (#1048); until then the page and the push say "no channel" or leave it out.

## Style templates (#1025)

`arvex/youtube/styles.py` reads `docs/earning/style-library.md` at run time: every `## T<n>. <name>` heading
with its `- **Label:** text` bullets is a template (a new `## T4.` needs no code). A missing or broken file
means no templates, and Shorts work as before. "Use template T3" (or "write a Short about X in template T1")
puts the template's hook, beats, structure, edit, captions, CTA and "our versions" bullets into the user
message, fenced as data and capped at 1500 characters; the `Source:` lines (other people's accounts) are never
sent. `script.json` gets `template` (`null` without one), `shot_seconds` ([lo, hi] from the Edit bullet, `null`
for no hard cuts) and `speakers`. The edit step picks the caption look from `template` (T1 boxed line at the
top, T2 huge capitals in the centre, T3 word-by-word headline at the top left; anything else keeps today's
look), never changes clip spans, and adds a note when the cuts average well off `shot_seconds`.
- "Read me the credits" names the Pexels photographers; the links are in `credits.md`. "Is the Short approved?"
  answers from `review.json`.

## Sunday cut (#1115)

`arvex/youtube/cut.py` turns the week's long Nova video into an ordinary Short folder, so review, preview, the push,
the OK queue and the upload are unchanged. `arvex/skills/nova_cut.py` is the voice side, and the autopilot's
`nova_long_cut` job (Sunday 9 AM, PC local time) calls it. Plan A: 0 Veo credits, nothing filmed, no new voice.

- **Contract with the long video (#1114), read only**, from `data/youtube/nova/long/<date>-<slug>/`: `long.mp4`
  (1920x1080, 30 fps, no burned-in captions), `words.json` v1 on its clock, `timeline.json` v1
  (`chapters: [{title, text, start, end}]`, whose texts hold the same words as `words.json`), `script.json` facts with a
  `chapter` index, and `uploaded.json` (`video_id`, aware `publish_at`), written by the long-video upload follow-up. A
  `timeline.json` or `words.json` that doesn't fit is spoken ("The long video has no usable chapters") and nothing is cut.
- **Pick:** the chapters' sentences go to Claude numbered, as data; it returns sentence numbers and the A to C
  options. `pick_problems` needs 30 to 59 spoken seconds, one chapter or two neighbours, no opening link word, whole
  options with hooks of 8 words or fewer, and the channel rules (own characters, no money promises). One fix pass,
  then "nothing saved".
- **Cut:** 0.15 s before the first word to 0.25 s after the last, never into a neighbouring word, on the 1/30 s grid;
  30 ms audio fades; `words.json` re-based to 0. The picture is the full 16:9 frame in a 1080x608 band over a darkened,
  blurred, filled copy of itself: no centre crop. Folder `<date>-nova-cut-<slug>`; `script.json` has `kind: "cut"`,
  `hook_on_screen: true`, `channel: "nova"`, `template: "T2"` and `cut_from {id, start, end, video_sha256}`.
- **Edit:** the hook is text in the upper blurred band for 2.5 s; T2 captions sit in the lower blurred band
  (Alignment 2, MarginV 330) so the scene's own text stays clear. The video must be newer than `script.json`
  (`review.media_matches`), so picking a different option leaves it stale until "edit the Short".
- **Gates:** `review.cut_blocker` blocks approval and upload with "upload the long video first" until the long video's
  `uploaded.json` is valid, and when `long.mp4` changed since the cut. The description starts "Full video: <link>" and
  still ends with the AI note. The publish time is at least one hour after the long video's own, in Nova's slot. The
  preview page shows the pinned-comment text for Dilshan to post; nothing posts or pins it.
- **State:** the on/off switch is `sunday_cut` in `shorts-settings.json`. A failed edit keeps the folder, and the next
  run finishes it; a video that already has its `short.mp4` is skipped.

## Comment replies (#849)

`arvex/youtube/comments.py` holds the `YouTubeComments` protocol, `FakeYouTube`, the link pre-sort, `check_draft()`
and the held list; `arvex/skills/youtube_comments.py` is the voice side.

- "Any new comments?": a comment with a link (or only emoji) is spam without a Claude call. The rest go in one
  Haiku call (`summary_model`, 8 s, forced `sort_comments` tool), scrubbed, cut to 500 characters and wrapped as
  untrusted. A missing or unknown category becomes spam. Drafts only for questions and praise, then checked in
  code: two sentences and 200 characters at most, no link, email, phone, date, money, promise, handle or emoji.
- Spam and rude are never read aloud or answered; they go to `data/youtube/held.json`. Nothing is deleted on
  YouTube.
- Five drafts are read at a time ("read the rest"). "Skip reply N" keeps the numbers. "Send those replies" asks
  "Post N replies on YouTube. Shall I go ahead?" (CONFIRM tier, voice lock), checks the batch wasn't replaced
  while asking, and marks each reply sent as soon as it posts, so a retry never posts twice.
- The batch is in memory only and replaced on every check. `PostRepliesTool` is never offered to Claude.
- `make_client()` returns None until the real adapter is wired to the #840 sign-in with the
  `youtube.force-ssl` scope (a follow-up ticket); until then ARVEX says YouTube isn't connected.

## "Comment GUIDE" funnel (#1123)

Each channel can offer a free guide in its pinned comment. The guide and its Gumroad or Payhip page are the earning
team's drafts; Dilshan publishes them and puts each link in the settings.

- **Settings:** `guide` in `data/youtube/shorts-settings.json`, one entry per channel: `{"url": "", "on": true}`.
  Only a plain `https://` link (no spaces, quotes or query, 200 characters at most) is kept; anything else is
  ignored with a log line naming the channel only. A file without `guide` loads with no links.
- **Pinned comment:** `arvex/youtube/guide.py`. A channel with a link and the funnel on gets its `question`, then
  "Comment GUIDE for the free step-by-step." on the next line, as one comment. No link or funnel off: the question
  alone, so ARVEX never promises a guide that isn't there. A cut keeps its "Full video: <link>" comment.
- **Preview, upload, post check:** the phone preview shows the whole comment (`pinned_comment`) with a copy button.
  The upload saves it as `comment` in `uploaded.json`, and the post check looks for that and pushes it whole
  ("Post and pin it in Studio: …"), so a later switch doesn't change what was planned. Older uploads without
  `comment` are checked as before. Nothing posts or pins the comment.
- **GUIDE comments:** `presort` sorts a comment that is just the word GUIDE (any case, punctuation or emoji, 40
  characters at most) as `guide`, with no Claude call. The reply is fixed, "Here you go: <url> Enjoy!", with the
  channel's own link; the channel comes from the video's line in `shorts/uploaded.jsonl`. `check_draft(text, url)`
  allows that one link, once, as a word of its own, and still rejects any other link. No link for the channel, or
  a viewer who already got a reply on that video (`data/youtube/guide-replied.json`, the newest 2000), means the
  comment is held with no draft. The link is never read aloud: the draft is read as "the Nova guide link".
- **Sending:** the same "send those replies" CONFIRM yes and voice lock. "Any guide requests?" drafts only the
  GUIDE comments and counts them per channel; those drafts count as heard, because the reply is fixed.
- **Voice:** "turn the guide comment off/on for Byte" (`arvex/skills/guide_funnel.py`), "what's Nova's guide
  link?" (set or not set, never the link itself).
- **Not here:** Instagram and TikTok replies and DMs, and sending anything without the spoken yes.

## Long videos (#1114)

Nova's weekly 5:00 to 8:00, 1920x1080 draft, built locally from free parts (no Veo, no paid service, no new key).
Nothing is uploaded; upload is a follow-up. Folder: `data/youtube/nova/long/<date>-<slug>/` with `script.json`,
`voice.wav`, `words.json`, `timeline.json`, `scene-NN.mp4`, `host/`, `long.mp4`, `captions.srt`, `description.txt`.
At most 20 drafts; none are deleted.

- **Job** (`skills/youtube_long.py`, `jobs.py`): scripting, voicing, length check, rendering n/N, assembling,
  checking, ready, then one push. It waits while ARVEX is not idle or asleep, ffmpeg and the browser run below normal
  priority (only the processes the browser started, never the face window), the face stays `idle`, and a rerun for
  the same topic reuses the folder and skips finished steps. A draft that fails a hard check (the voice outside 5:00
  to 8:00, a chapter under 10 s, the finished video's length or size) is rejected (`LongVideoRejected`): its
  `script.json` becomes `script.rejected.json` and `rejected.json` keeps why, so it is never resumed, holds no place
  in the 20, and the next request writes a fresh script with one line about the measured length in the prompt.
- **Script** (`longscript.py`): 3 to 12 chapters (`title`, `tool`, `steps`, `outro`), 700 to 1150 spoken words, a
  source for every tool, Nova only, the Shorts channel rules plus no affiliate or sponsor claims, and hard length
  limits for what each scene shows. One fix pass, then nothing is saved.
- **Voice** (`longvoice.py`): one Edge take per chapter joined with 0.6 s gaps. `timeline.json` is the one source for
  scene cuts, description chapters and captions. The length is checked straight after voicing, before the render:
  outside 5:00 to 8:00, or a chapter under 10 s, fails with a note.
- **Scenes** (`scenes.py`, `web/youtube/scenes/*.html`): Playwright drives the Edge on the PC in a temporary
  profile. Templates run no timers; the renderer seeks their paused Web Animations and screenshots only inside the
  motion windows (about a thousand frames for 8 minutes), holding the last frame between. Text goes in with
  `textContent` only, the page has a CSP, and every request except the template file and `data:` is aborted.
- **Host** (`host.py`): Nova's picture (`data/private/characters/nova/host.png`, or a badge) bottom right, 346 px,
  pulsing in four levels with the voice's loudness.
- **Assembly** (`longedit.py`): CRF 23, 2.5 Mbit/s ceiling, AAC 128k (about 160 MB for 8 minutes). The result must
  be 5:00 to 8:00 and under 300 MB (`LONG_VIDEO_MAX`), else the job fails and nothing is cut short. Description
  chapters are the chapter starts floored to the second, the first at `0:00`, each 10 s or more.
- **Review** (`review.py`): `ReviewKind` `LONG`. Automatic: `facts_sourced`, `content_rules`, `licensed_media`,
  `not_repetitive` (the last 20 long videos; same topic, or 60% of the tools). Dilshan's: `tools_tested`
  (`policy.LONG_OWNER_ITEMS`, never asked for Shorts), `real_value`, `synthetic_label`, `honest_title_thumbnail`. The
  approval is tied to `script.json`, `captions.srt`, `description.txt` and the SHA-256 of `long.mp4`.
- **Phone**: `GET /api/long/{id}` and `/video` (pairing token, `no-store`, Range, 300 MB cap), read-only: there is
  no POST route. The push is `Nova long video ready: <topic>. Have a look.` plus `https://<host>/#long=<id>`. The
  `#long=` page itself is a follow-up in `web/phone/preview.js`.

## Planned voice commands (a later skill, `arvex/skills/youtube.py`)

All are local matches with no Claude call.

- "ARVEX, what's on the YouTube checklist?" reads the seven questions.
- "ARVEX, change the posting pace to 4 a week" refuses anything outside 3 to 5, hears "for" as four, and says so when no channel exists.
- "ARVEX, change the channel's end line" is a guided session: read the current line, take the new one (12 words or fewer, no links), read it back, save on yes. The heard line is stored as data, never passed to Claude as instructions.

## Risks

- **Accidental public upload:** `videos.insert` publishes when no privacy status is set. Upload code must always send `private`, with a test.
- **Demonetisation:** mitigated by `not_repetitive`, `real_value`, the pace cap and Dilshan approving each Short.
- **Privacy:** no microphone (the voiceover is TTS). Screen captures can leak private info: Focus Assist on, a demo desktop, and `no_private_info`.
- **Licences:** Pexels needs no attribution but bans showing identifiable people in a bad light and implying endorsement.
- **Windows:** ffmpeg comes from `winget`; if missing, the skill turns off with one log line.
- **Rollback:** delete the package or a channel folder. A published Short is made private only with Dilshan's OK.

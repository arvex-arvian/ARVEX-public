# arvex/youtube/ (part 2 of 2)

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

Part 1 is [arvex-youtube-1.md](arvex-youtube-1.md).

## Plan and policy
- `plan.py` (74): a Short's folder and the per-line visual choices saved in it.
- `policy.py` (140): the policy checklist every Short must pass before Dilshan sees it.
- `policy_rules.py` (148): the channel content rules a script must keep.

## Post-upload check
- `postcheck.py` (186): after a Short goes public, compares the live video with what was approved.
- `postcheck_client.py` (94): the YouTube client the check uses.
- `postcheck_model.py` (112): names and data shapes of the check.
- `postcheck_said.py` (57): what the check says aloud and pushes to the phone.
- `postcheck_state.py` (85): the check's saved state.

## Phone preview
- `preview.py` (192): options A to C of a Short and the phone preview page.
- `preview_base.py` (63): safe Short ids and small file helpers.
- `preview_choice.py` (89): picking option A, B or C and keeping Dilshan's change notes.
- `preview_push.py` (84): phone links and push texts, at most one push per Short.

## Top 5 Shorts
- `rankcards.py` (138): draws the "Top 5" cards and turns them into silent clips.
- `ranking.py` (129): the countdown data a Top 5 Short carries.

## Screen clips
- `recorder.py` (82): screen recording with ffmpeg, video only, never audio, with a time cap.
- `redact.py` (142): hides private parts of a screen clip before it is saved.

## Render
- `render.py` (200): records full render quality so a squeezed copy is never uploaded.

## Review (approve step)
- `review.py` (186): runs the auto checks, keeps Dilshan's answers, approves only when all pass.
- `review_answers.py` (60): Dilshan's answers and the checklist results.
- `review_checks.py` (101): auto checks for a Short: not repetitive, licensed media, sourced facts, rules.
- `review_choice.py` (162): options A to C and cuts in the approve step.
- `review_long.py` (99): auto checks for a long video and the approval fingerprint.
- `review_model.py` (81): file names, limits, folder lock and result shapes of the review.

## Scenes (long video)
- `scenes.py` (169): one silent animated 1080p clip per chapter.
- `scenes_plan.py` (76): when each scene moves and what it shows.
- `scenes_priority.py` (47): lowers the scene browser's process priority on Windows.

## Script and settings
- `shotlist.py` (57): reads a Short's shot list, one shot per line with an optional hint.
- `signin.py` (76): gets the YouTube access from the "connect YouTube" sign-in.
- `slots.py` (176): Shorts settings changed by voice: voiceover voice and posting slots.
- `styles.py` (183): the Short style templates T1, T2, T3 and so on, read from the style library doc.

## Visual makers
- `stickman.py` (161): stickman scenes drawn locally, one short silent clip per line.
- `stock.py` (140): stock clips from Pexels only.
- `titlecard.py` (55): a tall title card drawn with Pillow and turned into a silent clip.

## Storyboard
- `storyboard.py` (135): a Short's free storyboard and its OK gate, one shot per line.
- `storyboard_shots.py` (135): checks, builds and reads storyboard shots.
- `storyboard_state.py` (122): reads a saved storyboard and its OK.

## Upload
- `upload.py` (172): uploads an approved Short, always private with a publish time.
- `upload_model.py` (75): upload names, errors and the upload body.
- `upload_session.py` (113): the resumable upload session and saved records.
- `upload_slots.py` (114): when an approved Short goes public.
- `upload_text.py` (78): title, description, upload log and channel.

## Visuals
- `visuals.py` (158): makes one clip per shot-list line, plus face and screen recordings.
- `visuals_credits.py` (44): the credits file and block for every outside clip.
- `visuals_make.py` (149): makes the title, stock and stickman clips.
- `visuals_plan.py` (69): reads which source each line uses, and the run report.

## Voiceover
- `voiceover.py` (194): the Short's voiceover in ARVEX's own voice, with word timings.
- `voiceover_assemble.py` (91): joins the spoken lines into one voice file and timings.
- `voiceover_audio.py` (108): reads, decodes and times the voiceover audio.
- `voiceover_voices.py` (74): which voices a voiceover can use, including the dialogue check.
- `words.py` (116): the word timings file the captions step reads.

## Weekly batch
- `week.py` (181): the week's plan: which Shorts, for which channel, on which day.
- `weekfolder.py` (57): the batch files inside each Short's folder and recent topics.
- `weekpick.py` (37): which templates and days each channel's weekly Shorts get.

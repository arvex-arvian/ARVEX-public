# arvex/ packages (part 2 of 3: freelance to shop)

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

Parts: [1](arvex-packages-1.md) (assistant_parts, autopilot, brain, browser, calls, config) ·
**2** (freelance, meetingport, notes, notify, providers, publish, shop) ·
[3](arvex-packages-3.md) (startup, tools, vault, watch).

## arvex/freelance/ (8 files, 775 lines)
The freelance worker: finds and scores gigs and drafts bids; Dilshan sends.
- `__init__.py` (1): marks the package.
- `bids.py` (134): fixed-price bid templates for Freelancer.com gigs.
- `gig_mail.py` (149): spots gig alert emails, reads the budget, turns text into a gig.
- `gig_score.py` (69): scores a gig 0 to 100 locally, with no call to Claude.
- `gig_store.py` (159): the saved scored gigs and the mail checks that fill them.
- `gigs.py` (53): finds and scores gigs from alert emails or pasted text.
- `legiit.py` (70): Legiit services, one a day: which is next and which are published.
- `offer.py` (140): what ARVEX offers as freelance work and the jobs it never takes.

## arvex/meetingport/ (10 files, 1,015 lines)
A virtual camera for Google Meet showing Dilshan's webcam or ARVEX's face, with his mic muted while ARVEX covers.
- `__init__.py` (11): marks the package and describes it.
- `face.py` (198): ARVEX's particle face drawn with numpy for a 16:9 meeting frame.
- `face_shape.py` (77): the meeting face's look numbers, head profile and shape helpers.
- `mic.py` (178): mutes the mic while ARVEX covers, then restores it exactly.
- `mic_saved.py` (66): the saved mic state, so a crash while covered can be undone.
- `mic_types.py` (47): the mixer protocol, a no-op mixer and the mute result.
- `mic_windows.py` (126): the real Windows mic mutes, and picking the mixer.
- `pump.py` (105): sends webcam or face frames to the virtual camera 30 times a second.
- `vcam.py` (39): the OBS virtual camera (optional dependency).
- `webcam.py` (168): the real webcam as a live stream through ffmpeg.

## arvex/notes/ (22 files, 1,874 lines)
Meeting notes: captures mic and PC sound, transcribes on this PC, summarises and saves.
- `__init__.py` (1): marks the package.
- `capture.py` (33): overview of capture; imports the pieces below under their old names.
- `capture_base.py` (42): shared pieces of capture.
- `capture_build.py` (74): the notes mic feed and building a capture.
- `capture_dual.py` (190): `DualCapture`: mic and PC sound mixed to mono 16 kHz in memory.
- `capture_keep.py` (50): debug-only meeting audio on disk.
- `messages.py` (58): every fixed line ARVEX says about note capture.
- `runner.py` (92): ties one meeting's capture, chunking and transcript worker together.
- `session.py` (85): a notes session: start time, paused or not, and when it must end.
- `sources.py` (149): PC sound (loopback) as a 16 kHz mono audio source.
- `store.py` (36): overview of saved notes (one Markdown file per meeting, on this PC only).
- `store_delete.py` (127): deleting saved meeting notes.
- `store_model.py` (86): saved notes' names, index row and Markdown file.
- `store_notes.py` (99): `MeetingNotes`: saves and finds meeting notes.
- `summarize.py` (73): turns a transcript into a short structured summary.
- `summary_claude.py` (178): asks Claude for the meeting summary.
- `summary_model.py` (138): the summary's shape and its cleaning.
- `summary_rough.py` (38): the local rough list when Claude isn't used.
- `summary_spoken.py` (71): what ARVEX says about a summary.
- `transcribe.py` (27): overview of transcription: chunks to transcript lines, all on this PC.
- `transcript_lines.py` (87): audio chunks and the transcript lines they become.
- `transcript_worker.py` (140): decodes audio chunks into transcript lines on this PC.

## arvex/notify/ (16 files, 1,278 lines)
Alerts to Dilshan: spoken at the PC, desktop toast, phone push, Telegram or ntfy when away.
- `__init__.py` (70): the package's public names and building the notifier.
- `channels.py` (24): re-exports the channels; a send never raises or logs a secret.
- `channels_desktop.py` (69): the Windows desktop toast channel.
- `channels_http.py` (64): the shared HTTP base for phone channels, and Telegram.
- `channels_local.py` (80): channels on this PC: spoken alert, face toast, TV cards.
- `channels_ntfy.py` (107): the ntfy channel: urgent alerts with a "Got it" button.
- `channels_push.py` (82): Web Push to the paired iPhone web app.
- `notifier.py` (37): import-only shim for the `Notifier`.
- `notifier_core.py` (140): the `Notifier`: picks channels, quiet hours, phone rate limits.
- `notifier_limits.py` (23): caps, hourly budgets, urgent repeat timing and results.
- `notifier_quiet.py` (61): quiet hours and releasing held alerts when they end.
- `notifier_routing.py` (85): channel order at and away from the PC, and hourly limits.
- `notifier_urgent.py` (95): urgent alerts, repeated until acknowledged or cancelled.
- `policy.py` (82): pure notification rules with no I/O or clock calls.
- `presence.py` (101): is Dilshan at the PC? Idle time and the lock screen.
- `webpush.py` (158): Web Push key pair and checks on a phone's subscription.

## arvex/providers/ (5 files, 375 lines)
One small interface for every brain that can write a text reply.
- `__init__.py` (20): the provider interface's public names.
- `base.py` (49): the provider interface.
- `claude.py` (45): the Claude API as a text-only provider; cost goes to the usage ledger.
- `openai_compat.py` (191): any brain that speaks the OpenAI chat API (local or hosted).
- `openai_settings.py` (70): settings for that backup brain: timeouts and presets.

## arvex/publish/ (8 files, 893 lines)
After something goes live, compares its public page with what was approved.
- `__init__.py` (4): marks the package and describes it.
- `__main__.py` (57): command line to write the runsheet for a published item.
- `check.py` (171): compares each live page with its runsheet, saves and says the result.
- `fetch.py` (117): the GET-only page fetcher.
- `pages.py` (136): one parser per platform for what a public page says.
- `results.py` (135): check result types and their saved files.
- `runsheet.py` (199): the runsheet: what was approved for one item.
- `speech.py` (74): the summary line, push text and voice answer.

## arvex/shop/ (26 files, 2,824 lines)
The digital-product shop: builds and checks products, drafts listings and buyer replies, reads sales.
- `__init__.py` (27): the package's public names.
- `apify.py` (108): Apify earnings: read-only client and spoken lines.
- `apify_cache.py` (64): Apify earnings' month cache.
- `apify_model.py` (100): Apify month record, money and reading Apify's answer.
- `buyers.py` (172): reply drafts for buyer mail; Dilshan checks and sends.
- `checks.py` (29): the shape of a check result shared by the builders.
- `covers.py` (169): the three listing images drawn with Pillow.
- `covers_text.py` (81): the listing images' font and title fitting.
- `excel.py` (151): builds a monthly budget planner spreadsheet.
- `guide.py` (143): builds a guide as a Word file and as HTML.
- `ideas.py` (40): the shop ideas Dilshan can pick from (read only).
- `inbox.py` (135): the shop check: sales and messages from shop sites' mail.
- `inbox_sites.py` (95): which site a mail came from and its cleaned text.
- `inbox_tally.py` (132): today's counts per site and the spoken tally.
- `listing.py` (140): the Gumroad listing: text, limits and files.
- `listing_draft.py` (137): the listing text from Claude or the offline template, with limits.
- `listing_model.py` (116): the listing's limits and records.
- `payhip.py` (184): reads the Payhip sales CSV export.
- `pdf.py` (60): PDF export through Microsoft Edge (Windows only).
- `product.py` (121): making and checking a product.
- `sales.py` (197): shop sales: read-only clients, ledger and totals.
- `sales_fakes.py` (49): fake shop clients for tests.
- `sales_ledger.py` (124): the sales ledger file and totals.
- `sales_model.py` (107): fees, sale and buyer records, shop client protocol.
- `sales_parse.py` (83): turns a Gumroad or Leanpub sale into a `Sale`.
- `store.py` (60): each product's folder: state, check results and files made.

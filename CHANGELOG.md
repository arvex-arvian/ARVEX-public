# Changelog

Every ARVEX release, newest first. Versions follow [semantic versioning](https://semver.org/). The first release, Phase 1, is 0.0.1. Before 1.0, each later finished phase bumps the middle number (Phase 2 is 0.1.0) and a new feature or fix bumps the last one (0.0.2). Each entry becomes the notes of its GitHub release.

## [Unreleased]

## [0.0.15] - 2026-12-02

### Themes, the standing desk, a wake show across both laptops, and ARVEX offline

A big one: four weeks of work. ARVEX now recolours its face by voice, drives the standing desk and the room lights, plays a wake and sleep show across both laptops, and has a game mode. The free local brain can see, remember by meaning and use a few safe tools, and a check proves the whole voice path works with no internet. You can move the mouse with your hand (Air Control), approve actions with Face ID on the iPhone, use ARVEX from an Android phone, run the TV through a Google TV Streamer, and hear Sinhala. ARVEX also keeps itself up to date, answers faster, and takes "yes start" as a yes.

Many lines below are about the office that builds ARVEX (HQ, runners, alarms); you don't need to do anything for those.

### Added
- **The plan for ARVEX on Android (#1014).** A design note picks the free way: the phone web app on Android Chrome first, then the free HTTP Shortcuts app for voice, with four small tickets. The web app no longer calls itself iPhone-only.
- **The TV through a Google TV Streamer (#1015).** With `ARVEX_TV_KIND=googletv` and the Streamer paired once, ARVEX can also turn the TV off, pause and play, besides opening YouTube and Netflix and changing the volume. Steps in `docs/TV.md`.
- **Encrypted backup of everything, and a one-click restore.** The 2am backup now also keeps ARVEX's `.env` and `data\` (memories, voiceprints, pairings, contacts), the office secrets and tools, and Claude Code's memory, and everything that goes to Google Drive is locked with your backup password (set it once with `scripts\gitea\backup-setup.ps1`). On a new laptop, `RESTORE-ARVEX.bat` from Drive's `restore-kit` folder brings ARVEX back; `RESTORE-ARVEX.bat -Drill D:\drill` practises the restore and says DRILL PASS or DRILL FAIL. Steps: `docs/RESTORE.md`.
- **Parallel browser windows.** ARVEX can now work up to three sites at once in its own Chrome, each in its own window on its own screen, and it never takes focus or touches your mouse or keyboard. Each window's title starts with "ARVEX: filling Upwork profile". Say **"what are you working on"** for one line per window, **"stop"** to stop them all, **"stop the Fiverr one"** to stop just one, and **"use screens three and four for your browser"** to choose where the windows open (never my face's screen). A fourth site goes to a window you stopped; if you haven't stopped one, it is refused ("I'm already running three windows…"). When two windows need a yes, ARVEX asks one at a time and names the site. When a window is filled it says so once it isn't talking. With a single window nothing changes.
- **ARVEX announces before it takes the mouse and keyboard (#1037).** Before Air Control or typing for you, ARVEX says it needs the screen, shows a countdown card, starts only once you've stopped for a second (or leaves it if you stay busy), asks "Shall I carry on?" if you move in and stops on anything but a plain yes, then puts the mouse and your window back and says "OK sir, continue."
- **Voice training, step 1 (#1065).** "ARVEX, record my reading set" walks you through a 100-line reading set, ten lines a session, and keeps each recording on this PC in `data/voice-samples/` with what Whisper heard, ready for the local fine-tune. "How many lines have I recorded" and "delete my voice samples" too.
- **Two checker APIs ready to sell.** The SSL/uptime checker and the Dockerfile checker are now small web APIs for RapidAPI and Zyla, with an OpenAPI file and a README of your steps (sign up, verify ID, payouts, deploy on Render, set the gateway secret, Publish). They live in `dilshans-requests/earning/2026-11-12-rapidapi-zyla-checkers/` and refuse private addresses and calls without the gateway secret.
- **"What's using your ports?"** ARVEX says who holds its face, phone and starter ports, by program name, with no call to Claude. `docs/SETUP_WINDOWS.md` lists the ports ARVEX uses (8765-8767, and 8770 kept free) so other tools pick other ones.
- **Report a problem.** Say "ARVEX, report a problem" when something on the phone or PC goes wrong, and ARVEX saves the last 2 minutes of phone events and its own log into `data\reports\<time>\` on the PC, then says "Saved. I'll look at it." It stays on the PC; only the newest 20 reports are kept.
- **Phone problems in ARVEX's log.** The iPhone app now tells ARVEX when a reply was cut off on the phone (and why: a call, Siri, a dropped link, the app hidden), when the link came back, and when the mic was refused. They show in `logs\arvex.log` and on the bug watch next to the PC's own lines. No speech, text or token is ever in them.
- **CI triage without Claude (#1100).** `scripts/office_ci_triage.py` names the failing tests, lint problems or time-outs in a failed CI log by plain rules, and asks the free local brain only when the rules find nothing. It logs the usage saved.
- **ARVEX checks everything you publish, not only YouTube.** Say "did everything I published go live okay?" or "check my listings" and ARVEX reads each published item's public page against what you approved (title, price, description, pictures, links, AI disclosure) and tells you what is wrong. Every hour it checks new items and, once a week, everything that is live; you get one phone push per item with a problem and nothing when all is well, and the day summary has a "publish check" line. Gumroad pages are checked; Fiverr and Upwork are never visited by ARVEX (their rules bar automated access), so they show up as "check by hand". After you publish something, run `python -m arvex.publish add <platform> <item> <public-url>` once to tell ARVEX what to compare. Nothing is posted, edited or signed in, and there is no call to Claude.
- **Ideas from what worked.** Say **"what should I make next?"**, **"what should Byte make next?"** or **"next video ideas"** and the Short ideas now build on this week's best and worst Shorts. ARVEX says how many ideas grow from what did well. Only the cleaned titles go to Claude, never a number or an ID. Titles of unlisted or private Shorts can be among them. For a channel that isn't signed in it says so and still gives ideas. `ARVEX_YT_IDEAS_STATS=0` turns this off.
- **What's working, before a storyboard.** Say **"storyboard a Byte Short"** with no topic and ARVEX names this week's best Short and how much of it people watched, then tells you how to give a topic. It reads only the saved numbers on the PC: no YouTube or Claude call.
- **A daily log you can search by voice.** Say **"start keeping a daily log"** and, after your yes, ARVEX keeps the words of your chats on this PC for 90 days (`ARVEX_DAILY_LOG_DAYS`), leaving out anything that looks like a password. Ask **"what did we talk about yesterday?"** or **"what did we say about the VPN?"** and it reads the matches from the log without going online; the full list is on the memory page's Daily log tab. "Forget today's log", "delete the whole log" and "stop keeping a daily log" do what they say. Off until you turn it on.
- **The laptops stay ready for the phone.** Each laptop now keeps its Claude Remote Control session running and starts it again within a minute when it drops, so a request from the phone no longer waits for a restart. The office alarm pushes you if a laptop's session couldn't be restarted twice in a row. Ask **"ARVEX, is the laptop ready?"** or **"is PRIVATE ready?"**, and say **"stop keeping the laptop warm"** / **"keep the laptop warm"** to switch it. Set up once per laptop with `scripts\install-rc-keepwarm.ps1` (see `docs/office-runbook.md`).
- **Reel and TikTok cross-post packs.** Once an approved Short has gone live on YouTube and passed the post-upload check, its folder gets `crosspost.md` with the Instagram and TikTok account for its channel, the file to upload, a ready caption (search phrase, 3 hashtags, the AI-character line and a question) and the AI-label steps. Ask **"what needs cross-posting?"** (it lists Shorts that went public in the last 14 days) and tick them off with **"Nova's Short is on Instagram"**, **"...on TikTok"** or **"...cross-posted"**. ARVEX never posts them itself.
- **"Comment GUIDE" on Shorts.** Once you put a channel's free guide link in the Shorts settings, its planned pinned comment ends with "Comment GUIDE for the free step-by-step." The preview page and the post-check push show the whole comment for you to post and pin. ARVEX drafts the reply with the link for each viewer who comments GUIDE (one per viewer per video, no call to Claude). Say "any guide requests?" to hear them, then "send those replies" and a yes. Say "turn the guide comment off for Byte" to switch it per channel, or "what's Nova's guide link?" to hear whether it is set.
- **A security audit every second day, on its own.** Every other morning the free security scans (leaked keys, known-vulnerable packages, risky code and licences) run by themselves and a "Security audit <date>" ticket appears with the results, ready for the office to review. You get a phone push only when something must be fixed, and it holds just the ticket's title and link. If the schedule ever stops firing, the office health check says so.
- **Office alarm: red CI on main and a stalled review desk.** The 5-minute office alarm now pushes once an hour when
  CI on main (a push or the nightly test run) has been red for 30 minutes, and when the review desk has skipped every
  review for an hour while PRs wait and the office isn't really paused (quiet hours don't count). One "back to normal"
  push when each clears.
- **HQ USAGE tab.** A new tab between CHARTS and EARN shows how much of the weekly Claude plan is used against today's line (the day runs 10 am to 10 am, Melbourne time), the gap like "+3.4 over", the 2% a weekday kept for your day job, and a green, amber or red light with a one-line reason. Both pools show their % used, reset time and how old the reading is. With no reading it says "no reading yet", never 0%. Say **"show HQ usage"** or **"open HQ usage"** to open it; "open office usage" still opens the office usage dashboard. No Claude calls.
- **Fable overflow can run extra developer jobs, behind a switch.** When the office is more than 3% under the week usage line, the tickets it starts in the 2 extra slots are labelled `fable-overflow`, and with the repo variable `OFFICE_FABLE_OVERFLOW` set to `on` their developer job runs on Fable. The label comes off when that run ends. Reviews, approvals and merges never use Fable. The switch is off until Dilshan signs off.
- **A "Plan rules" card on the HQ USAGE tab.** It shows how far the office is from the week's usage plan (actual, line, drift) and what the office does about it. The rules stay off, and the card says so, until the `OFFICE_USAGE_RULES` setting is wired in and set to `on`. Fable is refused for every office role except developers in overflow.
- **Every HQ tab by voice.** With "HQ" or "office" in front, ARVEX now opens HQ on INBOX, CHARTS, EARN, VIDEOS, TEAM, TICKETS, WATCH, TREE, SUMMARY and CARDS: say **"open HQ inbox"**, **"open office earnings"** or **"show the HQ summary tab"**. Said alone, "show inbox", "open earnings" or "show the summary" still go where they did. The HQ setup steps in `docs/gitea.md` no longer copy `face.js` or the prototype pages.
- **Air Control.** Say **"ARVEX, turn air control on"** (camera on, after the one-time setup in `docs/AIR_CONTROL.md`) and the cursor follows your index finger in front of the webcam, with the glowing ARVEX cursor on it. A quick thumb+index pinch left-clicks, thumb+middle right-clicks, a fist pauses. ARVEX announces before it takes the mouse and says "OK sir, continue." when it stops. **"turn air control off"**, **"pause air control"**, **"resume air control"** and **"is air control on?"** work too, and the stop hotkey, a locked screen or turning the camera off stop it within a second. Off at every start, and everything runs on the PC with no download.
- **Move windows by screen nickname or place.** Name your screens in `ARVEX_MONITOR_NAMES` (for example `1:laptop,2:main`) and say **"move this to the laptop"** or **"send Chrome to main"**. **"Put Spotify on the left screen"** works too, with left, right, middle, top, bottom or "top middle". ARVEX says "Chrome's on the laptop." If a name or place fits no screen, or two, it moves nothing and lists your screens ("I see laptop, main and screen 3."). Numbers, "next" and "other" work as before.
- **Window trail on the face.** When ARVEX moves a window to another screen ("move Chrome to screen 2", "throw this left"), the face throws a short stream of cyan particles from the edge that points at the old screen to the edge that points at the new one, about a second, then it fades out. The face keeps its state. With reduced motion you get one soft glow at the target edge instead. Say **"turn window trails off"** (or **"on"**) or press **W** on the face to switch it; it is remembered after a restart and on by default.
- **Screen-look themes by voice.** Say **"blue and green theme"**, **"switch to the burgundy and gold theme"** or **"use white and rose"** and the face recolours while ARVEX says "Blue and green theme on." **"Next theme"** (or key **E**) goes through them, **"theme off"** brings back the normal colours, and **"list themes"** names all four. The theme is remembered after a restart, and changing the face keeps it. HQ opened on this PC recolours its accents with the face, on any tab, and opens in the saved theme; in its LIGHT look it keeps its own colours. The light strips don't follow the theme yet.
- **Drum studio (#1275).** "ARVEX, open drum studio" opens Air Drums in Chrome or Edge, and the page can now record your hits (R) and loop them under your playing (L).
- **ARVEX keeps itself up to date.** After 10 idle minutes it fetches the latest `main`, updates safely (fast-forward only, your own files such as `prototypes/` are never touched, and a changed `requirements.lock` is installed with a rollback if it fails), restarts once and is back on the idle face. Say **"Are you up to date?"** ("Up to date." or "3 updates behind.") or **"Update yourself"** (asks first). If something of yours is in the way it changes nothing and says why. `ARVEX_AUTO_UPDATE=0` turns the automatic update off. The office's hourly self-check now also reports how far your copy is behind (`behind:N`) and pushes your phone when it is more than 10 commits or a day behind.
- **Call card by voice.** Say "show the call card" or "hide the call card" (or press O on the face) while ARVEX is on a call. A face that reloads mid-call gets the card back, and "clear the screen" hides it too. HANG UP on the card ends ARVEX's part of the call and is written to the action log; hang up on your phone too.
- **"Call the Bistro to book a table."** Say **"call Mum"**, **"ring the Bistro to book a table for three at 7pm"** or **"phone Sam about Friday"** and ARVEX finds the person in your contacts and tells you who and what the call is for. If the name isn't there, or two people share it, ARVEX asks instead of guessing, and it never makes up a number. ARVEX doesn't dial yet, so you still place the call yourself.
- **Call scripts.** Before a phone call ARVEX writes a short script with Claude Sonnet, reads the number digit by digit, the goal and your limits back, and waits for your yes. Say "no, make it four people" for a new version (each needs its own yes, three changes at most). It never makes up or changes a number, and the number is never sent to Claude. Say "read me the call script again" to hear it. Nothing is dialled yet: you dial from your own phone.
- **Ask whether calls are recorded.** Say **"ARVEX, are calls recorded?"** and ARVEX says call recording is off, and that it stays off until you've checked the recording laws where you call. The first safety rules for the coming phone calls are in place: a call will always open with "Hi, I'm ARVEX, an AI assistant calling for Dilshan.", "ARVEX, hang up" will end it, and recording can't be switched on.
- **Phone calls: turn-taking for the speakerphone (not switched on yet).** For the coming phone calls, ARVEX can now tell when the other person has finished talking (0.7 s of quiet), never takes its own voice coming back through the phone for an answer, ends the call when you say "ARVEX, hang up", and gives up after 20 s with no answer instead of waiting forever. It is only tried with recorded test sounds so far: nothing uses it until the test call with you.
- **Watch a job live in HQ.** A running role job's log on the JOBS tab now shows each step as it happens (the file it reads, the command it runs, a short line of what it says), updated every 2 seconds. The log panel has an Expand button for full screen on a phone; Close or Esc goes back.
- **The office checks itself every 5 minutes.** The office alarm now pushes you when the office's Claude settings file is broken or missing a section, when the bug watch feed stops, or when a PC runner hasn't checked in for 10 minutes. It starts the feed or runner again through its own scheduled task, and pushes if that didn't work. `ARVEX_OFFICE_RESTART=off` keeps the pushes and stops the restarts.
- **"Is the office OK?"** The office status answer now also says what the self-check has found, like "Self-check: runner DILSHAN-3 is down and couldn't be restarted."
- **Approve with Face ID on your iPhone.** When ARVEX asks "Shall I go ahead?", the phone shows a card with the exact action, a countdown and **Deny**. Say **"set up Face ID on my phone"** once at the PC, and the card also offers **Approve with Face ID**. Only questions that need a plain yes; "yes, do it" questions, blocked actions and "resume tools" stay at the PC, and so does everything while voice lock is on. "Forget my phones" deletes the passkeys.
- **Incident log.** ARVEX keeps one line per kind of its own failure, with a count, and a crash on the last run is noted at the next start. Say **"any incidents?"** and it tells you how many are open and which happens most. It never keeps what you said.
- **ARVEX covers you on a video call (Meetingport, phase 1).** With `ARVEX_MEETINGPORT=true`, Google Meet can pick the "OBS Virtual Camera", which shows your webcam. Say "ARVEX, cover me" (or "take my seat") and within a second the meeting sees ARVEX's particle face and your browser's mic is muted; "I'm back" brings your webcam back and then your mic, exactly as it was. "Am I covered?" tells you, and Ctrl+Alt+M switches it without a word. Free (OBS's camera driver and pyvirtualcam), and no video is saved or sent anywhere.
- **Flow credits before and after.** Before any Flow clip is made, ARVEX says and pushes to your phone the balance Flow shows now, the cost per clip times the number of clips, and about what is left after, then waits for your "go ahead". Every run that spent credits ends with one push: what each shot really used, retries, the real total against the estimate, and the balance after. `flow_report.md` gets the same lines. Ask **"how many credits did the last video use?"** for the real total against the estimate, without opening Flow.
- **ARVEX follows the office's lessons.** The short lessons in `docs/arvex-lessons.md` are now part of ARVEX's prompt for office and coding work, so asked to merge a PR with red checks, it should say it only merges when every check is green (a spoken rule, nothing in code blocks the merge yet). Ask "what lessons do you follow?" for a two or three sentence answer. Edits to the file reach ARVEX after a restart.
- **Problems become tickets on their own.** When the bug watcher sees ARVEX crash, the same error 3 times in an hour, the voice failing, many slow answers or its own feed stopping, it files one bug ticket that the office picks up and fixes. Nothing you said is copied into it.
- **A missed promise reaches you on its own.** When a thread promises a time on a ticket and it passes with nothing delivered, you get a push, even if no Claude session is running.
- **Try Fable on one ticket.** A `model: fable` label makes that ticket's planning, building and fix rounds run on Fable 5.2, so it can be compared with Opus. The approver keeps its own model.
- **The office watches itself.** A health check page (`/office/guards.html`, also at the top of HQ's WATCH tab) shows each office guard as green or red, with the last 24 hours or 7 days. Every red files its own ticket.
- **One push that keeps coming back.** While something in the office is stuck (approved PRs not merging, sent-back PRs, an empty queue, a paused office, a slow round, a full disk) you get one combined push, repeated until it clears.
- **Guards for what stopped the office on 10 and 11 Nov.** The Claude app is reopened when it closes, the other laptop pushes when the office guard goes silent, a stuck round ends itself after 15 minutes, and the runners stop while Docker is down so jobs wait instead of failing.
- **The office comes back after a restart.** One setup script (`scripts\office-pc\install-boot.ps1`, run once per laptop as administrator) makes the runners, Gitea, the Delivery Lead, the HQ refresh, the watch feed, the office alarm, the merge queue, the heartbeat watch and the Claude app start again by themselves, and tells you what to switch on in Docker Desktop. `boot_check.py` prints PASS or FAIL for each piece after a reboot, and "ARVEX, did the office come back?" answers "All ten office parts on this PC are back." or names the ones that aren't.
- **Disk guard.** `scripts/disk_guard.py` pushes your phone (ntfy) when C: has less than 20 GB free (`ARVEX_DISK_MIN_GB`), again every 2 hours while it stays low, and once when it is back to normal (#1529).
- **Start ARVEX from the phone's home address.** With ARVEX closed, opening ARVEX on the phone shows "ARVEX is stopped" and a Start button instead of Bad Gateway, and opens the normal app by itself once ARVEX is up. Run `scripts\install-starter.bat` again once to get it.
- **A push when ARVEX goes down.** If ARVEX has been down for 5 minutes and you didn't stop it yourself (a crash, a kill, a closed console window), the starter sends one ntfy push, at most 3 a day, with the autopilot on or off.
- **Switch the office's queue top-up by voice.** Say **"stop topping up the queue"** (or "turn off the queue top-up") and the office stops adding tickets to its own queue; **"start topping up the queue"** turns it back on. ARVEX asks for a yes first. It sets `OFFICE_AUTO_QUEUE` on our Gitea, so your Gitea token must be allowed to edit repo variables; if it isn't, ARVEX says the server turned the token down.
- **The office reports on itself at 10am and 5pm.** One short push with six lines: usage against the week plan, build slots busy, tickets ready, merges in the last 24 hours, red guards and tickets without a milestone. Each line is OK, or says what the office did or which ticket covers it. The push is only high priority when a line says it needs you.
- **Two more iPhone Shortcuts and two automations.** "ARVEX status" tells you whether ARVEX is up and whether it is paused, without asking Claude. "Run ARVEX PC action" lets you pick a saved phrase, and ARVEX does it as if you had said it. Two example automations go with them: one runs when you get home, one when your alarm stops. Steps are in `shortcuts/README.md`; ask "how do I set up my shortcuts?" at the PC.
- **The standing desk by voice.** Say **"desk up"**, **"desk down"**, **"standing desk"**, **"sitting desk"** or **"desk preset 2"** and ARVEX presses the button through the desk bridge on this PC (`ARVEX_DESK_URL`, loopback or home network only). **"Stop"** within 10 seconds of a desk command, **"desk stop"** at any time, the Stop button or the kill switch stop it at once, ahead of everything else. Unclear words move nothing: ARVEX asks "Up, down, sitting or standing?". Off until the bridge address is set.
- **PRIVATE's runner pause is not an offline alarm.** While PRIVATE reports that its runner is paused (in use or low memory), you get no "Runner offline" push for it, and the health page shows a "Runner pause (PRIVATE)" row. The quiet ends 15 minutes after the last report.
- **Desk up on wake, down on sleep.** Say "turn on desk up on wake" and the desk goes to your standing preset when ARVEX wakes; "turn on desk down on sleep" lowers it when ARVEX sleeps. Both are off by default, pick a preset with "desk up on wake preset 3", and each waits 30 minutes before moving again.
- **iPhone timers through Siri.** "Hey Siri, ARVEX, set a timer for 10 minutes" (or "a pasta timer for 8 minutes") starts a Clock timer on the iPhone itself, so it rings with the PC asleep or the phone locked. ARVEX says "Timer set. 10 minutes." No yes needed. From 1 second to 24 hours; a length it can't read gets "I couldn't catch how long." At the PC, "set a timer" still uses the PC's own timer. Add the new `timer` step from `shortcuts/README.md` to your Shortcut.
- **Desk lights and scenes by voice.** Say **"party mode"** (or **"dance"**), **"wake scene"**, **"sleep scene"** or **"lights off"** and ARVEX plays a light scene on the WLED strips, with no Claude call. **"What scenes do you have?"** lists them. Each scene is a small file in `config/scenes/`, so a new one needs no code (`docs/scenes.md`). "ARVEX, stop" ends a scene at once, and a light that is off gets one short line, not a hang.
- **Wake and sleep show (lights).** When ARVEX starts or wakes, the desk lights play the wake scene, and the sleep scene when it sleeps. It is off by default: say "ARVEX, turn the wake show on".
- **The desk joins the wake and sleep show.** With "turn desk moves on", the desk rises to standing when ARVEX starts or wakes (lowering first if it might already be up, so you see it rise) and goes to sitting when it sleeps. "Stop" stops it at once, even while ARVEX is asleep. A phone ask or a restart after a crash never moves it.
- **The sand joins the wake and sleep show.** With the wake show on, a gold sand stream flows across this PC's screens along your route (LAP > LEN > BOT > DLAP > ACER > TOP) and forms the ARVEX face on TOP, then your normal screens come back; on sleep it flows back the other way. Esc or "stop" ends it.
- **The sand crosses both laptops.** With `ARVEX_SHOW_ROLE` set (PRIVATE leads, DILSHAN follows), the sand starts on LAP, crosses all six displays and forms the face on TOP; sleep runs it back to LAP on both. The laptops talk over the tailnet with signed packets only. If DILSHAN is off or has an older route, PRIVATE plays its part at once and your phone says why. A stop or "wake show off" clears both. Each display goes dark only while the sand is on it; the others keep the normal ARVEX background meanwhile.
- **Ask about one ticket.** Say **"what is ticket 1702?"** (or "where's issue 1060?", "status of ticket 932") and ARVEX says its title and where it stands in two sentences: done with the date, waiting on you, being built, in review, queued, or open and not queued. If a PR is open for it, ARVEX names the PR and says whether its checks are green, red or still running. It only reads our Gitea and never calls Claude.
- **WhatsApp from Siri (#18).** "Hey Siri, ARVEX, WhatsApp Sam running late" is read back and, after your yes, sent with WhatsApp's own Shortcut action. Texts still go by Messages. Add the WhatsApp branch to your Shortcut from `shortcuts/README.md`.
- **Is the mouse linked?** Say **"is the mouse linked?"** and ARVEX answers from Mouse Without Borders' two ports, with no Claude call. The Dashboard has a new Mouse link row. Two per-user sign-in tasks (`scripts\install-mwb.ps1`) start Mouse Without Borders and restart PowerToys once when the link is down.
- **X-ray mirror groundwork (#1931).** The geometry for an "X-ray mirror" prototype: where each hand bone and the skull go from the webcam's hand and face tracking. No camera is used yet.
- **Muscle and blink switch research (#1933).** The gesture logic for a hands-free switch (a clench, a double clench) is ready and tested, with a research note on parts and safety. Nothing is bought.
- **Game mode.** Say or type "game mode" (or "PS5 mode") and, with no internet needed, every screen on that PC except the middle one goes black at once, and on PRIVATE the desk starts to your game height (M2) at the same moment. "Game mode off" brings your normal screens back. "Stop" stops the desk mid-move. The phrases, the screen to keep and the desk preset live in `config/modes/game.json`.
- **Game mode on both laptops.** Say "game mode" or "game mode off" on either laptop and the other one follows over the signed room show link: all five side screens go black and the desk goes to M2, whichever PC heard you. "Stop" on DILSHAN stops the desk on PRIVATE's bridge. The leader now listens on the show port for game mode too, so it needs its own firewall rule (see `docs/CONFIGURATION.md`).
- **Wall touchscreen groundwork (#1946).** The calibration and touch gestures for turning a wall, projector or spare screen into a touchscreen with the webcam: touch four corners once, then pinch to tap or drag. Not switched on yet.
- **GTA channel: the supercar how-to kit (#1960).** Structure, timings, words and upload text for the Short and the long-video segment, with blanks for the method Dilshan checks in his own game first.
- **Reply speed table.** `python -m arvex.skills.reply_speed_table [--since "2026-12-01 18:00"]` prints a markdown table of your spoken turns from `logs/arvex.log`: for chat turns, tool turns and all turns, the thinking time (reply minus text) and voice start, median and worst, the command router's time, Claude calls per turn and the median prompt tokens, and whether chat turns meet the target (median 1.2 s or less, worst 2.5 s or less). It reads only numbers and labels, never what was said.
- **"How fast are you?"** ARVEX says the median and worst time to its first word over your last ten spoken turns, in one sentence. "How fast are you today?" still gives the daily average.
- **Send the face to a screen by where it is.** Say **"move your face to the top screen"**, **"face on the bottom screen"**, **"put your face on the left screen"** or **"go to the laptop screen"** (a nickname from `ARVEX_MONITOR_NAMES`), as well as "move to screen 3". It is worked out on the PC, with no call to Claude, and remembered for next time. If the place fits no screen, or more than one (two top screens), nothing moves and ARVEX says which screens it sees.
- **"Check the phone starter."** ARVEX says in one sentence whether the phone starter is running and on the current code. `/starter/api/status` also tells a paired phone the starter's version.
- **Hands-free by voice on the phone.** Say **"ARVEX, turn off hands-free"** to the iPhone app and its mic switches off; "turn on hands-free" (after one Talk tap) switches it back on. Only the phone you said it to changes, never another paired phone. Said at the PC, ARVEX says it's a phone setting.
- **"How fast are you on the phone?" (#1970).** ARVEX says the median and worst time to its first word over your last ten hands-free phone turns, and how many were under the 2.5 s target, read from the phone's timing lines in `logs/arvex.log`.
- **Hands-free on the iPhone, like the PC.** With **Hands-free on** and the app open, say "ARVEX, what's the time?",
  then ask a follow-up straight after the reply without saying "ARVEX" again. The phone keeps its screen on while
  hands-free is on, a dot by the status line shows when it's listening, and a sentence ends sooner in a noisy room.
  The phone's mic stops when you lock it or switch apps, so keep the app open on screen.
- **Quick listening.** With a fan, hum or game noise on, ARVEX no longer waits for a quiet that never comes: it ends your turn about a second after your words stop changing. A pause to think mid-sentence still doesn't cut you off, and a quiet room works as before. Say "turn off quick listening" if it ever cuts you off, and "turn quick listening back on" to bring it back; ARVEX remembers the choice.
- **The desk from the other laptop: the signed link layer (#1982, part 1).** The two laptops can now exchange desk preset moves (M1-M4) and stops over the room show's signed link, with no new port. The desk bridge stays on its own PC. Nothing in the app uses this link yet, so saying "desk M2" on the other laptop won't move the desk until the next part wires it in.
- **A safe first step for a full disk on the office PC.** `docker_disk_report.py` says how much space Docker's disk file really takes, how much Docker uses, how much compacting could free, and whether a WSL distro is stuck. It also lists what the office alone may remove: stopped test-job containers and unused runner images, never anything of workrepo and never volumes. It changes nothing unless run with `--clean`.
- **The wake and sleep show on both laptops.** On start and wake every screen goes black and the lights go off while the desk goes all the way down; then the desk rises, the lights come on, the sand crosses all six screens and the face forms last, with the opening music. On sleep the screens fade slowly to black and the desk goes to sitting. Off by default (`ARVEX_SCENES`, `ARVEX_SHOW_DESK`). With `ARVEX_SHOW_DESK_REMOTE` (off by default), "go to sleep", "ARVEX" and "wake up" from a paired phone may move the desk too; `ARVEX_DESK_KEY` reaches the other laptop's desk bridge over the tailnet.
- **PRIVATE follows DILSHAN, even after a crash.** The ARVEX link helper (DILSHAN opens and closes ARVEX on PRIVATE) is now in the repo with its tests. A new keepalive on DILSHAN tells PRIVATE every minute that ARVEX is still running there. If DILSHAN's ARVEX stops without saying so, PRIVATE closes its own ARVEX after 5 minutes, so it is never left open for good.
- **HQ Memory Gallery.** HQ has a new **GALLERY** tab after CARDS (`/hq#gallery`). Choose photos or a whole folder and they hang as framed pictures, each with a name plaque, in a white 3D room you can walk through with the arrow keys or WASD, or by dragging on a phone. Your photos stay in the browser: nothing is uploaded or saved, and a reload empties the room.
- **"Open HQ gallery" by voice.** Say **"ARVEX, open HQ gallery"**, "show the HQ gallery" or "open office gallery" and HQ opens on the GALLERY tab in your personal Chrome profile. A bare "open the gallery" is left to other skills.
- **The lights find their controller again.** Give a zone its controller's `mac` and ARVEX checks it is talking to that WLED before writing, never sends a scene to another device on the old address, and finds the controller on the home network when the router moves it, so "party mode" still works. Say **"find the lights"** or **"lights status"** to hear where each controller is.
- **Edit my raw clips.** Copy your own talking-head takes (`.mp4` or `.mov`) into `data/youtube/raw-inbox/` and say **"ARVEX, edit these"**. ARVEX transcribes them with the local Whisper, cuts the silences and the "um"s and "uh"s, fits them to a 1080x1920 Short of at most 60 seconds with burned-in captions and a `captions.srt`, and tells you when it's on the preview page. Your clips are never changed, nothing leaves the PC, and nothing uploads without your OK.
- **The fix round sees a CI triage first.** When CI is red on a PR the office is fixing, the revise round now puts a short triage at the top of the failing log (which tests failed, ruff problems, a timeout), worked out by plain rules or the free local brain instead of Claude. A log that can't be read now says so instead of looking clean. The office dashboard shows a "CI triages without Claude" tile with how many triages ran that way.
- **The wake show moves the desk from the other laptop.** When the laptop leading the wake show has no desk of its own, it asks the laptop that has the desk, over the room show's signed link: standing (M4) on wake, sitting (M1) on sleep, and a stop stops it there too. The desk's laptop still applies its own checks before anything moves. Nothing new opens on the network.
- **Voice training: the fine-tune check and the before/after test.** `python scripts/voice_finetune.py --check` says whether this PC is ready to train ARVEX on your reading set (recorded lines, packages, base model, disk). `--plan` says what a run would do and roughly how long it would take. `--eval` runs the lines held back from training through the current model and the new one, and `--report` compares the two: the new model is used only if it hears you better and is no more than 10% slower. Without the speed of both, it keeps the current model. Nothing is trained or downloaded until you say so.
- **The office's 27 Nov guards are now in the repo with tests.** The idle guard (30 minutes with no office work releases up to 7 failed tickets for one more try and sends one push), the CI retry (a test job the machine killed, by a time limit or a Docker error, runs once more) and the Docker restart (a stuck Docker Desktop is restarted when the office pauses, then every 30 minutes while it stays down). The Delivery Lead round runs the first two; each has a row in the office runbook.
- **Pinned installs for the optional training and Google TV packages.** `requirements-train.lock` (the persona training kit) and `requirements-googletv.lock` (`androidtvremote2` for the Google TV Streamer) pin every package with hashes, like ARVEX's own lock files, and the weekly security scan checks both. Install with `pip install --require-hashes -r requirements-googletv.lock`.
- **Each CI test part reports how long it took.** Every part prints a "shard 1/2: N s of tests in M files" line, `--shard-times` writes each test file's seconds, and `scripts/shard_balance.py` says how far apart the parts are. A checked-in timing file evens them out only if they ever drift more than a quarter apart; on 27 Nov they were 5% apart (1086 s and 1146 s), so the split stays as it is.
- **The phone app installs cleanly on Android.** Chrome on Android now gets 192 and 512 px icons, including "maskable" ones so the home screen doesn't crop the ARVEX logo. The page says "Pair this phone" and names an Android "Android phone" when it pairs. `docs/android-checklist.md` lists what to check on a real Android phone: install, talk, hands-free, passkey, alerts and Stop everything.
- **Phone actions on Android.** On an Android phone, a typed ask that starts like a phone action ("text Mum I'm on my way", "call Dad", "directions to…", "open Spotify") asks ARVEX the way the iPhone's Siri Shortcut does: a text or a call is read back and held until you type yes. Then the page shows a button: Open Messages, Call, Directions or Open the app. Nothing is sent or dialled until you tap it and press send or call in the phone's own app. Timers, alarms, reminders, the camera and settings say they can't be done from the page. These answers are short and not spoken, like the Shortcut's. Every other question is spoken and answered in full as before. Only typed asks get buttons: hold-to-talk and hands-free don't yet.
- **Talk to ARVEX by voice on Android.** `shortcuts/android/README.md` sets up the free HTTP Shortcuts app: one home-screen shortcut asks what you want (say it with the keyboard's microphone), sends it to ARVEX on your PC, speaks the answer, and opens Messages, Phone, Maps or the app for a phone job. You still press send or call yourself. Your address and token are typed on the phone and never kept in a file.
- **Android setup guide.** `docs/ANDROID.md` takes you step by step through Tailscale, installing ARVEX from Chrome, pairing, talking, phone jobs and the free HTTP Shortcuts voice shortcut, with fixes for common problems.
- **"What ARVEX can do" on the office dashboard.** A colourful page with one card per group, the same 13 groups as the README, with a search box and Open all / Close all buttons. It's built from the README, so the two always match, and it's linked from the dashboard's menu. On the office PC it appears once the refresh step in docs/gitea.md is added.
- **Wall touchscreen: calibrate and touch.** With `ARVEX_WALL_TOUCH=true` and Air Control on, say "calibrate the wall". The face shows a target in each corner in turn: pinch on that corner of the wall, projected picture or spare screen. After the fourth corner, a quick pinch on the surface clicks there on the screen the face is on, and the cursor follows your finger while you pinch. "Wall touch off" goes back to the normal air mouse. It is off by default and never turns the camera on itself.
- **A DRUMS tab in ARVEX HQ.** HQ has a DRUMS tab that shows how to open the drum studio: say "ARVEX, open drum studio" on the PC running ARVEX. You can also say "open HQ drums". The tab opens nothing itself, and the camera never starts from HQ: press Start camera on the drum page, or just play the keys.
- X-ray mirror prototype: the overlay page draws the hand bones and skull as a glowing X-ray from made-up test points, mirrored, with no camera yet (#2190).
- Muscle-signal switch, PC side: a listener for the sensor board's signed clench stream, off by default, home network only, plus a fake board to try it with no hardware (`scripts/emg_switch_try.py`) (#2191).
- Office: area label suggestions for new tickets, plain rules first and the local brain only with OFFICE_LOCAL_BRAIN=on, logged with the usage saved; suggestions only (#2192).
- Office: before an issue build works on a ticket, its prompt lists the PRs and branches that already name it. A merged PR that closes the ticket means "say so and stop", unless the ticket was reopened, in which case the role builds only what is missing (handbook lesson 33's guard, #2217).
- **The office tells you when it is starving.** One phone push when fewer than 5 tickets can start, when weekly usage has stayed flat for 2 hours while build slots sit idle, or when tickets have sat "in review" for over an hour with no pull request. It says why in numbers (for example "4 startable: 9 held, 3 in review with no PR, 2 with no milestone"), repeats at most every 3 hours and stays quiet from 11pm to 7am.
- **Usage pacer, part 1.** HQ's USAGE tab has a "Usage pacer" card: the real weekly reading against a straight line to 98% at the Monday 10am reset (from your Wed 18% anchor this week), with the gap in points, where the reading came from and when. With only an estimate or a reading over 2 hours old it says "pacer off" and since when. The Delivery Lead writes the same figures to its log every round. Speeding up when behind comes in part 2.
- **No money but Claude and Gemini.** ARVEX and the office never sign you up for, upgrade or start anything else that costs money without your yes; they say what it costs and ask. A new money guard (`scripts/money_guard.py`) fails a change that adds a paid service, SDK, key, plan or card step unless it comes with a row in `docs/money-approvals.md` naming your yes.
- **A bench to pick the local brain (#25).** `python scripts/local_model_bench.py qwen2.5:3b llama3.2:3b ...` asks each model already in Ollama ARVEX's own jobs (persona, tool calls, PASS in local-first mode, saying plainly what it can't do) and prints a table of passes and reply times. Only a server on this PC is used.
- **Brain evals.** `python -m arvex.evals --brain claude` (or `ollama`, `lmstudio`, `groq`, `gemini`) grades a brain on the same invented persona, tool, safety and facts questions by fixed rules, and prints the score per category and the time to first word. `--compare` shows what changed between two runs.
- **Memory can find a fact by what it means.** Set `ARVEX_MEMORY_EMBED_MODEL` to an embedding model in Ollama on your PC (for example `nomic-embed-text`). Then "what's my wife's name?" finds "Priya is married to me" even though they share no words. It all stays on your PC, and ARVEX never downloads the model itself. It is off by default; if Ollama isn't answering, ARVEX goes back to matching words.
- **Local vision (#35).** With `ARVEX_LOCAL_VISION_MODEL` set to a vision model on this PC (for example `moondream` in Ollama) and local tools on, the local brain can answer "what's on my screen?" or look through the webcam with no internet. The picture goes only to that model on this PC; the local brain hears a short description.
- **An offline check for the whole voice path (#36).** `python -m arvex.offline_check` blocks the internet for the run, then has Kokoro speak a command, Whisper hear it back, the wake word catch it and the local brain answer, with PASS, FAIL or SKIP for each step. No mic or speakers are used.
- **ARVEX's training set (#37).** `python -m arvex.training_set` turns your daily log into chat examples for the persona fine-tune, cleaned again for secrets and kept on this PC only. Forgetting a day, wiping the daily log or its keep-days limit deletes these files too.
- **Ask ARVEX how close it is to training its own persona model (#38).** "Are you ready to train your persona?" says how many chats the training set holds and how many more it needs, or that it is ready and what to run at the PC; "is your persona model installed?" checks Ollama. Answered from this PC with no Claude call, and it never starts training, downloads anything or reads a chat aloud.
- **The recipe to train ARVEX's own persona model (#38).** `python scripts/train_persona.py --check` checks the training set, `--plan` says what will run and what it needs, and `--run` fine-tunes a small open model on this PC (needs an NVIDIA GPU and `requirements-train.txt`). Nothing leaves the PC.
- **Manage the local brain's models by voice.** Say **"which local models do you have?"**, **"download qwen 2.5 7b"**, **"update the local brain"** or **"remove qwen 2.5 7b"**. Downloads run in the background with a free-space check first, only three known models can be fetched, a remove asks for a yes, and the backup brain's own model is never removed. No Command Prompt and no Claude call ([LOCAL_BRAIN.md](docs/LOCAL_BRAIN.md#manage-models-by-voice)).
- **The face shows which brain is talking (#40).** A small corner label says Claude, Local brain or Backup brain after each reply, and turns amber with "offline" while Claude can't be reached and the local brain answers.
- **"How fast are you offline?" (#41).** ARVEX reads out the last offline bench result: the voice, hearing and local brain times with the models loaded, how many words it heard right, and when it was measured. `python scripts/offline_bench.py` now saves that result to `data/offline-bench.json` when run without `--out`.
- **An offline speed and quality bench (#41).** `python scripts/offline_bench.py` times the offline voice, hearing and local brain with the internet blocked, and how many words were heard right, so slow parts show up as numbers.
- **A guide to running ARVEX offline (#42).** `docs/OFFLINE.md`: the three things to set up while you have internet, what happens when it goes, what works and what needs the internet, what to do when it doesn't work, and a "Prove it" step: `python -m arvex.offline_check` checks the whole voice path with no internet. The offline installer section of the setup guide links to it.
- **Setup asks which brain to use.** On a first setup ARVEX checks what your PC can run and asks one question: Claude, the free local brain, or both (local first). Press Enter for the suggested one. Claude opens `.env` in Notepad for your key; the free local brain installs itself and needs no key. Run `setup.ps1 -ChooseBrain` to pick again.
- **"ARVEX, use local first."** Say **"use local first"** or **"stop using local first"** to switch it, and it stays after a restart. **"Which brain are you using?"** now also says whether local first is on. No call to Claude.
- **The free brain can use a few safe tools.** Say **"ARVEX, let the free brain use tools"** and the brain on your PC (Ollama) can check the weather, add to or read your lists, change ARVEX's face or voice, put it to sleep and look up its own settings, with no Claude credit. Every call is checked before it runs, and a wrong one runs nothing: Claude answers instead, or ARVEX says it can't do that right now. Email, the screen, the camera, memory and PC control always stay with Claude. **"Keep tools with Claude"** turns it off. Off by default (`ARVEX_LOCAL_TOOLS`).
- **Choose ARVEX's language.** Say **"ARVEX, speak Sinhala"**, **"switch to English"** or **"pick the language automatically"**, and ask **"what language are you on?"**. The choice is remembered after a restart, and `ARVEX_LANGUAGE` sets where it starts. This is the switch only: ARVEX keeps hearing and speaking English until its Sinhala speech and voice arrive.
- **ARVEX speaks Sinhala.** Say **"say good morning in Sinhala"** and ARVEX says it in Sameera, Microsoft's free Sri Lankan male voice, while English sentences keep the normal voice. Each sentence picks its own voice. **"Which voice do you use for Sinhala?"** names it. If the Sinhala voice can't be reached, or `ARVEX_TTS=local` is set, ARVEX says so once in English and the Sinhala stays on the face. `ARVEX_SINHALA_VOICE` picks the voice, or `off`. `--check` tries it too.
- **ARVEX on the TV.** Connect the Hisense by HDMI or Win+K (set to **Extend**) and say **"go to the TV"** or **"put yourself on the TV"**: the face moves there, with no restart. Tell ARVEX once which screen it is (**"screen 5 is the TV"**, remembered) or set `5:tv` in `ARVEX_MONITOR_NAMES`. **"Come back"** puts the face back on the screen it was on before. If the TV isn't connected, ARVEX says so and nothing moves.
- **A TV layout for the sofa.** Say **"TV mode"** or **"switch to TV layout"** and the face's text grows big enough to read from about 3 m away: ARVEX's and your words, the status line, timers and the call, confirm and list cards are about twice the size, and a coloured ring round the head shows at a glance whether ARVEX is listening, thinking or speaking. **"Desk layout"** goes back. It lasts until restart; `ARVEX_FACE_LAYOUT=tv` starts in it, and **D** on the face switches it too.
- **Alerts and job status on the TV (backend).** Every alert also goes to the TV as an alert card (title, one line, time), and job updates feed the "N jobs running" strip. Tell ARVEX the TV once (**"the TV is screen 3"**, or `ARVEX_TV_SCREEN`), then ask **"which screen is the TV?"**, **"stop showing alerts on the TV"**, **"keep the TV private"**, **"what was that alert?"**, or say **"OK"** to take a card down. Telegram, push, ntfy and quiet hours work as before. The cards on the face come in a follow-up.
- **The film goes quiet while you talk.** When you say "Arvex" or press the hotkey while something is playing, the other apps go down to 20% for the conversation and come back to where they were afterwards, while ARVEX's own voice stays loud. If you move a slider yourself meanwhile, ARVEX leaves it. Say **"stop lowering the sound when I talk"** or **"lower the sound when I talk"** to switch it, and **"are you lowering the sound?"** to check.
- **"Turn on the TV."** Say **"turn on the TV"**, **"open YouTube on the TV"**, **"TV volume to 20"**, **"mute the TV"** or **"is the TV on?"** and ARVEX does it on the Hisense TV over your home network, with no app on the TV. Only YouTube and Netflix can be opened. Turning the TV off and changing the input still need the remote. Set `ARVEX_TV_HOST` and `ARVEX_TV_MAC` first.
- **See the voices ARVEX ignored.** Say **"show ignored voices"** (or press I) and a small panel at the top right of the face lists the last 5 voices it ignored, with the time, the match score, a "media" tag when sound was playing, and the threshold that applied. It updates while open, so you can pick a good `ARVEX_VOICE_MATCH_THRESHOLD`. "Close that", Esc or a minute closes it.
- **Offline installer.** `python scripts\build_installer.py --offline` builds `ARVEX-Offline-Setup-<version>.exe`, which installs ARVEX on a PC with no internet: Python 3.12, every package, the local brain (Ollama with qwen2.5:3b), speech-to-text and the offline voice are inside (about 4 GB). No Anthropic key needed; add one later to use Claude too. Above 4.0 GB the build stops and says to use `--span` (an .exe plus .bin files kept in one folder). Guide: docs/SETUP_WINDOWS.md.
- **"Can you work offline?"** ARVEX answers in one sentence which of the brain, hearing and voice are on this PC and ready, and what is missing. No call to Claude.
- **"Any glitches today?"** ARVEX now watches itself while it runs and notes each glitch: a warning or error, no reply 15 seconds after a question, "Did you mean...?" twice in 2 minutes, a cut-in that may have been its own voice, the face closing by itself, the phone dropping, losing the PC's sound, and slow replies. Ask "any glitches today?" for a count and the latest one or two, or open `/bugs` on this PC for today's list. Only times and names are kept in `data/glitches.jsonl`, never what you said, and nothing leaves the PC. `ARVEX_GLITCHES=false` turns it off.
- **"Your voice per turn" on the bug dashboard.** Every spoken turn now logs one line of numbers: how long you spoke, your mic's peak and average level, the room's background level, how sure speech to text was and which Whisper model heard you. The WATCH tab charts it, so you can tell "I was too quiet" from "the room was noisy" from "Whisper wasn't sure". The line never holds your words.
- **Live mic and echo chart.** HQ's WATCH tab, opened on the PC at `http://127.0.0.1:8770/hq/#watch`, shows a 30-second
  "heart monitor" of your mic level, ARVEX's own echo and the barge-in threshold, with the background coloured by
  what ARVEX is doing. It carries numbers only, never audio or words, and only on this PC.
- **Say it your way.** Commands no longer need the exact phrase: **"kill the monitors"**, **"screens off please"**, **"make it quieter"**, **"fire up Spotify"**, **"time for bed"** or **"halt everything"** work like the usual wording, even with a small mishear such as "turn off the screams". It covers the screens, guest mode, sleep, timers, stop, volume, opening an app and reply length. A close match runs straight away on the PC; otherwise a quick, cheap Claude guess (under half a second) picks the command, or ARVEX just answers as before. Anything that asks first still asks. Say **"stop guessing commands"** to keep it to close matches only.
- **Open all reports.** Say **"open all reports"** (or "show me everything", "open all dashboards") and ARVEX opens the office live page, office usage, bug tracker, earnings and the repo, each in its own tab. Add **"on screen 2"** to put them in one Chrome window on that screen. "Open the bug tracker" and "open the repo" work on their own too.
- **Installer on every release.** Each new release page now has `ARVEX-Setup-<version>.exe` to download, with its SHA-256 next to it, so you can install or update ARVEX without cloning or building anything.

### Changed
- **"What ARVEX can do" is easier to read (#1028).** The README list is now 13 groups you can open and close, each starting with a few things to say.
- **ARVEX learns from your corrections by default (#1065).** When you say "No, I said ...", ARVEX notes the mishearing on this PC and offers to fix a word you corrected twice; these notes will feed the accent fine-tune once it is built. The first noted correction comes with a one-time "shall I stop learning?" question; only a clear "yes" turns it off. "Stop learning from me" turns it off. **If your `.env` was copied from an older example, it still says `ARVEX_MISHEAR_LOG=off` and learning stays off:** change it to `on`, or say "start learning from my corrections".
- **The voice receptionist kit has a hash-pinned test lock (#1072).** `webhook-kit/requirements-dev.lock` installs everything all 52 kit tests need, the web endpoints included; the README shows how to run them. Office CI still runs the 24 tests that don't need FastAPI and skips the 28 endpoint tests with a reason.
- **HQ's EARN tab shows your real earning tracks and platforms.** It lists the tracks from the earning proposal, each platform as LIVE or IN PLAN ("1 of 3 live"), and the tickets waiting on you from INBOX, each with when it was last updated (amber after 3 hours). Money earned says NOT CONNECTED until sales are connected, every forecast is marked ESTIMATE, and YouTube pay now says about June 2027.
- **Office models.** Main features and hard work now run on Opus; reviews, tests and everything else run on Sonnet. Add the `opus` label to a ticket to put it on Opus; the manager adds it to [P1], epic and HQ tickets. Each job's log shows its model and effort.
- **HQ LIVE ticket filters are back.** A chip for every stage with its count (Working now, In review, Waiting, Blocked, Failed and any other), plus All, Priority and Late. Search finds a ticket by number, title, developer, owner or kind. SHOW MORE adds 40 rows at a time. The chip, the search and the rows shown stay put through the 2-minute reload.
- **HQ has a light theme.** A LIGHT THEME / DARK THEME button next to REFRESH; the choice stays in the browser and dark is the default.
- **Screen-look themes have one home.** The four starter theme palettes (blue and green, blue and purple, burgundy and gold, white and rose) now live in `arvex/themes.py`, with their spoken names and the face page's theme message. The `?demo&theme=` preview keeps a copy that a test checks against it.
- **Air Drums sound better (#1278).** Licence-free samples are used when added (with a source and licence row each), harder hits are louder and brighter on an even curve, the snare buzzes, the hi-hat opens and closes with a pedal key (Q) and chokes like a real one, and the sound starts with less delay.
- **A fast lane for merges.** Approver, approval gate and auto-merge jobs can run on their own runner, named by the `OFFICE_FAST_RUNNER` variable, so they stop waiting behind builds. Not set, nothing changes (#1328).
- **Tighter checks on ARVEX's local servers.** Every page and address on the face's server now refuses requests from other websites, not only the private ones. Set `ARVEX_PHONE_HOST` to your PC's Tailscale name and the iPhone app answers that name only. If it's blank, ARVEX warns you at start. Pairing a phone only accepts the app's own request, so another website can't use up your pairing code.
- **Short office steps skip the builder queue.** `scope`, `start-ci` and `follow-up` now use the fast lane too, and the office alarm pushes when any job has waited 20 minutes for a runner (#1432).
- **HQ LIVE now shows what the old office page showed.** New tiles for spent today, week so far and the GitHub baseline, each with a small line of detail. A yellow "Some numbers may be low" banner appears when the cost scan was cut short. PROBLEMS is two lists, failed runs and failed, blocked or late tickets, so a stuck ticket no longer hides behind old failed runs. Who is working, Review queue and both problem lists have SHOW MORE. The activity chart stacks building, checking and planning, and the footer links to all PRs and Actions.
- **HQ reloads every 2 minutes** (was 5), with a REFRESH button and a countdown. A stalled reload gives up after 20 seconds and the next one still runs.
- **Every office process has an owner.** A PR that adds or changes an office workflow, watcher, script or scheduled task must name its owner and say how it fails at scale, or the approver sends it back.
- **The office PC scripts are in the repo now.** `scripts/office-pc/` has the Delivery Lead, merge helper, merge watch, ask reminder and push sender, with a setup guide for a new laptop. No secrets are in them.
- The office guard's database reads use Gitea's time indexes, so a round takes about a minute instead of up to 21.
- **Gitea and HQ come before the test jobs.** `scripts\gitea\office-priority.ps1`, installed once in `C:\gitea\office-tools`, gives the Gitea service and the HQ web server AboveNormal CPU priority and the job runners BelowNormal, and puts them back every 10 minutes after a restart. `-WhatIf` shows what it would change, `-Undo` puts everything back. It never stops or restarts anything.
- The office guard survives a round that is cut off while saving: its state file is written whole or not at all, and a broken one is read as empty instead of stopping every later round.
- **The office tops up its queue in small steps.** The hourly top-up now adds at most 3 tickets a run and 6 an hour, oldest first, then `priority: high`. It skips tickets labelled `opus` or `release`, and a ticket older than 60 days only goes in once it has a design note. Each ticket it adds gets one short comment saying why and how to stop it.
- **Voice command list in small files.** `docs/VOICE_COMMANDS.md` is now built from one small file per command in `docs/voice-commands.d/` (`python scripts/build_voice_commands.py`), so new commands stop clashing on one shared page. The page reads the same as before.
- **Office runbook in small files.** The office runbook is now built from one file per section and per incident (`docs/office-runbook.d/`, `python scripts/build_runbook.py`), so office changes stop clashing on the same page. The page itself reads the same.
- **Every code role knows the clash rule (#1723).** Developers, engineers, the tech lead, product manager, architect, prototyper, code reviewer, security reviewer and approver all carry the same short "add a feature without clashes" paragraph, pointing to the handbook.
- **Pairing codes stay at the PC.** "Pair my phone" sent from a phone (typed, spoken into the phone or through the Siri Shortcut) now says to pair at the PC instead of giving a code, so one paired phone can't add another. "Forget my phones" still works from a phone. A written security review of the iPhone app and the starter is in `docs/security/remote-review.md`.
- **Licences checked by hand (#1915).** NOTICE now names the licences of clr_loader and kokoro-onnx (MIT) and notes that espeakng-loader bundles eSpeak NG (GPLv3+), next to phonemizer, for the backup voice.
- **Ending game mode.** "Normal screens" (or "back to normal screens") now ends game mode, the same as "game mode off". If voice and the keyboard can't reach ARVEX while the screens are black, creating the file `data/game.stop` (for example from your phone over remote access) ends game mode within 2 seconds; ARVEX deletes the file afterwards, and an old one left from before is deleted when game mode starts.
- **Builders are told when a PR may close its ticket (#1947).** Every developer and engineer role now has the rule "`Closes #N` only when the whole ticket is done, otherwise `Part of #N`", and the PR the office opens itself when a developer pushed a branch without one says `Part of`, so fewer PRs are sent back over that one line.
- **"How fast are you?"** now adds a second sentence with the thinking time on chat turns and on tool turns among your last ten, so you can tell whether Claude or the tools are slow.
- **Faster first word.** Claude now gets only the everyday tools in full on each turn; the rarely used ones are named in one lookup and loaded only when a turn needs them, so Claude has less to read before it starts answering. Greetings and thanks are one Claude call with no tools; questions keep their tools. "One moment." now comes after 0.5 s of a running tool instead of 1 s (never over a confirmation question). `ARVEX_TOOL_SET=all` brings the old behaviour back.
- **Timing in the log.** The `Turn timing` line now ends with Claude's time to first token for each call and how many calls the turn made, for example `, claude 0.9/1.4 s, calls 2`, and the token line shows the whole prompt size.
- **The action log hides every tool's `title` argument** (and any key that contains "title", such as a subtitle), like it already did for bodies and notes. Calendar, media and other titles no longer show in the action log.
- **"Which screen are you on?"** now says where too: "I'm on screen 2, the top middle one." (or the screen's nickname).
- After a face move, ARVEX waits (up to 15 s) for the face to open on its new screen before it replies, so you hear "Moving to…". "Close all screens" right after a move waits for the face too, so it doesn't open again after the close.
- **The face moves faster.** ARVEX now closes its windows itself instead of through PowerShell, waits until the old face (and its WebView2) has really exited, and opens the face on the new screen straight away, without the fixed one-second pause. If anything looks wrong it falls back to the old, slower way.
- **Phone follow-ups are checked on the PC.** Right after ARVEX answers the phone, a hands-free follow-up without "ARVEX" is accepted only for that phone and only for a short window the PC keeps itself; anything later still needs the wake word, and dropped clips leave no text anywhere. After a phone reply the PC mic no longer opens its own follow-up.
- The lights send one combined call per controller with one retry, so a busy PC at start-up still lights them. The update check never opens a sign-in box.
- **CI runs the tests in two parts (#2088).** The test run is split by file into separate jobs (`CI_SHARDS`, default two), so a busy office no longer pushes one long job past the time limit. `python -m pytest --shard 2/3` runs one part locally; a part that gets no test files ends green.
- **ARVEX says before it types or presses keys for you.** "Type ..." and "press ..." now go through the hand-over: ARVEX says "Sir, I need to control the screen for typing your text, please stay away for 5 seconds.", waits until the mouse and keyboard are still, types, puts the mouse back and says "OK sir, continue." If you grab the mouse first it asks "Shall I carry on?" and types nothing unless you say yes. The spoken yes before typing is still needed.
- **Pull requests put a third of the test load on the office's runners.** A pull request's tests (and the office's own CI runs) now use Python 3.12 only, unless `CI_PR_PYTHON` says otherwise; main still tests 3.10, 3.11 and 3.12 on every push. A new push to a branch cancels its older run, and the same commit is never tested twice.
- **The office's Delivery Lead round usually ends near 5 minutes when the office is busy.** Each guard now gets 60 seconds of its own Gitea calls, and the conflict check stops starting new pull requests after 90 seconds. Optional guards don't start after 4 minutes, and the speed check never waits more than 30 seconds for HQ or Gitea. The alarms (stuck office, missed promises, the digest and red tickets) keep their later 7.5-minute line, so a busy round still raises them. Whatever is left over runs in the next round. A round with Gitea slow on every call can still take up to about 9 minutes, under the 10-minute red. On 27 Nov rounds took up to 13 minutes.
- Raw-clips edits punch in lightly (about 1.12x, centred) on every other jump cut of the same clip, so cuts read as zoom cuts.
- The raw-clips render is now written lossless, so the caption burn is the only lossy video encode (sharper Shorts; the kept render is bigger on disk).
- The "release overdue" self check now counts from when the major feature finished, the same age the health report gives (#2212).
- Disk shrink: the diskpart check and the restore wait share one tasklist helper, so a fix to one is a fix to both (#2215).
- Keep-running: a restart held back by the 10-minute gap is pushed once with its time, and the docs say how to really stop ARVEX in hidden mode and that the wake word and microphone stay on this PC (#2220).
- **No ticket waits for your live test any more.** The office's idle guard no longer holds tickets back just for your test (it still holds them for your decision, a step only you can do, or a camera). They go on your test checklist once merged.
- **Merge first, test in batches.** Approved PRs with green checks merge without waiting for your live test. Once a day at most, a "Test checklist <date>" ticket lists what merged: a box per feature with what to try, where and what should happen. Tick a box and its finished tickets close as tested (one with work still left stays open); comment a bug in plain words and it becomes a ticket; comment "confirmed" when you're done. Until then a push reminds you every 15 minutes, never from 11pm to 7am.
- **Usage pacer, part 2a.** The office's boost (extra developer slots and Fable overflow when it falls behind) now measures against the same straight line to 98% at the Monday 10am reset that HQ's "Usage pacer" card shows, so the card, the round log and the boost agree on the gap. The Delivery Lead keeps a pacer step: step 1 at more than 3 points behind (the boost), steps 2 and 3 at more than 6 and 10 behind are worked out and shown but change no runners yet. Your PC (DILSHAN) never goes past step 2 on weekdays 9am to 5pm. The burn guard, a paused office, low disk, the battery guard and PRIVATE in use or low on memory hold the step, and the card and the log name which one. The boost itself doesn't wait for these guards yet (that comes in part 2b), and the card and the log say so. Nothing new is invented to use up usage: only tickets already in the queue start.
- **Faster test queue.** Pull requests and merges run a short smoke check; the full test suite runs once a night and a failure becomes a high-priority ticket. The security tests still run on every pull request.
- **One release a week.** A new version now comes out on Monday after 10am (Melbourne time), and only after the nightly full test run passed. If that run fails, the failure is fixed first and the release follows the next clean run that week. A week with no changes has no release, and closing a feature ticket no longer starts one. Updating the laptops stays a separate step. 0.0.15 goes out at the first clean nightly run, without waiting for Monday.
- Tapping an office phone alert opens the office thread (`ARVEX_OFFICE_THREAD_URL`), and every office alert sent is written to `C:\gitea\log\ntfy-sent.log` so the thread can look up the one you ask about.
- **Phone roles follow the free-only plan (#45).** The integrations, iOS, mobile QA and reliability roles now plan Telegram, ntfy, Web Push, Tailscale, the home-screen web app and Apple Shortcuts, and stop to ask before anything paid.
- "Move to screen 2" now reads your screens again first, so a screen plugged in after ARVEX started can be used.
- The "N jobs running" strip on the face now updates as jobs start and end.
- "Open the office dashboard" now opens the live office page on your Gitea host; the old GitHub Pages link is gone.
- **The iPhone app says when ARVEX is on its way.** While ARVEX loads on the PC, the app shows "ARVEX is starting…" instead of the Start button, and connects by itself when it's ready. If it hasn't come up about 2 minutes after you press Start, or is still loading after that long, it says "ARVEX didn't finish starting" and gives the button back. After updating, sign out of Windows and back in once (or restart the PC), so the PC's starter runs the new version.

### Fixed
- **Another program on ARVEX's ports is named.** When something else holds the face address (8765), ARVEX no longer stops with a bare bind error: the window says which program and process it is, waits for a key, and sends the same words as a phone push if ntfy is set up (the push says "a program" instead of its name, since the ntfy server may be public). When something holds the phone address (8766), ARVEX still starts and says once that the phone app won't reach it until that program is closed. ARVEX never closes the other program itself.
- **Only one starter.** A second starter (from the venv or the system Python) sees the first and closes by itself, so the phone's Start button always reaches the one that runs.
- **HQ hand control:** leaving CARDS or MAP with your fingers still pinched no longer taps whatever is under the dot on the new tab, and turning Hand off while the hand model loads now frees it instead of leaving it in memory.
- **HQ MAP:** the group lit by a hand swipe stays lit when the window is resized.
- **More tickets show an ETA on HQ (#1233).** The dashboard now understands ETAs written as "6 Nov", "Fri 27 Nov", "tomorrow" or "half a day", not only dates like 2026-11-06 and "2 days".
- **TICKETS no longer says "no ETA yet" for tickets that have one.** Most ETA lines read like "earliest Wed 25 Nov 6pm", which has no date the office data can work out, so the tab dropped them. It now shows the line as written, and "ETA not set" only for tickets without an ETA line.
- **A broken history.json no longer stops HQ.** CHARTS says "Charts unavailable" and the other tabs still draw.
- **Apify earnings come from your export file.** Apify has no earnings API we could confirm, so ARVEX no longer tries a guessed web address that would have failed. Save the Analytics export from the Apify Console (Insights, then Analytics) in `data\earning\apify\` and ask **"how much did Apify make last month?"**; ARVEX reads the newest `.csv` file there, and a month is only called final when the export was saved after the payout invoice. With no export it says "I don't have an Apify export yet; save it to data/earning/apify." and the check on the 1st stays quiet. A file it can't read gives "I couldn't read the Apify export", and an export without that month says to save a newer one, never a guessed amount. `APIFY_TOKEN` isn't needed for this.
- **The office alarm sees the real test queue.** Waiting jobs are now counted from Gitea's queued-jobs list, so "the test queue is long" can fire, and an unreadable queue says unknown instead of 0. Jobs asking for a runner label nobody has (like `macos-latest`) no longer make the queue look long or stuck; the queue lines show them as "unrunnable". When `OFFICE_FAST_RUNNER` is set and its runner goes offline, the alarm pushes a message naming it (#1334).
- **HQ data.** One slow job list read no longer stops the whole HQ update, so the inbox stays fresh.
- **The office no longer stalls on a job no runner can take.** A queued run for a label no runner has, such as `macos-latest`, doesn't stop new tickets any more, and the manager's log names the runs it skipped. iPhone work runs on Linux until a macOS runner exists, so it can't get stuck the same way.
- **HQ WATCH.** The tab now shows the full bug watch dashboard, with the same sections and the same numbers as the standalone page.
- **Runner DILSHAN-3 is watched again, and an old runner row can't hide a stopped runner,** so a stop like the one on 6 November is pushed within about 15 minutes.
- **One queued run no longer stops the office.** New tickets keep starting until 25 office runs wait for a runner. `OFFICE_MAX_WAITING_RUNS` changes that number, and `0` turns the limit off.
- **A pause you asked for now lasts.** The manager only lifts a usage pause on its own. Any other pause stays until someone removes the label, and once it's off the office goes back to normal, with no one-ticket check.
- **YouTube numbers when YouTube is down, slow or empty.** "How's the channel doing?", "Which Short did best?", the YouTube report, the channels round-up and Short ideas now say plainly that YouTube isn't answering, within 10 seconds instead of up to 25, and never "That didn't work". When YouTube has no numbers yet, ARVEX says so instead of reading out zeros, writes no empty report, and no longer calls your channels "not connected".
- **HQ no longer guesses your weekly usage.** HQ and the office page worked out a percent from the office's own dollar estimate, so they could say 68% while your real Claude meter said 45%. They now say "not checked", and any dollars are called an estimate. A real percent shows only when a measured reading exists.
- **Office reviews at max effort.** Office jobs at max effort now get up to three times their turns (twice at xhigh), at most 90 a run, so reviews no longer stop halfway and hold up merges.
- **ARVEX can stay up on its own.** With `ARVEX_KEEP_RUNNING=1` it starts with no console window and comes back 2 minutes after a closed window, a kill, a crash or a reboot, and you get a push each time. A stop by voice stays stopped.
- **HQ data stays fresh, and your phone tells you when it doesn't.** A busy office made one HQ refresh take longer than its 10 minutes, so Windows skipped the next one and HQ showed data up to 27 minutes old. Reading the job cost logs now stops after 2 minutes (the rest wait for the next refresh), two counts come from Gitea's own database instead of many slow API pages, and each refresh logs how long each part took. The office alarm pushes once if HQ's data is over 20 minutes old or missing, and once when it is fresh again.
- **ARVEX can't lose its voice without you knowing.** It now tests its voices a minute after each start and every hour, and tells you if there's no voice or no backup voice. `ARVEX_VOICE_CHECK_MINUTES` changes the timer, and `0` turns it off.
- **A slow moment no longer changes the voice.** The online voice gets 8 seconds instead of 5 before the backup takes over.
- **The phone tells you when ARVEX nearly heard you.** In hands-free mode, a clip that comes close to the wake word, says it only at the end, or has a second or more of speech with no words, now shows a short line instead of nothing. Room talk such as "How are you?" stays quiet.
- **HQ no longer asks for `cards.json`,** which logged a 404 on every load.
- **ARVEX hears you faster.** The speech model warms up at start, so your first sentence isn't the slow one. It also uses up to 8 CPU threads, fewer on a PC with fewer cores (`ARVEX_WHISPER_THREADS`), and ARVEX runs above normal priority so a busy PC holds it back less.
- **No more Voice ID popup.** If Voice ID isn't set up, ARVEX says so in one line instead of opening a popup.
- **The 2am backup no longer fails office jobs.** It waits (30 minutes at most) until no runner has a job running and holds the runners on the host before it stops Gitea, then starts Gitea and the runners again. If a job still fails while Gitea is down, the hourly office self-check pushes you once with how many to rerun.
- **A first-priority ticket no longer waits behind the usage check.** After a usage pause the office still starts one ticket at a time, but one `priority: high` ticket at a time now starts even while another runs. The daily cap, slots, merge-first, calm pace and runner-queue limits still apply.
- **Shorts always go up at full quality.** When a Short is made, ARVEX notes its size, resolution, bitrate and fingerprint. If the file about to go up doesn't match (a squeezed or re-encoded copy), "upload the Short" stops before anything is sent and says "it isn't the full-quality render, so put the Short together again and approve it". Older Shorts must be at least 1080x1920. Nothing is ever shrunk to fit a size limit (#1492).
- Your shared owner rules in `docs/owner-rules.md` are no longer cut off at the end: each rules file now has its own size limit.
- **HQ WATCH can't go stale any more.** ARVEX starts the live feed behind HQ WATCH when it starts, and again whenever the feed stops. `ARVEX_WATCH_FEED=0` turns this off.
- **Sent-back PRs no longer get stuck.** A fix round that made no change is tried once more after 12 hours, and after that the PR is flagged for a person.
- **Approved PRs that sat unmerged with no reason.** The office health check counted checks the mergers never read
  (the approval gate's own job, a "Role on label" job that never finishes), so an approved PR read as "other checks
  failed" and nothing was started. It now names the real blocker (CI failed, still pending or never ran, no
  `ready-to-merge` label, or not merged) and starts CI or the auto-merge where that is safe. An approved, green PR
  the approver's verdict step never labelled `ready-to-merge` now gets its own ticket, instead of a red line nobody owns.
- **Office runners restart again.** The office alarm now starts the scheduled tasks `ARVEX runner 2` and `ARVEX runner 3` (the names the Docker guard already uses), so a stopped test runner is restarted instead of staying offline.
- **A runner can't stay stopped after the 2am backup.** The backup now writes down which runners it held before stopping each, and the next backup starts any that a killed run left stopped. A runner that won't start again stays on the list.
- **One milestone list for the office.** The milestones the office may build (`OFFICE_MILESTONES`) are now also the ones the hourly queue top-up keeps filled, so adding one (v0.1.0 was missed) no longer leaves the queue empty. An empty list still queues nothing by the bot, and only you change it. The top-up now pushes you once when the queue has been dry for 2 hours with a developer slot free, with the fix, and not again until it has been fed and run dry again. The HQ page shows `queue: N ready, refill: ok` or `refill: dry since <time>`.
- **Approved PRs no longer wait hours behind a cancelled check.** Each PR now has its own approval-gate queue, so one PR's gate run can no longer cancel another's and leave its check red. The Delivery Lead also skips a PR whose approval gate is red, says so once on the PR, and hands over the next approved one.
- **Work mode holds until you resume it.** When the office runners are paused (`docker_guard.py pause`, low disk or Docker down), their tasks are also disabled and start through a check that does nothing while the pause is on, so logging on again or waking the PC no longer starts them. The health page shows "Work mode: runners held since …" and turns red if a runner runs anyway.
- **Docker's disk file on the office PC stops filling up between low-disk spells.** Once a day, whatever the free space on C:, the office removes Docker's old build cache and leftover image layers (only what it can rebuild). Before, it did this only once C: was already under 25 GB. If that clean-up fails, you get one push, and it tries again every 6 hours. A disk file that is already big still needs the one compact command the low-disk push gives you.
- **The laptops answer the phone at any hour.** A laptop's Remote Control session that sat idle overnight could be parked by the Claude app while it still looked "running", so a message from the phone went unanswered until someone woke it by hand. Keep-warm now ends and starts a session that has done nothing for 40 minutes (never in the middle of a reply), so it is fresh when you message it. If that refresh keeps failing, the office alarm pushes you once, and **"ARVEX, is the laptop ready?"** says "not answering". Re-run `scripts\install-rc-keepwarm.ps1` once on each laptop to add the hook it needs.
- **No runner windows popping up on the office PC.** The office's test runners now start with no console window: the start wrapper runs with `pythonw.exe` and gives the runner a hidden console, so a gentle restart can still stop it between jobs. On the PC, run `scripts\gitea\join-runner.ps1 -WrapOnly -TaskName "ARVEX runner 2"` (and the same for runner 3) once; it takes effect from each runner's next start, never mid-job.
- **The mouse between DILSHAN and PRIVATE comes back by itself.** A watchdog on both PCs checks every minute, starts Mouse Without Borders if it stopped and restarts it when the other PC can't be reached (direct home network first, Tailscale as the fallback). Each restart is logged, and more than 3 in an hour sends you a push.
- **The desk moves to a preset the first time, even after the keypad has gone to sleep.** The desk's keypad sleeps, and its first press only wakes it. So now every preset move (standing on wake, sitting on goodnight, and "desk preset 2", "standing desk" or "sitting desk") presses the preset twice, 1 second apart. "Stop" or the Stop button during that second sends no second press.
- **One face only, on the top screen, after the wake show.** With the wake show on both laptops, the face now opens on the screen where the show's sand ends (TOP on DILSHAN), even if `ARVEX_FACE_SCREEN` in `.env` names another screen. PRIVATE opens no face window, only its side screens. If the route's face screen isn't plugged in, ARVEX uses `ARVEX_FACE_SCREEN` as before and says why in the log. Asking "put your face on screen 3" while the show is on gets a short answer that the show's route decides the screen.
- **The sand window process exits cleanly.** After each show it ends with code 0 instead of crashing on the way out, and the log shows its exit code every time. It now starts at normal priority so it is up in time for the first show, and its `ready` line says how late it was.
- **"Yes start" is a yes.** When ARVEX asks "Shall I go ahead?" (or whether to start the daily log), "yes start", "yes please", "yep", "ok yes" and "go ahead" all count as yes, and "not now" counts as no. Before, "Yes start" to the daily log got "Very well, no log."
- **ARVEX asks again instead of guessing.** An answer it can't read as a clear yes or no ("hmm", "maybe") gets one "Sorry, was that a yes?" with a fresh 10 seconds. A second unclear answer leaves it and says so. A strong action still needs "yes, do it", and voice lock is unchanged.
- **No "One moment." over a question.** When Claude calls a tool that asks you first (filing a ticket, sending an email), ARVEX no longer says a filler line before the question or while it waits for your answer. Other slow tools still get one.
- **More ways to ask for a ticket, with no wait for Claude.** "Open an issue for the face freezing", "file a bug that the lights flicker", "make me a ticket for…", "log a bug about…" and "add a new ticket called…" go straight to the read-back. "How many open issues are there" and "why couldn't you create a ticket" still never file anything.
- **"Start keeping a daily logs" starts the daily log.** So do "log our chats", "remember our chats each day" and "turn daily logging on": each gets the same question as "turn on the daily log", instead of Claude saying it can't.
- **ARVEX files a ticket when you ask in your own words.** "File a bug that the lights flicker" or "get the office to look at the desk lag" now ends in the same read-back and "yes" as "create a ticket, …", instead of "I don't have a ticket tool this turn". Extra details go in a short note of up to 50 words that the read-back says in full, so nothing is filed that you didn't hear: code blocks and link addresses, which the voice skips, are left out of the ticket too. A title that looks like a secret is refused, and the title is never written to the action log. When the token is turned down, ARVEX now says the Gitea token in its settings needs checking instead of reading out the variable name.
- **"Create a ticket, …" gives up after 8 seconds** if the office's server doesn't answer, and says it couldn't tell whether the ticket went in, instead of waiting on a stuck server.
- **The phone starter no longer runs old code after an update.** Updating ARVEX didn't restart the starter, so on 23 Nov the phone's "Start ARVEX on the PC" did nothing. The starter now checks about once a minute which code is on disk and hands its port to a fresh starter when it changed (never while ARVEX is loading or the update is still installing). If the new one doesn't come up, the old one keeps serving, so the phone never loses its Start button.
- **Every phone request is in `logs\starter.log`.** Each line has the time, the request, its status and what the starter did (`started`, `already running`, `refused: no token`, `rate-limited`, `not found`), with no tokens or query strings. The phone's status checks every 3 s share one line a minute, so the log keeps its start history.
- **An old lights zones file is named plainly (#1978).** A zones file in the old prototype shape (one `wled_host` and an LED range per zone) now logs one clear line saying so and what the new shape looks like, instead of a puzzling zone error.
- **PRs no longer go round and round on a merge of main or a PR text edit.** The office's builders can't do either, so a PR that needed one was sent back again and again with nothing changed. The Delivery Lead now does both itself every 10 minutes, and the office's managers put any blocker like this ahead of new features.
- **One face only, whichever laptop starts first.** With the wake show on both laptops, the laptop that doesn't own the face used to ask the other laptop once at start-up. If the other ARVEX wasn't up yet, it opened a face of its own and kept it. Now it opens only its background screens and keeps checking every few seconds over the show's link. It opens its own face only if the other ARVEX hasn't answered after `ARVEX_SHOW_PEER_WAIT` seconds (60 by default), so a laptop on its own still gets a face. If the other ARVEX answers later, that face closes again. The laptop with the face (DILSHAN) never waits. "ARVEX, show your face here" opens the face on the waiting laptop at once, and "where is your face?" says which laptop has it and why.
- **Slow-reply alarms that weren't slow.** A typed or phone question asked after ARVEX heard only a cough, an "um"
  or its own voice was timed from that old sound, so it looked like a slow spoken reply: the bug watcher filed
  "ARVEX answers are slow" and "why were you slow?" blamed speech to text or the AI service. Each turn is now timed
  from its own words only.
- **Full test run on a PC without the dev packages.** The voice receptionist and RapidAPI checker tests now skip with "httpx is not installed" or "cryptography is not installed" instead of stopping the whole run at collection, so the pass/fail count from a Windows run is trustworthy.
- **ARVEX now really runs at above-normal priority on Windows.** "Couldn't raise ARVEX's priority" appeared at every start because of a bug in how ARVEX called Windows, not because Windows refused. If Windows ever does refuse, the warning now says why, once.
- **Echo cancelling comes back by itself.** When the recorder of the PC's sound stops, ARVEX now starts it again after 5 seconds, then 15 seconds, 1 minute, 5 minutes and every 15 minutes, and echo cancelling is on again as soon as it answers. Before, it stayed off until ARVEX restarted. The log says it once per outage and once when it is back.
- **An over-long rules file keeps whole rules.** If `owner-rules.md`, the private rules file or the office lessons ever grow past their limit, ARVEX now keeps every rule that fits whole and says in the log how many rules and other lines were left out. A file written as plain sentences keeps its whole lines that fit, and if even the first rule is too long, ARVEX keeps what fits and says so. Before, it cut the text mid-rule and only said "its end was cut".
- **Fewer "can't read Gitea" lines when the office server is down.** When ARVEX's office alerts can't reach Gitea at all, the log now says so once per outage, waits longer between tries, and says once when Gitea answers again. Before, each of the four checks logged its own line every time it dropped out.
- **Tests can no longer restart Docker or the office runners for real.** Any test that tries to run `docker desktop ...`, start Docker Desktop, shut WSL down or change an office runner task now fails, so a test run on an office PC can't take its runner down (27 Nov: one did, and PRIVATE's runner went red for half an hour).
- **No false "ARVEX has no working voice" alert when the PC is just busy.** When the voice check's only failure is running out of time, ARVEX waits for a second slow check in a row before it pushes the urgent alert. A voice that errors or gives no sound is still reported at once.
- **"Close the panel" no longer goes to Control Panel on Windows.** With the voice gate or the memory page open, "close the panel" closes that panel on the face. Before, on a Windows PC, ARVEX's app list matched it to Control Panel.
- The theme colour check no longer accepts a colour with a trailing newline, matching the face page (#2195).
- The offline voice check fails hearing when Whisper had to fall back to another model (and names the model it heard with), says when a local brain is set up but did not answer, and gives up on a stuck step after 3 minutes (#2196).
- The local model benchmark scores PASS exactly as ARVEX hands over, counts curly-quote "can’t" as honest, and leaves failed calls out of the reply times (#2197).
- Office local brain: an unexpected reply shape or a reply cut off mid-way falls back to Claude with its reason instead of raising (#2198).
- The office manager links an open pull request to its ticket by "Part of #N" or its office/issue-N branch too, so a fallback PR no longer leaves its ticket looking orphaned (#2199).
- The Delivery Lead takes a PR off the merge plan as stuck only after an hour, longer than CI's 45-minute limit plus queue time, so a slow but passing run is not released early (#2200).
- Lights: finding a moved WLED controller keeps its time limit even when the deadline passes during the connect; no request is sent after it (#2201).
- HQ gallery: a page restored with the browser's back button shows the empty room again, not a blank one, and with reduced motion a sideways drag turns in one step instead of smoothly (#2202).
- Health digest: a security audit title with a future date, or filed by anyone but the audit bots and the owner, no longer silences the "audit stopped" alarm, and a stored date that does not parse no longer stops the digest (#2203).
- Camera Move Prompt Cards pack: its tests now run in CI, a real Chrome PDF proves the 21-page count, a print page can no longer spill onto a blank page, and the preview fits a phone screen (#2208).
- "What is ticket N?": the PR checks are still read when slow ticket and PR reads used up the time, so a readable PR says its check colour (#2209).
- Wake show: when the sand child fails, its error is printed (and a "done error <type>" line reaches ARVEX's log) instead of being lost behind "code 1" (#2210).
- Office health: with no pause on, a runner task left disabled (so it would not start at logon) is now a red Docker guard row that says how to enable it (#2211).
- Room show: the face window draws its own sand only when the overlay forms the face on the same screen; when the face forms on another screen, the face window waits and forms when the sand arrives, with no sand of its own. A stop no longer waits on a slow monitor read, and a stop during that read starts no sand (#2213).
- The built config files (.env.example and docs/CONFIGURATION.md) are no longer union-merged, so a clash shows as a real conflict fixed by running the build, and ARVEX_WEB_SEARCH is set once in .env.example (#2218).
- The approver's risky-file list now includes main_reexports.py, console_window.py and winman_win32.py, split out of risky modules (#2219).
- A spoken yes/no question ends when the microphone stops mid-answer, as a listen turn does, and counts as no answer, never a yes (#2221).
- **The TV duck hotkey turn test no longer fails on slow Windows runs.** It now waits for the sound to go down instead of reading it the moment the face shows "thinking", and its fake always turns the sound down late, so the slow-PC order is tested on every run.
- **Security scan passes again.** The persona training call that reads two local files is marked as safe, with the reason.
- **Office: a ticket whose "Part of" PR merged is built again at once.** It goes back to the queue in the same manager round instead of an hour later. A PR closed without merging still waits an hour, in case a replacement opens. The manager log no longer lists released, looping or on-hold tickets as "in-review but has no open PR" (#2274).
- **Office: no more tickets frozen in review.** A ticket that has kept `in-review` for over an hour with no open pull request (none was opened, its "Part of" PR merged, or its PR was closed) loses `in-review` and is ready to build again, with one comment saying why. A ticket that bounces back twice with no new PR is named on the Ops health page instead of looping (#2274).
- **Queued tickets always get a milestone.** `gh issue create` with `office-queue` uses the milestone the rules pick, or "Office wiring" when they pick none; the burn guard and the empty-queue ask file theirs in "Office wiring"; and every Delivery Lead round (not once a day) does the same for any queued ticket with no milestone. A ticket that already has a milestone is never moved, so your `OFFICE_BOT_QUEUE_MILESTONES` limit still decides where the robot's label starts work. On 30 Nov three queued tickets had no milestone, so the office sat nearly idle from 5pm to 9:30pm.
- **A queued ticket the office may not start tells you why.** When a queued ticket sits in a milestone that isn't in `OFFICE_MILESTONES`, it gets one `### office` comment naming the milestone: add the milestone to the list (or move the ticket to Office wiring, when that one is on it) and it starts. The office never moves it for you.
- **A red check on main now alerts at once.** When CI or the Security scan fails on a push to main, or the same check
  fails on 3 open PRs within a day, you get one phone push within 15 minutes and the office gets a high-priority
  "Bug: main is red" ticket with the run link (and the failing line when main itself failed). It closes itself when
  the check passes again.
  The Security scan now also runs on every push to main. On 29-30 Nov it was red for 41 hours and nothing said so.
- **Noise no longer ends the turn.** After a mumble ARVEX says "Sorry, I didn't catch that. Say it again?" and listens once more, so you don't need the wake word again. A second mumble, silence or "stop" ends it quietly.
- **The log says why a phone disconnected.** The line now has the close code and a short reason (client closed, connection lost, error, unpaired, server shutdown), never a token or words.
- **The iPhone app offers Start again when it opens while ARVEX is closed.** Since 0.0.12, two of the app's files weren't kept for offline use, so an app opened fresh while ARVEX was closed could show no Start button at all.

### Config changes
Compare your `.env` with the new `.env.example`. Everything new is off or blank (nothing changes until you set it) unless a default is given here.

- **Changed defaults:** `ARVEX_TOOL_FILLER_DELAY` is now `0.5` (was `1.0`), and `ARVEX_MISHEAR_LOG` is now `on` (was `off`; an old `.env` that says `off` keeps learning off). `ARVEX_WEB_SEARCH` moved to the top of the file, same value.
- **On by default:** `ARVEX_TOOL_SET=core` (`all` for the old behaviour), `ARVEX_SINHALA_VOICE=si-LK-SameeraNeural`, `ARVEX_VOICE_CHECK_MINUTES=60`, `ARVEX_GLITCHES=true`, `ARVEX_TV_DUCK=on` with `ARVEX_TV_DUCK_PERCENT=20`, `ARVEX_QUICK_LISTENING=on`, `ARVEX_COMMAND_ROUTER=on` (with `ARVEX_ROUTER_MODEL=claude-haiku-5-5`), `ARVEX_AIR_CONTROL=true` (still off at every start until you ask), `ARVEX_WATCH_FEED=1`, self-update (`ARVEX_AUTO_UPDATE`, blank = on), and the lights (`ARVEX_LIGHTS`, blank = on, but the example zones file sends nothing).
- **Other defaults:** `ARVEX_FACE_LAYOUT=desk`, `ARVEX_DAILY_LOG_DAYS=90`, `ARVEX_CALL_SCRIPT_MODEL=claude-sonnet-5-5`, `ARVEX_CALL_RECORDING=false`, `ARVEX_TV_KIND=lan`, `ARVEX_KEEP_RUNNING=0`, `ARVEX_MEETINGPORT=false` (hotkey `ctrl+alt+m`), `ARVEX_WALL_TOUCH=false`.
- **New, blank until you set them:** the desk (`ARVEX_DESK_URL`, `ARVEX_DESK_KEY`, `ARVEX_DESK_UP_ON_WAKE` and the other `ARVEX_DESK_*`), the wake show (`ARVEX_SCENES`, `ARVEX_SHOW_*`), the TV (`ARVEX_TV_HOST`, `ARVEX_TV_MAC`, `ARVEX_TV_SCREEN`), the local brain (`ARVEX_LOCAL_TOOLS`, `ARVEX_LOCAL_VISION_MODEL`, `ARVEX_MEMORY_EMBED_MODEL` and their `_URL`s), `ARVEX_LANGUAGE`, `ARVEX_YT_IDEAS_STATS`, the muscle switch (`ARVEX_EMG_*`), `ARVEX_OFFICE_THREAD_URL`, `ARVEX_DISK_MIN_GB`, and office-PC-only settings (`ARVEX_RC_*`, `ARVEX_MERGE_QUEUE*`, `ARVEX_WATCH_*`, and the office alarm's file paths).
- `APIFY_TOKEN` is no longer needed: Apify earnings come from the export you save in `data\earning\apify\`.

### Install on Windows (or update)

1. Open the [Releases](https://github.com/arvex-arvian/ARVEX/releases) page and download **ARVEX-Setup-0.0.15.exe**, or **Source code (zip)** for 0.0.15 and extract it to a new folder.
2. Copy your `.env` file from the old ARVEX folder into the new one, and add any settings above you want to use.
3. With the zip: open Command Prompt in the new folder (click the address bar, type `cmd`, press **Enter**), then run `scripts\setup.bat` and wait for **Setup complete.**
4. Run `.venv\Scripts\python -m arvex --version`. You should see `ARVEX 0.0.15`. Then `scripts\run.bat` starts ARVEX.
5. If you use the iPhone app's Start button, sign out of Windows and back in once (or restart the PC) so the starter runs the new version.
6. The first-time guide with every step (Python, API key) is in the 0.0.1 notes below.

### Try it

Go through section 12 ("New in 0.0.15") of [docs/TESTING.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/TESTING.md), then the rest of the page. Report anything wrong as a [new issue](https://github.com/arvex-arvian/ARVEX/issues/new) with the label `bug`.

### Going back
Keep the old ARVEX folder and its `.env`. To go back, open Command Prompt in the old folder and run `scripts\run.bat`. With Git: `git checkout v0.0.14`, then `.venv\Scripts\python -m pip install -r requirements.txt`. Self-update only runs on a Git copy on `main`, so a folder checked out at `v0.0.14` stays there.

## [0.0.14] - 2026-11-05

### Throw windows between screens, calendar events from your phone and a channel round-up

You can now throw a window to another screen by voice, add calendar events through the Siri Shortcut, and ask how your YouTube channels are doing. ARVEX also stops cutting itself off at the start of its own answers.

### Added
- **Channel round-up.** Ask **"how are my channels doing?"** (or **"how is Byte doing?"**) for a short spoken round-up per channel: views and new subscribers over the last 7 days, the best Short, and what waits on you. Nothing is sent to Claude. One YouTube sign-in covers one channel, so the others say "not connected yet" for now.
- **Throw a window to another screen.** Say **"throw this to the left"**, **"send this down"** or **"move this to the left screen"** and ARVEX moves the window you were using to the nearest screen in that direction, keeping its size (shrunk to fit a smaller screen, still maximised if it was). It says "It's on screen 2." when done, "There's no screen that way." when nothing lies in that direction, and "I only see one screen." with a single screen. It never moves ARVEX's own windows.
- **Add calendar events from the phone.** Through the Siri Shortcut say **"put lunch with Sam in my calendar tomorrow at 1"**, **"add dentist to my calendar Friday at 3"** or **"schedule a call with the accountant for Monday at 10"**. ARVEX reads it back ("Lunch with Sam, tomorrow at 1 pm, for an hour. Add it?") and adds it to the iPhone calendar only after a "yes". An event for today also shows in "what's on today?", free time and the 10-minute warning. Needs the new **Add New Event** branch in the Shortcut (see `shortcuts/README.md`). At the PC, ARVEX says it can only do this through the phone for now.

### Fixed
- **ARVEX no longer interrupts itself at the start of a clip.** For the first 1.2 seconds of a spoken clip, ARVEX's own voice coming back through your speakers is no longer taken for you talking over it.

### Config changes
None. No new settings, and `.env.example` is unchanged.

### Install on Windows (or update)

1. Open the [Releases](https://github.com/arvex-arvian/ARVEX/releases) page and download **Source code (zip)** for 0.0.14. Extract it to a new folder.
2. Copy your `.env` file from the old ARVEX folder into the new one.
3. Open Command Prompt in the new folder (click the address bar, type `cmd`, press **Enter**), then run `scripts\setup.bat` and wait for **Setup complete.**
4. Run `.venv\Scripts\python -m arvex --version`. You should see `ARVEX 0.0.14`. Then `scripts\run.bat` starts ARVEX.
5. The first-time guide with every step (Python, API key) is in the 0.0.1 notes below.

### Try it

Go through section 11 ("New in 0.0.14") of [docs/TESTING.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/TESTING.md), then the rest of the page. Report anything wrong as a [new issue](https://github.com/arvex-arvian/ARVEX/issues/new) with the label `bug`.

### Going back
Keep the old ARVEX folder and its `.env`. To go back, open Command Prompt in the old folder and run `scripts\run.bat`. With Git: `git checkout v0.0.13`, then `.venv\Scripts\python -m pip install -r requirements.txt`.

## [0.0.13] - 2026-11-05

### More Shorts styles, shop and platform checks, a hand-controlled HQ and a self-watching office

You can now create office tickets and list open PRs by voice. New Shorts styles (Top 5, stickman, dialogue, stopwatch), weekly free Shorts, Flow clips and a Sunday Short cut from Nova's long video join the Shorts autopilot, and it checks every live Short after upload. The shop check now covers Apify, Leanpub, Payhip, Gumroad and PeoplePerHour, with Freelancer, Legiit and others read each morning. ARVEX HQ gets hand control, real numbers on more cards and a JOBS tab, and the office watches itself and pushes your phone when something is stuck.

### Added
- **AI coding-agent setup gig.** The freelance list has a new service, "AI coding-agent setup" from 60 dollars: guard rails so a team's AI coding agents work safely (repo rules file, CI checks on agent PRs, least-privilege tokens, branch protection). **"What services do we offer?"** (or the shorter **"what do you offer?"**) now names it, and the gig check scores jobs that mention Claude Code, coding agents, Cursor AI, GitHub Copilot, MCP servers or an AGENTS.md against it. The paste-ready Fiverr, Upwork and PeoplePerHour texts, the cover and the delivery kit are in `dilshans-requests/earning/round-2/`, with a dated checklist (Fiverr swap on 3 Nov, Upwork after 4 Nov). ARVEX never publishes or bids.
- **Apify paid tools.** The SSL Certificate & Uptime Checker and the Dockerfile Best-Practice Checker, two Apify Actors you publish yourself, are in `dilshans-requests/earning/round-2/apify/` with their 61 tests running in CI and a README with your steps (sign up, verify ID, payouts, Publish).
- **Apify earnings by voice.** Say **"how much did Apify make this month?"** or **"... last month?"** and ARVEX answers in one sentence, "Apify made about $12.40 so far this month.", with one read-only request to Apify. Needs `APIFY_TOKEN` in `.env`; without it: "Apify isn't connected yet."
- **The Apify check.** On the 1st of each month at 9 AM the autopilot checks last month's Apify earnings once, even across restarts, and tells you the first numbers are in (the note never carries the amount; ask by voice for it). "Run the Apify check now" and "skip the Apify check today" work like the other jobs. Skipped quietly while Apify isn't connected.
- **Leanpub sales.** With `LEANPUB_API_KEY` and `LEANPUB_BOOK_SLUG` set, "any sales today?", "how are sales?" and "best-selling product?" count Leanpub beside Gumroad and say which shop: "Three sales today, $24.10 after fees: two on Gumroad, one on Leanpub." Ask one shop with "how are sales on Leanpub?" or "how are sales on Gumroad?". The 7 AM sales check syncs both. Read-only, and no buyer name or email is saved. Without the Leanpub settings, Gumroad answers are as before.
- **PeoplePerHour message alerts.** When a PeoplePerHour buyer messages you, the hourly gig check says "You have a new PeoplePerHour message." (or "You have 3 new PeoplePerHour messages."), once per message and held in quiet hours. Ask "any PeoplePerHour messages?" for the count of unread ones. ARVEX only counts them: it never reads out the buyer's name, the text or a link, and never replies, marks them read or deletes them. Only mail from peopleperhour.com counts.
- **PeoplePerHour offers, one a day.** `dilshans-requests/earning/2026-10-29-peopleperhour/` has seven offers (your Fiverr gigs A to G), one a day, for ARVEX's browser to fill in. You only sign up, verify your ID, connect payouts and press Publish. With its launch research page.
- **The shop check.** Every morning at 7:30 the autopilot counts new sales and messages on Apify, Leanpub, Gumroad and People Per Hour from their mail, and drafts a reply to each new message for you to paste on the site. One "send N shop reply drafts" item waits for your OK; nothing is sent. Ask **"how are the new shops doing?"** for today's counts, say **"run the shop check now"** to run it at once, or **"skip the shop check today"**. Counts only: never amounts, names or emails.
- **Freelancer bids on your clipboard.** Say **"draft a Freelancer bid for the top gig"** and ARVEX fills in a fixed-price bid for the best Freelancer.com gig of the last day and puts it on your clipboard, ready to paste. It never bids on hourly work or contests, at most 5 a day, and **"how many bids are left today?"** tells you where you are. "Any new gigs?" now says which Freelancer gigs are contests. You always press Submit yourself.
- **Legiit, one service a day.** A ready Legiit kit with the 7 Fiverr offers (A to G) reworded, in `dilshans-requests/earning/2026-10-29-legiit/`. Say **"which Legiit service is next?"** and ARVEX names the next one to publish; say **"Legiit service C is live"** once you've pressed Publish. ARVEX never signs in to Legiit.
- **Payhip as a second shop.** Save the Payhip sales export in `data\shop\imports\` and say **"import my Payhip sales"**: ARVEX adds the new sales to your sales ledger, without buyer names or emails. **"Any sales today?"**, **"how are sales?"** and **"best-selling product?"** now count Gumroad and Payhip together, and **"Payhip sales today?"** counts Payhip only. The plan and your steps are in `docs/earning/payhip-plan.md`.
- **Round-3 platforms in the autopilot.** Every morning at 7:15 ARVEX reads the message and sale notification mail from Freelancer.com, Legiit, Payhip, TeePublic and Redbubble, counts them per platform and saves a reply draft for each new message. The drafts wait for your OK, for you to paste on each site. Ask **"any news on my new platforms?"** or **"check Redbubble"**, say **"check my platforms now"** to run it at once, and **"stop checking Legiit"** / **"start checking Legiit"** to choose the platforms. Nothing is ever sent, and no amounts are kept.
- **Post-upload check for each live Short.** Say **"did today's uploads go live okay?"** or **"check my uploads"** and ARVEX reads every Short that went public in the last two days against what you approved, then says "3 of 3 are fine" or names the Short that needs you and why. An hourly check does the same by itself and sends one phone push per Short with a problem (nothing when all is well). It only reads from YouTube and changes nothing there.
- **A "Top 5" countdown style for Shorts.** Say **"use the top five style"** (or "use template four") and **"write a Short about the five weirdest engines"**: ARVEX writes a ranked list of 5 to 7 invented items, number 1 last, draws a title card and a rank card plus a reveal card for each item on this PC, and edits them under the voiceover with captions in the bottom third. A list with repeated ranks, the wrong number of items or a real brand or person's name gets one retry, then ARVEX tells you and saves nothing. Nothing goes live without your own Publish press, and the AI label stays on.
- **Stickman Short style T5, and a template for each channel.** Say "use template five" or "write a Short about password managers in the stickman template" and ARVEX draws a stick figure explainer itself, one card per spoken line, with no stock clips. Say "make stickman the default for Byte" to give a channel its own usual template (ARVEX asks yes or no first), "go back to T3 for Byte" to clear it, and "what template does Nova use?" to hear it. "Which styles do we have?" now lists every template.
- **Short style T7, "stopwatch + N steps".** Say "use template seven" or "use the stopwatch style", then "write a Short about ...". The Short is a split screen: the character on top, the screen recording below, a running stopwatch, a "STEP k/N" counter and the headline "N STEPS IN 30 SECONDS". Captions sit in the band between the halves. With no screen recording or no character clip it makes the usual layout and says why.
- **Two-voice dialogue Shorts (T6).** Say **"write a dialogue Short about phishing with Byte"** (or **Revo**) and ARVEX writes a 30 to 50 second script where your character talks with a made-up Hacker (for Byte) or Customer (for Revo), taking turns. "Make the voiceover" gives each speaker their own stock Edge voice, and the captions show "BYTE:" / "HACKER:" in a colour per speaker. With no character named, ARVEX asks "Byte or Revo, sir?". It goes through the same A, B, C pick and review as every other Short, and nothing is uploaded before you pick. Revo now has a character profile too.
- **Flow clips for a Short.** Once you've approved a storyboard, say **"make the clips for the storyboard"**. ARVEX opens Google Flow in its own Chrome (you sign in there yourself), tells you the plan and the credits, and only starts after your spoken "go ahead". It then makes one 8 second clip per shot, each one starting from the last frame of the one before, and never spends more than today's free credits (50 at most): it never buys credits and stops if Flow asks for payment. You get `clips/shot-NN.mp4`, a credit ledger and a short report, and one "clips ready" note on your phone. Say **"stop the clips"**, **"how are the clips going"** or **"how many Flow credits are left"** along the way. `ARVEX_FLOW=0` turns it off. This is a test run: the Flow page steps haven't been tried on the real site yet.
- **Weekly free Shorts.** Turn on `ARVEX_WEEKLY_SHORTS=1` and each Monday at 7 AM ARVEX makes two Shorts for each of Nova, Byte and Revo from the free templates (Tuesday and Wednesday finish what didn't fit). Each has a joke and one real, sourced tip, and waits on its preview page for your OK: nothing uploads without it, nothing uses Veo or paid credits, and you get one "6 Shorts ready" push. They go public on Tuesday and Friday in each channel's slot (Revo: A then B). Say "make this week's Shorts" to start it, or "what Shorts are ready?" to hear where each one stands. While it is on, the Saturday Byte videos make nothing once Byte has its two.
- **Nova's weekly long video.** Say **"make Nova's long video about 10 free AI tools"** and ARVEX builds a 5 to 8 minute, 1080p draft on this PC in the background, while it is idle: a checked script with a source for every tool, Nova's British Edge voice, animated chaptered scenes, Nova pulsing in the corner, captions and a description with chapters. It sends one push to your phone when it's ready. **"How's the long video going?"** gives the progress, **"read me the chapters"** reads them, and **"review the long video"** asks whether you tested every tool yourself, then the value, AI-label and title questions, before an "Approve it?". Nothing is uploaded, and any change after approval needs a fresh review. Free: no Veo, no new key. Off with `ARVEX_YOUTUBE_LONG=0`.
- **A Sunday Short from each long Nova video.** Every Sunday at 9 AM ARVEX cuts one 30 to 60 second tip from the week's long Nova video into a vertical Short: the whole 16:9 scene in the middle over a blurred copy of itself, the long video's own voice, captions below, and the hook as text on top for the first 2.5 seconds. It comes with the usual A, B and C options, one phone push and a place in the OK queue. The preview page shows the "Full video: <link>" line for you to post and pin yourself. It can't be approved until the long video has its YouTube link, and it never goes public before the long video. Say **"cut a Short from this week's Nova video"** to make one now, **"turn the Sunday Short off"** or **"on"** to switch it, and **"is the Sunday Short ready?"** for its state. Nothing uploads without your yes.
- **Office alarm.** A small script on your PC checks the office every 5 minutes and pushes your phone when the office stops, a test runner goes idle or offline, Gitea stops answering or the merge helper goes quiet, then once more when it's back to normal. A second copy on PRIVATE tells you if DILSHAN itself goes down. At most one push per problem per hour; "turn off office alerts" silences all but Gitea down and DILSHAN down.
- **Hand control on HQ.** A "Hand" button on HQ turns on the camera: point to move a glowing cursor, a quick pinch taps a card, pinch-and-move drags the CARDS ring, an open hand drops it. Camera off by default; hand tracking runs in the browser.
- **Hand gestures on HQ CARDS and MAP.** With Hand on, swipe a flat hand to move between cards or groups, pinch all five fingers to select, and open your hand to expand the card or open the group's drawer. Pinch again to close. Built from Dilshan's video (design preview option A, #1218).
- **Holo Explorer prototype.** A hand-controlled hologram demo in prototypes/holo-explorer: pinch to spawn, fists to move, explode and assemble (#1229).
- **HQ CHARTS: one shared time range again.** It's back from the old live office page: "Last ..." presets, From / To, drag across any chart or the whole-history strip to zoom, Reset or double-tap to go back, hover values on every chart together, release markers, a plain-words summary and a table (#1233).
- **Office self-check.** Once an hour the office alarm also checks that the office itself is working, and pushes you once when a workflow is switched off, a timer has stopped, a PR has had no CI on its newest commit for 6 hours, or a release is due and a day late, and once more when it clears.
- **Tickets and PRs by voice.** Say **"create a ticket: captions flicker"** or **"file a ticket for the wake word"** and ARVEX reads the title back, asks, then creates it on Gitea and says the number. Your voice only, and no yes means no ticket. **"Open PRs"** gives the count, the oldest, and how many are stuck, red or waiting for review. **"Pending tickets"** gives the count by stage and milestone and the top three titles (#1247).
- **Air Drums prototype.** A webcam hand-tracking drum kit in prototypes/air-drums (#1275).
- **Office queue tops itself up.** Once an hour, with fewer than 10 tickets ready, the office alarm queues the oldest safe ones, at most 10 a run, and logs each number and title. It skips anything held, waiting on you, rebuilt from the old GitHub backlog or part of the owner lock, and pushes you if the queue runs dry with nothing safe left (#1300).
- **Office self-check watches the PC helpers.** The hourly check now pushes you when the merge helper stops, when its log goes quiet with green approved PRs waiting, or a runner in use hasn't been seen for 10 minutes, and once when it is back (#1301).
- **HQ JOBS tab.** A new tab beside LIVE lists the Gitea Actions jobs running and waiting right now: the ticket or PR, the job, its runner and how long it has run. Pick a job to watch its latest 200 log lines, updating every 4 seconds. Say **"show jobs"** to open it. Tokens and other secret-looking text are hidden on the PC before the lines reach the page, and if HQ's server can't be reached the tab says so and keeps the last list on screen. It works on the tailnet only.

### Changed
- A yes to reply drafts now says "Approved. Sending isn't built yet, so the drafts are waiting in your mail drafts."
- **"How's the office?"** now says how many tickets are being built and how many wait for a runner, for example "Two building, three waiting for a runner." The office also starts no new ticket while one still waits for a runner, so "in progress" means someone is really working on it.
- **Five more real HQ cards.** On the HQ CARDS tab, EARNINGS, VIDEOS, CALENDAR, REPORTS and ACCOUNTS now show real numbers instead of example data: money so far (US$0 until money arrives), videos published and the next post, the week plan with a countdown, the newest daily report (tap to open it) and which earning sites are live. Each card says when it was last updated. A card whose data is missing keeps its example values on its own.
- **Handbook: setup work ends with a VERIFY step.** New lesson: setup and migration work needs a checklist that proves each part runs, and problems get ticketed, not worked around (#1248).
- **ARVEX HQ office counts.** Each run counts once, a job shows the PR it really works on, only running jobs count as busy, and failed runs show beside failed PRs (#1252).
- **ARVEX HQ cost reader.** A Gitea server error no longer saves a job as having no cost; only a missing log does (#1255).
- **ARVEX HQ cost and AI jobs are back.** The dashboard reads each role run's cost from its job log, since Gitea stopped saving the cost artifacts on 30 Oct (#1255).
- **ARVEX HQ runners.** The RUNNERS card and TEAM tab show real runners online, not the count of robot runs (#1256).
- **ARVEX HQ late tickets.** A ticket counts as late when the due date on the page has passed (#1257).
- **ARVEX HQ earning tabs.** The Freelance track shows again, YouTube and Legiit are in the accounts list, and US$0 no longer says measured (#1258).
- **ARVEX HQ video card.** The VIDEOS card uses the public YouTube counts too, and a failed YouTube read waits 10 minutes before trying again (#1259).
- **ARVEX HQ video counts.** VIDEOS uses YouTube's public feed for published counts and views when the upload log is not on this PC (#1259).
- **ARVEX HQ old blocks.** TICKETS shows real Gitea milestones, WATCH shows open bug tickets, and past forecasts are gone from CHARTS (#1260).
- **ARVEX HQ refresh and usage row.** Refreshes stay quick when a job log is slow, the usage warning matches the weekly figure, and LIVE rows show the PR's own title (#1274).

### Fixed
- README: the YouTube upload bullet lists background upload, the safety rule and the setup link again.
- **HQ hand gestures work with a real hand.** On CARDS and MAP, a flat-hand swipe now moves the cards, and a card only expands when the pinch bursts into a wide open palm, not when the hand relaxes (#1223).
- **HQ hand control up close on a phone.** Swipes now follow your fingertips, so a quick flick from the wrist moves a card; one five-finger pinch closes an open card (it used to take many tries); and a portrait phone camera no longer squashes the hand's shape (#1225).
- **Office runs keep their last message.** Each AI role run now prints its final message in the job log, so a run that does nothing can be explained even when the log upload times out (#1245).
- **Releases no longer stop halfway with a green tick.** The release manager may now run the changelog build, and a release run fails clearly if its branch was never pushed (#1245).
- **CI that the office started now counts.** `gh pr checks` said "no checks" on a commit whose CI had passed, because Gitea keeps no status for a run started that way. Office CI also now covers every branch, not only `office/`, and starts CI again after a cancelled run.
- **Office checks that failed on every run now work.** The approval gate, the merge-conflict check and the label setup could not read or write the repo on the office server, and a conflict-fixer run with nothing to fix no longer ends as failed.
- **Weekly security check works again.** It stopped before checking any package, so it stayed red and found nothing. It now checks each package list on its own, and the test tools moved to the safer Pillow 13 (#1299).
- **CI time limit.** Test runs now get 25 minutes, so a busy runner no longer fails a PR whose tests all passed.
- **Review desk approver.** It can read CI again, so green PRs get a verdict instead of waiting forever.

### New settings
All optional; copy the lines you want from `.env.example` into your `.env`.
- Office alarm and self-check: `ARVEX_MERGE_LOG`, `ARVEX_MERGE_HEARTBEAT`, `ARVEX_GITEA_DB` (blank = skip that check or use the usual Gitea folder).
- Shorts: `ARVEX_WEEKLY_SHORTS` (off by default), `ARVEX_YOUTUBE_LONG` (on by default, 0 turns it off), `ARVEX_FLOW` (on by default), `ARVEX_FLOW_DAILY_CREDITS` (default and maximum 50), `ARVEX_FLOW_CLIP_COST` (default 10).
- Shops and platforms: `ARVEX_PLATFORM_CHECKS` (blank = all five), `APIFY_TOKEN`, `LEANPUB_API_KEY`, `LEANPUB_BOOK_SLUG` (blank = not connected).

### Install or update on Windows

1. Close ARVEX if it is running.
2. In the ARVEX folder, click the address bar, type `cmd` and press **Enter**.
3. Type `git pull gitea main` and press **Enter**.
4. Type `scripts\setup.bat` and press **Enter**. Wait for **Setup complete.**
5. Type `.venv\Scripts\python -m arvex --check` and press **Enter**. You should see **All good**.
6. Type `scripts\run.bat` and press **Enter**. Say "ARVEX, good morning".

New to ARVEX? Follow `docs/SETUP_WINDOWS.md` first.

### Test it

Follow [docs/TESTING.md](docs/TESTING.md); section 10 ("New in 0.0.13") lists what is new in this release.

### Going back

1. Close ARVEX.
2. In the ARVEX folder, open Command Prompt (address bar, `cmd`, **Enter**).
3. Type `git checkout v0.0.12` and press **Enter**.
4. Type `.venv\Scripts\python -m pip install --require-hashes -r requirements.lock` and press **Enter**.
5. Type `scripts\run.bat` and press **Enter**.

To come back to 0.0.13, type `git checkout main` and run the same pip line. Your `.env`, notes and `data` folder are not touched either way.

## [0.0.12] - 2026-11-02

### A backup brain, Shorts end to end, ARVEX HQ and the office on our own server

ARVEX can now think without Claude: a free brain on this PC answers when Claude is over budget, down or has no key, and handles easy questions first. The YouTube Shorts autopilot now makes the whole video, lets you pick its opening, waits for your OK and uploads it privately at each channel's slot. ARVEX also drives its own background Chrome, moves windows between your screens, gives you a morning briefing, and watches the office on our own Gitea, with ARVEX HQ showing it all on one page.

### Added
- **A backup brain on this PC.** One double-click (`scripts\setup-local-brain.bat`) installs a free local brain (Ollama). It answers when Claude is over the monthly cap, down or out of credit, or when there is no Claude key. **"Is the backup brain ready?"** checks it, **"free the GPU"** lets go of it, and **"turn off free models"** stops it. A tool call it suggests goes through the same safety checks, one step stricter.
- **Local first.** Easy questions are answered by the brain on this PC and only hard ones go to Claude, so replies are quicker and cheaper.
- **A monthly cap on Claude spending.** Set `ARVEX_CLAUDE_MONTHLY_CAP_USD`: ARVEX warns at 80% and stops calling Claude for chat at the cap until the 1st. **"How much have I spent on Claude this month?"**
- **Hardware check.** `--hardware` (or **"which local brain can this PC run?"**) says which local model fits your PC.
- **YouTube Shorts, start to finish.** The autopilot writes the Short, makes the voiceover in ARVEX's own voice, joins the clips with captions, puts it in the OK queue for **"review the Short"**, then **"upload the Short"** uploads it privately with a publish time. **"Any new comments?"** drafts replies; only the ones you hear and OK are posted.
- **ARVEX's own Chrome.** It opens and reads sites in its own background Chrome from a fixed list, and asks before filling or clicking anything.
- **Screens and windows.** **"Move Chrome to screen 2"**, **"put this on the next screen"**, **"which screen is Spotify on?"**, screen nicknames, **"move to screen 2"** for the face (remembered), and screenshots of the screen you're working on (**"what's on screen 3?"**).
- **Files.** Move, copy, rename, new folder, and delete to the Recycle Bin, after your yes.
- **Morning briefing and calendar.** **"Good morning"** gives the weather, today's calendar, reminders and free time. **"When am I free today?"** and a "Stand-up in 10 minutes" warning come from your phone calendar.
- **Family voices.** Family members can be enrolled (`--enroll-voice amma.wav --profile amma`) and get a few more harmless things than guests. A spoken yes counts only in your voice.
- **Away mode.** Keeps the PC awake while you travel.
- **"Why so slow?"** The face shows a card timing each reply's steps and says what made it slow.
- **The office on our own server.** **"How's the office?"**, **"what got merged today?"**, **"pause the office"** and **"build ticket 932 next"** work against our Gitea office.
- **One-click Windows installer** (`ARVEX-Setup-<version>.exe`).
- **Quick actions on the iPhone app.** A **Quick actions** button next to Dashboard opens five tiles: **Open app**, **Run command**, **Claude Code job**, **Screenshot** and **Lock PC**. Each one goes through the same checks as saying it at the PC. The phone can never say yes for you: a Claude Code job is read back at the PC ("From your phone: ...") and waits for your yes there. A screenshot shows on the phone for 60 seconds and is never saved. Say **"open quick actions"** or **"close quick actions"** to open or close the sheet on your phone.
- **Delete meeting notes by voice.** Say **"delete today's standup notes"**, **"delete notes from Tuesday"**, **"delete the last meeting notes"** or **"delete all meeting notes"**. ARVEX names the meeting and its day (or how many notes), and only the full **"yes, do it"** deletes them. "Delete my notes" on its own is still the memory wipe.
- **Old meeting notes, only when you say so.** Notes stay until you delete them. **"Delete old meeting notes"** deletes the ones older than 30 days after "yes, do it". Kept meeting audio older than a day is removed when ARVEX starts.
- **Start the office by voice.** Say **"start working"** (or "office, get to work") and ARVEX queues the open Earning tickets for the office, at most 20 at once with high-priority ones first, and resumes the office if it was paused. **"Queue ticket 932"** adds one ticket. Both need your voice.
- **Office alerts.** ARVEX watches the office on its own and tells you when it's stuck: merges stopped or slow, the test queue long or stuck, approved PRs not merging, PRs clashing with main, or a test runner offline ("The office is stuck: nothing merged for 50 minutes."). Spoken at the PC, pushed to your phone when you're away, at most once an hour per problem, and only urgent ones in quiet hours. On by default; say "only urgent office alerts" or "stop office alerts" to change it. "What do you need from me?" now answers like "anything waiting on me?".
- **Short styles from the style library.** "Which styles do we have?" names the templates in `docs/earning/style-library.md`, and "use template T3" or "write a Short about free AI editors in the slam-word style" writes the script to that template's beats and shot length. When the Short is put together, its captions follow the template: a boxed line at the top for T1, huge capital words for T2, a word-by-word headline for T3.
- **Channel rules on every Short.** Scripts are checked for our own characters only (Revo, Nova, Byte or you), no real accounts named and no money promises. A script that still breaks one after a fix pass is flagged out loud and in the file, and the review won't approve it.
- **ARVEX knows its three Shorts channels.** Ask **"which channels do you run?"** or **"when does Nova post?"** to hear Nova, Byte and Revo and their posting times. **"Make a Byte Short about password managers"** writes the script in Byte's character and template and files it under Byte. Character pictures stay in a private folder on your PC, and nothing is posted or uploaded without your OK.
- **Pick A, B or C for every Short.** Each new Short script comes with three openings, each a hook and a title. Your phone gets one push, "Short ready: password managers. Pick A, B or C.", and the link opens a preview page with the three options, the script, captions, credits, the AI label and the video. Tap one, or send a note with "Ask for changes". At the PC, say "read me the options", "go with option B" or "change the Short: make it funnier", and "show me the preview" puts the link on screen.
- **No pick, no upload.** "Review the Short" and "upload the Short" say "Pick option A, B or C first." until you have picked. Picking again clears an earlier approval, and the phone can pick but never approve. The upload uses the picked title. If you pick a different opening after the voiceover and video were made, ARVEX asks you to make them again before it approves the Short, so the video always says the opening you picked.
- **One smooth voice for every Short.** "Make the voiceover" now sends the whole script to the Edge voice in one take, so it sounds like one continuous read, and the captions follow its word timings. If that take fails, ARVEX uses its own voice (or Edge line by line) and tells you so. Say **"use your own voice for Shorts"** or **"use the Edge voice for Shorts"** to switch; it is remembered after a restart.
- **A posting slot for each channel.** An approved Nova Short goes public at 11 AM and a Byte Short at 12 PM, Melbourne time, one per channel per day, so a Nova and a Byte Short approved the same day both go out that day. Revo alternates slot A (11 AM) and slot B (6 PM). Say **"move Nova to one pm"** or **"move Revo A to 10 am"** to change a slot, and **"when does Nova post?"** to hear it. Every Short still waits for your yes and goes up private with its publish time.
- **Daily niche scan on the PC.** Each morning at 8 the autopilot checks what buyers want on Fiverr, Upwork, Gumroad and Product Hunt and saves the top 3 niches, with evidence links, a score out of 10 and one suggested decision each for Fiverr, Upwork and Gumroad, in `data/autopilot/niche-scans/<date>.md`. It is read-only: it changes no listing and adds nothing to the OK queue, and its suggestions keep the limits (never an 8th Fiverr gig, a gig edited at most once a week, only finished Gumroad products). Say **"run the niche scan"** to start one now, and **"what did the niche scan find?"** to hear the top niche and its score. It runs on the Max plan first, then the API within your monthly cap, using web reading tools only (no shell, no file edits).
- **Your request is ready.** When a ticket you steered, queued or started by voice is merged, ARVEX tells you: "Your request is ready: ticket 1022 is merged." Each one once, also after a restart, and only when office alerts are on for everything.
- **What do you need from me?** On our Gitea, "what do you need from me?" (or "anything waiting on me?") now lists each thing in one line: items waiting for your OK, things you do by hand, and tickets waiting for your answer, at most five. If something can't be read, ARVEX says so instead of "nothing needs you".
- **Family banners for Nova, Byte and Revo.** Say **"make the channel banners"** and ARVEX draws three options for each channel from the photos in your private family folder, shows them on a local preview page (**"show the banners"**) and sends one push. **"Use banner B for Byte"** asks first, and only your spoken yes changes the banner, and only on the channel that is signed in. Nothing goes to YouTube until then.
- **Free storyboards for Shorts.** Say **"storyboard a Byte Short about passwords"** and ARVEX writes one script with a shot for each line: a Veo prompt and a still drawn on the PC. Your phone gets one push and shows the shots. **"Approve the storyboard"** (or the phone's OK button) saves your OK, **"read me the storyboard"** says where it stands, and **"change shot 3 to ..."** rewrites one shot and clears the OK. It costs no Veo credits and opens no browser. Making the clips comes later, and only after your OK.
- **ARVEX HQ, the office on one page.** `/hq/` shows the office map (10 departments, all 37 roles, lit while working, dim when idle, with ARVEX's own face in the middle), the office live page, and a WORK tab with tickets and PRs per role. Say **"open the office"**, **"show live"** or **"show work"** and ARVEX opens it on that tab in your personal Chrome profile (set `ARVEX_HQ_URL` and `ARVEX_CHROME_PROFILE`).
- **ARVEX HQ MAP: every worker is shown.** Each office job that isn't finished is now a glowing particle circling its role on the MAP: bright and fast when it is working, dim amber and slow when it is waiting. Roles with nothing on have none. The swarms slow down under the mouse, and hovering a particle names its job. Click a group: the camera flies in and a glass drawer slides open with every worker in that group, working first, each with its ticket link, title, role, workflow, run and model (on phones the drawer is a sheet from the bottom). Hovering a row rings its role in gold. Click a particle or a row: its details open out of the map, with the role, status, job, ticket link, workflow, run, model (the office default, marked ESTIMATE, since the data doesn't say), time on the job ("—" for jobs that haven't started) and the role's other jobs. Esc, the back button or a click on empty space steps back one level. Reduced motion is respected.
- **Growth roles get earning work.** Once a developer's PR for an Earning ticket merges (or the ticket has the `kit-built` label), including earning tickets a merged PR closed in the last 14 days, the office manager hands it to one growth role: listings, gigs, products and shops go to the SEO and listing specialist, outreach and proposals to the sales proposal writer, videos and Shorts to the content creator, pricing to the finance and pricing analyst, and anything else to the marketing manager. Up to 3 a run (`OFFICE_GROWTH_SLOTS`, 0 turns it off), never during quiet hours or a pause, and a ticket stays open until it is handed over. The queue bot may add these growth `role:` labels only on issues in the milestones listed in `OFFICE_BOT_QUEUE_MILESTONES`; every other role label is still yours alone. The roles write drafts; you still press Publish.
- **ARVEX makes Byte's videos.** With the character channel on (`ARVEX_CHARACTER_CHANNEL=1`, off by default) and the autopilot on, every Saturday at 9 AM ARVEX makes the week's 4 videos for Byte the cyber owl (3 to 5 with `ARVEX_CHARACTER_VIDEOS_PER_WEEK`): a checked script with a source for every fact, Byte's own voice, your pose drawings, burnt-in captions and a post pack with titles, captions, hashtags, credits and the AI-label steps for YouTube, Instagram and TikTok. Each video waits for your OK; "yes, publish it" at the PC opens it, and you post it yourself. Say **"make this week's character videos"**, **"change the character's voice"** (or "... to Natasha"), **"turn the character channel on / off"** or **"is the character channel on?"**.

### Changed
- **"How's the office?" and "is the office paused?"** now name up to two tickets being built, for example "Building the AI character channel and the owner lock. Two in review."
- **Shorts only go up in the exact version you approved.** Approving a Short now keeps a fingerprint of the video's bytes. If even one byte of the video changes afterwards, ARVEX asks you to review it again, and the upload itself checks the bytes it is about to send. Every upload is checked right before it goes: private, with a time to go public at least an hour away, the AI label ticked and the AI note in the description. Shorts approved before this update need one fresh review.
- **"Post the Short now" is turned down.** "Post the Short now", "make the Short public" or "publish it now" gets "I only upload Shorts privately, sir, with a set time to go public, and only once you've approved that exact version." Nothing is uploaded. "Upload the Short" works as before.
- "The office has slowed down" now comes as soon as either sign shows, as the office watchdog does it: nothing merged for 45 minutes with PRs open ("...nothing merged for 50 minutes."), or under half the day's merge rate in the last two hours.
- "Open the office" now opens ARVEX HQ instead of the old GitHub Pages dashboard. "Open the office dashboard" still opens the old one.
- **Every package is now pinned to one exact version.** `requirements.lock` and `requirements-dev.lock` list each package ARVEX installs, and everything those pull in, at one exact version with a checksum (security audit of 2 Nov, Low 5). Setup, CI and the weekly security scan install from them, so a new release of some package can't change what you get until `python scripts/lock_requirements.py` is run on purpose.
- **ARVEX HQ (`/hq`) now looks exactly like the frozen v13 design:** the same dark page, tab bar, department map with the hand-drawn ARVEX face, and all 11 tabs (INBOX, MAP, LIVE, CHARTS, EARN, VIDEOS, TEAM, TICKETS, WATCH, TREE, SUMMARY), plus a 12th tab, **CARDS**, the glass card ring Dilshan picked (9 cards). Parts with real office data show it: on MAP the roles at work light up and idle ones are dimmed; LIVE, the office charts and usage in CHARTS, the earning tracks in EARN, who is working in TEAM, the TICKETS board, and the TICKETS, USAGE, RUNNERS and OFFICE cards. Everything else keeps its EXAMPLE DATA label. Links like `/hq#live`, `/hq#work` and `/hq#cards` open that tab. It still reads only the office's own data files: no new port and no Claude usage.
- **ARVEX HQ MAP now has the CARDS look:** the same tree of 5 groups and 37 roles, now on a dark blue glass scene with a moving grid floor, fog and a soft reflection. Branches glow, with small lights running along them (faster for roles at work, gold for roles waiting). Roles are glass orbs: bright and pulsing when working, gold when waiting, dimmed when idle. Each group shows how many roles are working, waiting and idle, and the corners show the office totals from the real office data. On wide screens the tree spreads out to fill the space; phones keep the old shape. Zooming into a group is smoother, there is a "‹ ALL GROUPS" button, and the side panel is now glass with a gold corner. Reduced motion holds everything still. If the office data can't be read, MAP shows example roles with an EXAMPLE DATA label.
- **ARVEX HQ CARDS and INBOX show real data.** The CARDS tab's EARNINGS (US$0, measured, and the earning tracks), VIDEOS (the Revo, Nova and Byte schedule and next post; upload counts once connected), CALENDAR (today's posts and the usage line for this 10 am to 10 am day), REPORTS (the newest daily report) and ACCOUNTS (earning platforms and whether they are live) cards now read real data, and every card says how old its data is. The INBOX tab lists the open tickets waiting on you, grouped into Press submit, Approve looks, Type password or code and Decide, each linking to its ticket, with a count on the tab; ticking one hides it on that device. Without the new data file both keep their example content, marked EXAMPLE DATA.
- **HQ: VIDEOS, WATCH, TREE and SUMMARY show real data.** WATCH shows the live bug watch (ARVEX running, memory, CPU, API money, answer speed, hearing, problems) and says "Feed stopped at <time>" when its data is more than 5 minutes old. VIDEOS shows each channel's Shorts published, next posting slot in Melbourne time (Revo Mon/Thu, Nova Tue/Fri, Byte Wed/Sat), last upload and views, or "stats not connected". TREE shows each step of the latest Short; steps nothing records yet say "not tracked yet". SUMMARY counts each department's work from the office's real tickets and runs.
- **The bug watch feed is back.** `scripts/bug_watch_feed.py` (no Claude) writes it once a minute again; docs/gitea.md says how to run it.
- **ARVEX sounds like ARVEX on the local brain.** When the backup or local brain answers, it now uses the same short ARVEX persona: calm and dry, "sir" now and then, never "Jarvis", numbers said as words, no lists or markdown. "Keep it brief" now works on either brain.

### Fixed
- **Stop works better.** "Stop, stop", "no, stop" and "hang on" all stop ARVEX.
- **Fewer "Did you mean...?" questions**, while unclear commands are still read back.
- **Crash restart** only counts a real crash, and a second ARVEX leaves the first one alone.
- **Phone questions about the office.** "How many employees are working now?" (and "who's working?") now gets the office status, even after "I'm in the office". ARVEX no longer tells you guest mode is on when you type on your phone: guest mode is only for other people's voices.
- **Queueing office tickets by voice.** "Queue ticket 932" on a ticket that is already in review now says "Ticket 932 is already in review." and leaves it alone, instead of saying it was queued. When "start working" can't find a ticket, ARVEX names it ("I can't find ticket 932.") instead of saying the office's server stopped answering.
- **Character channel on Python 3.10.** A slow video draft is cut short cleanly on Python 3.10 too (asyncio.TimeoutError), so CI passes on 3.10.
- **Your Tailscale network name is no longer in the code.** The Gitea guide, the two Gitea setup scripts and two tests used the real tailnet name and laptop name as examples (security audit of 2 Nov, Medium 1). They now use placeholders, and `install-gitea.ps1` and `join-runner.ps1` read the laptop's Tailscale name and the host's Tailscale IP from the Tailscale client themselves, so nobody has to type them into a script again.
- **ARVEX HQ: every tab counts "working" and "waiting" the same way.** Working means an office job that is running right now; waiting means one that is queued, requested or pending. LIVE, the MAP (top-left numbers and each group's numbers), TEAM and the CARDS OFFICE card now show the same numbers from the same office data, so MAP no longer says 4 while LIVE says 10. Generic names such as "Developer (fix round)", "Reviewer" or "Re-checker" now count in their group (Engineering or Quality), and a name no group knows still counts in the totals.
- **ARVEX HQ CARDS: drag or swipe the ring, click a card for its details, sharp text.** Drag with the mouse or swipe sideways on a phone to turn the ring; it carries on a little and stops on the nearest card (up and down still scroll the page). The arrow keys and the new ◀ ▶ buttons step one card. Click a side card and it turns to the front; click the front card (or press Enter) and a glass panel shows that card's full data with links: tickets by stage with the top tickets, PRs waiting and today's merges; usage numbers and spend by day; who is running; the office state and busy groups; earnings and tracks; the video schedule and next post; today, the week plan and the usage line; the recent daily reports; and every earning platform with its status. Esc, ✕ or a click outside closes it. Cards without their data file still say EXAMPLE DATA. The front card is no longer blurred once the ring stops, side cards blur only while moving (at most 1px at rest), and reduced motion moves the ring instantly.

### New settings
All off or blank by default unless noted; see docs/CONFIGURATION.md.
- Backup and local brain: `ARVEX_BACKUP_BRAIN`, `ARVEX_BACKUP_BRAIN_URL`, `ARVEX_BACKUP_BRAIN_MODEL`, `ARVEX_BACKUP_BRAIN_KEY`, `ARVEX_PRIVATE_TO_FREE_CLOUD`, `ARVEX_LOCAL_FIRST`, `ARVEX_LOCAL_FIRST_SECONDS`, `ARVEX_LOCAL_CONTEXT`, `ARVEX_LOCAL_KEEP_ALIVE`.
- Spending and work jobs: `ARVEX_CLAUDE_MONTHLY_CAP_USD`, `ARVEX_MAX_JOBS_PER_DAY`, `ARVEX_MAX_MINUTES_PER_DAY`.
- YouTube: `ARVEX_YOUTUBE_PUBLISH_TIME`, `ARVEX_YOUTUBE_REVIEW`, `ARVEX_YOUTUBE_COMMENTS`, `ARVEX_YOUTUBE_VOICE`, and `YOUTUBE_CHANNEL_ID_NOVA`, `YOUTUBE_CHANNEL_ID_BYTE`, `YOUTUBE_CHANNEL_ID_REVO` for the banners.
- AI character channel: `ARVEX_CHARACTER_CHANNEL`, `ARVEX_CHARACTER_VIDEOS_PER_WEEK`, `ARVEX_CHARACTER_POSES`.
- Browser and screens: `ARVEX_BROWSER_SITES`, `ARVEX_BROWSER_SCREEN`, `ARVEX_CHROME_DIR`, `ARVEX_CHROME_PORT`, `ARVEX_MONITOR_NAMES`, and `ARVEX_HQ_URL` for "open the office".
- Day and calendar: `ARVEX_BRIEFING`, `ARVEX_MEETINGS`, `ARVEX_WORK_START`, `ARVEX_WORK_END`, `ARVEX_AUTOPILOT_PLAN_AT`, `ARVEX_NOTES_KEEP_DAYS` (set a number of days and older meeting notes are deleted, without asking, when ARVEX starts).
- Other: `ARVEX_FILE_CHANGES`, `ARVEX_FREELANCE_RATE`, and `ARVEX_GITEA_URL`, `ARVEX_GITEA_REPO`, `ARVEX_GITEA_TOKEN` for the office.
- Changed default: `ARVEX_STT_MIN_CONFIDENCE` is now 0.35 (was 0.45), so fewer quiet commands are dropped. If your `.env` still says 0.45, you can change it or leave it.

### How to update

Every package is now installed from `requirements.lock`, at one exact, checked version, so this update reinstalls them. ARVEX now comes from our own Gitea server, not GitHub.

1. Close ARVEX if it is running.
2. In the ARVEX folder, click the address bar, type `cmd` and press **Enter**.
3. Type `git pull gitea main` and press **Enter**.
4. Type `scripts\setup.bat` and press **Enter**. It installs the packages from `requirements.lock` (`pip install --require-hashes -r requirements.lock`). Wait for **Setup complete.**
5. Only if you use ARVEX's own Chrome: type `.venv\Scripts\python -m pip install -r requirements-browser.txt` and press **Enter**.
6. Type `.venv\Scripts\python -m arvex --check` and press **Enter**. You should see **All good**.
7. Type `scripts\run.bat` and press **Enter**. Say "ARVEX, good morning".

New settings are all optional: copy the lines you want from `.env.example` into your `.env`.

### Going back

1. Close ARVEX.
2. In the ARVEX folder, open Command Prompt (address bar, `cmd`, **Enter**).
3. Type `git checkout v0.0.11` and press **Enter**.
4. Type `.venv\Scripts\python -m pip install -r requirements.txt` and press **Enter** (0.0.11 has no lock file, so it installs from `requirements.txt`).
5. Type `scripts\run.bat` and press **Enter**.

To come back to 0.0.12, type `git checkout main`, then `.venv\Scripts\python -m pip install --require-hashes -r requirements.lock`. Your `.env`, notes and `data` folder are not touched either way.

## [0.0.11] - 2026-10-27

### Directions and Do Not Disturb from Siri

Your iPhone's ARVEX Siri Shortcut can now give you directions in Maps and switch Do Not Disturb on or off. Nothing runs on the PC: your iPhone does the job.

### Added
- **Directions by Siri.** Say **"Hey Siri, ARVEX, navigate home"** or **"...directions to the office"**, and add **driving**, **walking** or **transit** if you like. Maps opens with the route. "Home" comes from your Maps Favourites or your contact card, so the PC stores no address, and its log never says where you were going.
- **Do Not Disturb by Siri.** Say **"Hey Siri, ARVEX, turn on Do Not Disturb"** (on until you turn it off) or **"...turn Do Not Disturb off"**. Only Do Not Disturb, not Work, Sleep or other Focus modes.
- **Open an app by Siri.** **"Hey Siri, ARVEX, open Spotify"** opens any installed app. iOS lets ARVEX open an app but never tap or type inside it, so it can open Spotify but not press play.

Directions, Do Not Disturb and opening an app happen straight away, with no yes needed. Texts and calls still wait for your yes.

### New settings

None. `.env.example` is unchanged.

### Install or update on Windows

This release adds no new packages.

1. Open the [release page](https://github.com/arvex-arvian/ARVEX/releases/tag/v0.0.11), scroll to **Assets** and download **Source code (zip)**. Right-click it and choose **Extract All...**.
2. Open the new folder (the one with `arvex`, `docs`, `scripts` and `web`), click the address bar, type `cmd` and press **Enter**.
3. Type `scripts\setup.bat` and press **Enter**. Wait for **Setup complete.**
4. Copy your `.env` file from the old ARVEX folder into the new one, so your API key and settings carry over. Copy `data\contacts.toml`, `data\owner-rules.local.md`, `data\brain_sources.json` and the `data\meetings` folder too if you have them.
5. Type `.venv\Scripts\python -m arvex --check` and press **Enter**. You should see **All good**.
6. Type `scripts\run.bat` and press **Enter**. The face opens; say "ARVEX, what's the time?".

**Update your Siri Shortcut.** If you made the ARVEX Shortcut before, it keeps working, but it skips directions and Do Not Disturb until you add the two new **If** steps (step 8 in [shortcuts/README.md](https://github.com/arvex-arvian/ARVEX/blob/main/shortcuts/README.md)), or make it again from [docs/IPHONE.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/IPHONE.md). The very first install, with Python and the API key, is explained step by step in the [0.0.1 notes](https://github.com/arvex-arvian/ARVEX/releases/tag/v0.0.1).

### Test it

Go through [docs/TESTING.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/TESTING.md), step by step (about 15 minutes), and the new section 9 for directions, Do Not Disturb and opening an app from Siri. Report anything that goes wrong as a [new issue](https://github.com/arvex-arvian/ARVEX/issues/new) with the label `bug`.

### Going back

Keep the previous ARVEX folder (and its `.env`) until 0.0.11 works. To go back, run `scripts\run.bat` in the old folder. With Git, use `git checkout v0.0.10` and then `.venv\Scripts\python -m pip install -r requirements.txt`. The two new Shortcut steps do no harm with 0.0.10; it just never asks for them.

## [0.0.10] - 2026-10-27

### Stopwatch, phone dashboard and the first autopilot

ARVEX can now run a stopwatch, open a page on the screen you name, carry on a Claude Code job where it left off, and call your contacts from the iPhone. The iPhone app gets a dashboard with a Stop everything button. ARVEX also follows your standing rules, and the autopilot can be switched on to save drafts in the background.

### Added
- **Stopwatch.** Say **"start a stopwatch"**, **"how long has it been?"** and **"stop the stopwatch"**. The face shows it counting up. The **S** key on the face starts and stops it too.
- **Pages on the screen you name.** Say **"open the dashboard on screen 1"** or **"open YouTube on monitor two"**. The page opens in a new Chrome window that fills that screen. **"Open the office"** opens the office dashboard and **"open earnings"** the earnings dashboard.
- **Carry on a Claude Code job.** After a job finishes, the next task in the same project carries on the same Claude Code conversation. Say **"start fresh with Claude Code in ARVEX"** to begin a new one. A restart of ARVEX always starts fresh.
- **"Hey Siri, ARVEX, call Sam."** ARVEX finds Sam in your contacts and your iPhone rings that number, or starts FaceTime if you say **"FaceTime Sam"**. It reads the call back first, and asks which one you mean when two people share the name.
- **Siri set-up help.** Say **"how do I set up Siri?"** and ARVEX says the three steps. The Shortcut steps now include the Action button and the Lock Screen: [docs/IPHONE.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/IPHONE.md).
- **Phone dashboard.** In the iPhone app, press **Dashboard** to see whether the PC is online, its battery, CPU and memory, running jobs and watchers, and the last things ARVEX did. A big red **Stop everything** pauses all tools; you resume at the PC. Say **"is my phone connected?"** to check the phone from the PC.
- **Brain switches.** Say **"which brains are on?"**, **"use the Max plan"** or **"turn off free models"**. ARVEX remembers your choice after a restart, and won't stop using the API while nothing else could answer you. The Max plan is off by default.
- **Autopilot, off by default.** Say **"start the autopilot"**, **"what's the autopilot doing?"** or **"stop the autopilot"**, or set `ARVEX_AUTOPILOT=1` (on one PC only). It runs scheduled jobs one at a time in your PC's time, and every job saves drafts only, never sends or uploads: hourly buyer reply drafts, a daily Gumroad sales sync, and a Short idea and script three days a week. **"Run the email check now"** or **"make a Short now"** runs one right away. A job that fails three times in a row is paused with one note. The gig check and niche scan come later.
- **Lists on the screen.** Ask **"what's on my shopping list?"** and the list shows as a card beside the face. It hides by itself, on **Esc** or when you say **"hide the list"**.
- **Meeting notes you can find again.** Each meeting from **"take notes"** is saved on your PC in `data\meetings\`. Ask **"read me my standup notes"**, **"what did I say I'd do yesterday?"** or **"open today's notes"**.
- **Pin the clock.** Say **"pin the clock"** or press **K** on the face to keep the clock showing.
- **Today's calendar from your iPhone.** An "ARVEX context" Shortcut sends today's calendar and your city, so **"what's on today?"** and **"where am I?"** work without a Google or Microsoft account. **"Forget my phone calendar"** drops it.
- **The office by voice.** Ask **"how's the office?"**, **"what got merged today?"** or **"anything waiting on me?"** for a short spoken report on the AI office (read-only).
- **Office updates, off by default.** Say **"keep me posted on the office"** and ARVEX checks GitHub every two minutes and tells you about merges, sent-back PRs, red checks on main, tickets waiting on you and new releases, by voice or Telegram when you're away. **"Only tell me what needs me"** keeps just red checks on main and tickets waiting on you, and **"stop the office updates"** turns it off.
- **Stop a timer your way.** **"Stop the timer"**, **"turn off the alarm"**, **"kill the timer"** and polite versions now cancel it straight away, without asking Claude.
- **Your standing rules.** ARVEX now follows the rules in `docs/owner-rules.md` (Melbourne time, do the whole task, always say it's an AI, never move money, and the rest). Private rules can go in `data/owner-rules.local.md` on your PC, which never leaves it.

### Fixed
- **Safer face and phone app.** The face and the iPhone app only play ARVEX's own audio, a face name can no longer crash the face, and an odd sentence can no longer slow down how ARVEX reads what it heard.

### New settings (all optional)
| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_AUTOPILOT` | off | `1` turns the autopilot on at start-up. Use it on one PC only |
| `ARVEX_AUTOPILOT_SHORTS_PER_WEEK` | 3 | Short scripts the autopilot writes a week, 3 to 5 |
| `ARVEX_SOURCE_API` | on | The Claude API for live chat |
| `ARVEX_SOURCE_MAX` | off | Your Max plan for big work jobs |
| `ARVEX_SOURCE_FREE` | on | Free models |

Every new setting, with a comment, is in `.env.example`.

### Install or update on Windows

This release adds no new packages.

1. Open the [release page](https://github.com/arvex-arvian/ARVEX/releases/tag/v0.0.10), scroll to **Assets** and download **Source code (zip)**. Right-click it and choose **Extract All...**.
2. Open the new folder (the one with `arvex`, `docs`, `scripts` and `web`), click the address bar, type `cmd` and press **Enter**.
3. Type `scripts\setup.bat` and press **Enter**. Wait for **Setup complete.**
4. Copy your `.env` file from the old ARVEX folder into the new one, so your API key and settings carry over. Copy `data\contacts.toml`, `data\owner-rules.local.md`, `data\brain_sources.json` and the `data\meetings` folder too if you have them. Every new setting is optional.
5. Type `.venv\Scripts\python -m arvex --check` and press **Enter**. You should see **All good**.
6. Type `scripts\run.bat` and press **Enter**. The face opens; say "ARVEX, what's the time?".

If you made the ARVEX Siri Shortcut before, it keeps working. To get FaceTime and calls to your contacts' numbers, make it again from [docs/IPHONE.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/IPHONE.md). The very first install, with Python and the API key, is explained step by step in the [0.0.1 notes](https://github.com/arvex-arvian/ARVEX/releases/tag/v0.0.1).

### Test it

Go through [docs/TESTING.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/TESTING.md), step by step (about 15 minutes), and the new section 8 for the stopwatch, pages on a screen, brain switches, the autopilot and the phone dashboard. Report anything that goes wrong as a [new issue](https://github.com/arvex-arvian/ARVEX/issues/new) with the label `bug`.

### Going back

Keep the previous ARVEX folder (and its `.env`) until 0.0.10 works. To go back, run `scripts\run.bat` in the old folder. With Git, use `git checkout v0.0.9` and then `.venv\Scripts\python -m pip install -r requirements.txt`.

## [0.0.9] - 2026-10-27

### Timers, watchers and safer PC control

ARVEX can now time things, tell you when a download or program finishes, run commands and Claude Code jobs you ask for, read your files, and help with your shop and YouTube Shorts. It also hears you better over its own voice, and once you have enrolled your voice it answers only you.

### Added
- **Timers and alarms.** Say **"set a timer for 10 minutes"** or **"wake me at 7"**. A countdown ring shows on the face. Turn it off with `ARVEX_TIMERS=0`.
- **Tell me when it's done.** Say **"tell me when the download finishes"** or **"tell me when a program finishes"** and ARVEX speaks up once it's done. It forgets these when ARVEX restarts, and gives up after 6 hours (`ARVEX_WATCH_TIMEOUT_HOURS`). It can also watch a GitHub pull request's checks, merges and reviews (read-only, `ARVEX_GITHUB_REPO` and `GITHUB_TOKEN`), and tell you when a Claude Code session finishes or needs you (set up with `scripts\install-claude-hooks.ps1`).
- **Run commands by voice.** Say **"run the tests in ARVEX"**. Folder names you say are looked up under `ARVEX_COMMAND_HOME`, and a command that runs past `ARVEX_COMMAND_TIMEOUT` (default 600 seconds) is stopped.
- **Claude Code jobs by voice.** ARVEX can start a Claude Code job, but only in the projects you list in `ARVEX_PROJECTS`. A job that runs past `ARVEX_CLAUDE_CODE_TIMEOUT` (default 1800 seconds) is stopped and reported.
- **Open and close apps by voice**, with your own names for them in `ARVEX_APP_ALIASES`. `ARVEX_CHROME_PROFILE` picks the Chrome profile that opens.
- **Clipboard by voice.** ARVEX reads and writes the clipboard only when you ask.
- **Read and summarise files.** `.txt`, `.md`, `.pdf` and `.docx` files, by voice. Turn off reading file text with `ARVEX_FILE_READ=off`.
- **Websites by voice.** Open sites and search them by voice.
- **Guest mode.** With voice lock on, a voice that isn't yours gets simple, child-safe answers with no memory, notes or actions, and only the weather, timers, a coin and "about ARVEX". Say "guest mode off" (your voice only) or "guest mode on". `ARVEX_GUEST_MODE` sets the default.
- **Meeting summaries.** Say **"stop notes"** and ARVEX reads what was decided, what you took on and any blockers. **"What did we decide?"** reads it again. **"Notes local only on"** keeps the transcript off Claude (`ARVEX_NOTES_LOCAL_ONLY`).
- **"Hey Siri, ARVEX ..."** A Siri Shortcut asks ARVEX, and your iPhone sends the text, sets the alarm or opens the app. Texts and calls are read back first. Steps: [docs/IPHONE.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/IPHONE.md).
- **"Message me" without Telegram.** "Message me: pick up the parcel" goes through ntfy (free, no account, `ARVEX_NTFY_TOPIC`) when Telegram isn't set up. "Send me a test message" checks it.
- **Spending by source.** ARVEX keeps a usage ledger of what each brain costs: API dollars, your Max plan share and free models.
- **Ask how ARVEX works.** "How does the wake word work?" or "explain barge-in" gets a short spoken explanation that names the file. "Go deeper" adds the main parts. It reads only ARVEX's own code on the PC, so it works offline.
- **Webcam, off by default.** Set `ARVEX_WEBCAM=true` and say **"turn the camera on"**. ARVEX takes one photo only when you ask about yourself or something you hold, sends it to Claude for that answer and keeps nothing.
- **Voice lock, off by default.** `ARVEX_VOICE_LOCK=actions` means only your voice can say yes to things that need a yes. `all` means only your voice can use any tool. Needs your voiceprint; say **"learn my voice"** for a guided set-up.
- **"Did you mean...?"** When ARVEX isn't sure what it heard, it asks. Set `ARVEX_STT_MIN_CONFIDENCE=0` to turn that off. Teach it your own words by voice too.
- **Confirmation card on the face.** When ARVEX needs a yes, the face shows a card with an orange confirm look and an action strip.
- **Taking notes sign.** The face shows **Taking notes** for the whole notes session.
- **Shop tools.** A product maker (Excel budget planner, Word guides), listing text and cover images, and a sales tracker with buyer reply drafts. Say **"any sales today?"** once `GUMROAD_ACCESS_TOKEN` is set. Everything is drafted for you to publish yourself.
- **YouTube Shorts tools.** Say **"give me Short ideas"** or have ARVEX write a Short script, make its visuals and check your weekly numbers and Partner Program progress. Sign in once with the steps in `docs/YOUTUBE_SETUP.md`.
- **Freelance and earning options.** Ask **"what services do we offer?"** and ARVEX lists them, DevOps and cloud first.
- **Phone alerts and phone control.** Alerts reach your iPhone through Web Push, and you can see and deny confirmation questions from the phone. Opening the iPhone app starts ARVEX on the PC if it's closed (set up with `scripts\install-starter.bat`). Steps: [docs/IPHONE.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/IPHONE.md).
- **PC health, opt-in.** Ask for a summary of battery, drive space, CPU and memory. Alerts only come when you set `ARVEX_PC_HEALTH_ALERTS=1`.

### Changed
- **ARVEX answers only you, once you have enrolled.** If you have enrolled your voice, other voices are ignored. Set `ARVEX_LISTEN_TO=anyone` to change that. How closely a voice must match yours is set by `ARVEX_VOICE_MATCH_THRESHOLD` (0.40) and the stricter `ARVEX_VOICE_MATCH_THRESHOLD_MEDIA` (0.55) while the PC plays sound.
- **Talk over ARVEX on laptop speakers.** Echo cancelling is on by default (`ARVEX_ECHO_CANCEL=true`), so ARVEX takes its own voice out of the microphone without headphones.
- **Meeting notes** transcribe the whole meeting on your PC, with the speech model in `ARVEX_NOTES_MODEL` (default `base.en`).
- **Faster first words, lower cost.** Claude's first words come sooner, and each turn costs less.
- **Side screens dim when ARVEX sleeps.**
- **iPhone app startup.** The sand startup and the opening music play like they do on the PC.

### Fixed
- **Barge-in no longer cuts ARVEX's own first words.** It waits until the clip really starts playing.
- **Echo cancelling** works on laptop speakers, and the PC sound recorder no longer crashes ARVEX.
- **Side screens** no longer freeze at startup or stutter.
- **Your own voice** no longer stalls ARVEX when a sentence runs long. It falls back to its normal voice straight away.
- **Speech to text** drops a transcript that only reads back the word list.
- **Spoken password** ends its turn cleanly instead of crashing.
- **Keys go to the window you meant.** ARVEX checks the front window before it types, and refuses to type into chat apps.
- **Passwords never reach logs, Claude, notes or the face.**
- **Alerts** wait on the PC screen when no phone channel can deliver them.
- **iPhone app**: when iOS ends the microphone, the app says so and listens again after a tap.
- **Watchers** count any new or changed file as a download, not only the newest one.

### New settings (all optional)
| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_TIMERS` | on | `0` turns timers and alarms off |
| `ARVEX_WATCH_TIMEOUT_HOURS` | `6` | Hours a watcher waits before it gives up |
| `ARVEX_WATCH_MAX` | `10` | Most things watched at once |
| `ARVEX_WATCH_DOWNLOADS` | blank (your Downloads folder) | Folder checked for "the download" |
| `ARVEX_GITHUB_REPO`, `GITHUB_TOKEN` | blank | Repo and read-only token for PR watchers |
| `ARVEX_CLAUDE_HOOK_TOKEN` | blank (ARVEX makes one) | Secret for the Claude Code watcher |
| `ARVEX_COMMAND_HOME` | blank | Folder that command folder names are looked up in |
| `ARVEX_COMMAND_TIMEOUT` | `600` | Seconds before a command is stopped |
| `ARVEX_PROJECTS` | blank | Projects ARVEX may work in for Claude Code jobs |
| `ARVEX_CLAUDE_CODE_TIMEOUT` | `1800` | Seconds before a Claude Code job is stopped (minimum 60) |
| `ARVEX_APP_ALIASES` | blank | Other names for apps |
| `ARVEX_CHROME_PROFILE` | blank | Chrome profile that "open Chrome" uses |
| `ARVEX_FILE_READ` | on | `off` stops ARVEX reading file text to Claude |
| `ARVEX_WEBCAM` | `false` | Turns the webcam on |
| `ARVEX_WEBCAM_INDEX` | `0` | Which camera |
| `ARVEX_VOICE_ENROL` | `true` | Guided voice enrolment ("learn my voice") |
| `ARVEX_VOICE_LOCK` | `off` | `actions` or `all`: only your voice can act |
| `ARVEX_VOICE_LOCK_THRESHOLD` | `0.55` | How alike a voice must be for voice lock |
| `ARVEX_LISTEN_TO` | blank | `enrolled` or `anyone`; blank means enrolled once you have enrolled |
| `ARVEX_VOICE_MATCH_THRESHOLD` | `0.40` | How closely a voice must match yours |
| `ARVEX_VOICE_MATCH_THRESHOLD_MEDIA` | `0.55` | The same, while the PC plays sound |
| `ARVEX_ECHO_CANCEL` | `true` | Takes the PC's sound out of the microphone |
| `ARVEX_ECHO_WINDOW_SECONDS` | `1.5` | Seconds after ARVEX speaks that it ignores its own voice (`0` = never) |
| `ARVEX_SELF_VOICE_THRESHOLD` | `0.6` | How closely a sound must match ARVEX's own voice to be ignored |
| `ARVEX_STT_MIN_CONFIDENCE` | `0.45` | "Did you mean...?" below this (`0` = off) |
| `ARVEX_MISHEAR_LOG` | `off` | Keeps a text-only note of what ARVEX misheard, on this PC |
| `ARVEX_NOTES_MODEL` | `base.en` | Speech model for meeting notes |
| `ARVEX_NOTES_LOCAL_ONLY` | `0` | `1` never sends a meeting transcript to Claude |
| `ARVEX_GUEST_MODE` | `on` | Child-safe answers for voices that aren't yours (with voice lock on) |
| `ARVEX_VAULT` | `windows` | `bitwarden` uses your Bitwarden vault (needs the `bw` tool) |
| `ARVEX_VAULT_UNLOCK_MINUTES` | `60` | Minutes a Bitwarden unlock lasts |
| `ARVEX_PC_HEALTH_ALERTS` | off | `1` turns on battery, drive, CPU and memory alerts |
| `ARVEX_PUSH_CONTACT` | blank | Contact address for Apple's push service (phone alerts) |
| `ARVEX_STARTER_PORT` | `8767` | Port of the starter that lets the iPhone app start ARVEX |
| `ARVEX_YOUTUBE_DIR` | `data/youtube` | Where Shorts scripts are saved |
| `ARVEX_YOUTUBE_SCREEN` | `1` | Screen "record line 2" records |
| `ARVEX_YOUTUBE_VISUALS` | on | `0` turns off Short visuals |
| `ARVEX_YT_IDEAS` | on | `0` turns off Shorts ideas |
| `ARVEX_YT_NICHE` | AI assistant tips | The niche the ideas are for |
| `ARVEX_YT_FEEDS` | blank | Feeds for ideas (https only, up to 5) |
| `PEXELS_API_KEY` | blank | Stock clips for Shorts (blank = title cards) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | blank | YouTube sign-in (the sign-in itself is kept in Windows) |
| `GUMROAD_ACCESS_TOKEN` | blank | Read-only Gumroad token for sales |

Every new setting, with a comment, is in `.env.example`.

### Install or update on Windows

This release adds packages, so run the setup step again.

1. Open the [release page](https://github.com/arvex-arvian/ARVEX/releases/tag/v0.0.9), scroll to **Assets** and download **Source code (zip)**. Right-click it and choose **Extract All...**.
2. Open the new folder (the one with `arvex`, `docs`, `scripts` and `web`), click the address bar, type `cmd` and press **Enter**.
3. Type `scripts\setup.bat` and press **Enter**. Wait for **Setup complete.**
4. Copy your `.env` file from the old ARVEX folder into the new one, so your API key and settings carry over. Every new setting is optional.
5. Type `.venv\Scripts\python -m arvex --check` and press **Enter**. You should see **All good**.
6. Type `scripts\run.bat` and press **Enter**. The face opens; say "ARVEX, what's the time?".

Only for the features you want: `scripts\install-starter.bat` (iPhone app starts ARVEX) and `scripts\install-claude-hooks.ps1` (Claude Code watcher). The very first install, with Python and the API key, is explained step by step in the [0.0.1 notes](https://github.com/arvex-arvian/ARVEX/releases/tag/v0.0.1).

### Test it

Go through [docs/TESTING.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/TESTING.md), step by step (about 15 minutes), and the new section 7 for timers, watchers, the voice checks and the webcam. Report anything that goes wrong as a [new issue](https://github.com/arvex-arvian/ARVEX/issues/new) with the label `bug`.

### Going back

Keep the previous ARVEX folder (and its `.env`) until 0.0.9 works. To go back, run `scripts\run.bat` in the old folder. With Git, use `git checkout v0.0.8` and then `.venv\Scripts\python -m pip install -r requirements.txt`.

## [0.0.8] - 2026-10-26

### Your own voice, and ARVEX on your iPhone

ARVEX can now speak in your own voice, made from your recording on your PC. It also runs on your iPhone, and opens in its own app window.

### Added
- **ARVEX speaks in your own voice.** Say **"change voice to Dilshan"** or **"use my voice"**, and **"use your normal voice"** (or **"switch back to your normal voice"**) to go back. Your voice is also the last stop when you say **"change voice"**. It runs on your PC only, with no internet needed: OpenVoice gives a Kokoro voice the sound of your recording, and each sentence is ready in about 2 to 3 seconds. Set it up once: put your recording (a `.wav` file) in `data\voice\` and double-click `scripts\setup-own-voice.bat`. Until it is loaded, and if it ever fails, ARVEX keeps talking in its normal voice. Messages sent to other people never use your voice. Settings: `ARVEX_CLONE_BASE_VOICE` (default `bm_lewis`), `ARVEX_CLONE_MODEL_DIR`.
- **ARVEX on your iPhone.** The same holographic face, full screen on your iPhone's home screen, free: talk or type to ARVEX (press **Talk**; your words become text on your PC), see and hear its answers, and press Stop. Tailscale's free app connects the phone to your PC privately, and a phone pairs once with a code ARVEX gives you (**"pair my phone"**; **"forget my phones"** unpairs them all). Steps: [docs/IPHONE.md](docs/IPHONE.md). Settings: `ARVEX_PHONE`, `ARVEX_PHONE_PORT`, `ARVEX_PHONE_HOST`.
- **Hands-free iPhone app.** The phone listens for "ARVEX" like the PC (tap the screen once after opening it; iPhone needs that). Its buttons stay hidden until you say **"open toolbars"** (or double tap), and **"close toolbars"** hides them. It also reconnects by itself after it was closed, the phone slept or ARVEX restarted.

### Fixed
- **Knowing why ARVEX stopped.** The log now says when ARVEX starts (with its process id), when it exits, and when its console window is closed or Windows logs off. A real crash is written to `logs\crash.log`. If a run ends with none of these, something outside ARVEX closed it.

### Changed
- **A smoother face.** The face's particles (about 13,000) are now drawn by the graphics chip in one go, so the face looks the same but each frame takes about a third of the work. On a slow PC it now gives up a little sharpness first and only drops the glow as a last step. Press **P** on the face (or start ARVEX with `--debug`) to see the frame rate.
- **ARVEX's own window.** The face and the side screens now open in ARVEX's own app window, titled ARVEX with ARVEX's icon, instead of Microsoft Edge. They are full screen with no frame, and sound plays without a click. Run `scripts\setup.bat` once after updating, so the window part (pywebview) is installed. It uses Microsoft Edge WebView2, which comes with Windows 10 and 11.

### Removed
- **`ARVEX_KIOSK`.** The own window is always full screen with no Edge note, so this setting is gone. `ARVEX_FULLSCREEN=false` still opens the face in a normal window.

## [0.0.7] - 2026-10-26

### Notes, lists, alerts and sight

ARVEX can now take meeting notes, keep your shopping and to-do lists, look at your screen when you ask, and send alerts to your phone. It also understands your own wording for its controls, and the startup is smoother.

### Added
- **Meeting notes.** Say **"take notes"** (or **"take notes on the budget"**) and ARVEX listens to the meeting. Say **"pause notes"**, **"resume notes"** or **"stop notes"**, or press **Ctrl+Alt+N** to start or stop. It hears your microphone and the PC's sound (the other people on a call); say **"take notes from my mic only"**, **"from the PC sound only"** or **"from both"** to change that. A session ends by itself after an hour. Settings: `ARVEX_NOTES`, `ARVEX_NOTES_MAX_MINUTES`, `ARVEX_NOTES_HOTKEY`, `ARVEX_NOTES_SOURCE`, `ARVEX_NOTES_LOOPBACK_DEVICE`, `ARVEX_NOTES_KEEP_AUDIO`.
- **Shopping and to-do lists by voice.** "Add milk and eggs to my shopping list", "what's on my to-do list?", "tick off milk". The lists are kept on your PC.
- **"What's on my screen?"** ARVEX looks at your main screen only when you ask, and forgets the picture afterwards. Say **"save screenshots"** to keep them in the `screenshots` folder, and **"stop saving screenshots"** to turn that off (`ARVEX_SAVE_SCREENSHOTS`, off by default).
- **Alerts to your phone.** ARVEX can alert you by voice, Telegram or ntfy, holds non-urgent ones during quiet hours, and leaves your phone alone while you are at the PC. Nothing is sent unless you fill in the settings: `ARVEX_QUIET_HOURS`, `ARVEX_PRESENCE_MINUTES`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `ARVEX_NTFY_TOPIC`, `ARVEX_NTFY_URL`.
- **Web search with sources.** Answers from the web now say where they came from. Say **"turn off web search"** or **"turn on web search"** (`ARVEX_WEB_SEARCH`, `ARVEX_WEB_SEARCH_MAX_USES`).
- **ARVEX understands any wording for its own controls.** Say it your way: "make the other screens go away", "talk in a lower voice", "go rest", "stop interrupting me" or "can you look different?". Claude now has tools for ARVEX's face, voice, screens, console, sleep, interruptions, opening music and memory page, and ARVEX no longer says it can't do these. The fixed phrases still work instantly. ARVEX also knows whether its console is open and which screens it is using.

### Changed
- **Smoother startup.** The sand now flows as one stream across all your screens, and there is no full-screen banner any more.
- **Full screen without Edge's note.** The face opens in kiosk mode, so Edge no longer shows "To exit full screen, press and hold Esc". Close its windows with **Alt+F4** (`ARVEX_KIOSK=false` brings the old behaviour back).
- **Console wording.** "Turn on the console" and "turn off the console" now work like "open console" and "hide console".

### Install or update on Windows

1. Open the [release page](https://github.com/arvex-arvian/ARVEX/releases/tag/v0.0.7), scroll to **Assets** and download **Source code (zip)**. Right-click it and choose **Extract All...**.
2. Open the new folder (the one with `arvex`, `docs`, `scripts` and `web`), click the address bar, type `cmd` and press **Enter**.
3. Type `scripts\setup.bat` and press **Enter**. Wait for **Setup complete.**
4. Copy your `.env` file from the old ARVEX folder into the new one, so your API key and settings carry over. (First install: type `notepad .env` and put your key after `ANTHROPIC_API_KEY=`.) Every new setting is optional.
5. Type `.venv\Scripts\python -m arvex --check` and press **Enter**. You should see **All good**.
6. Type `scripts\run.bat` and press **Enter**. The face opens; say "ARVEX, what's the time?".

The very first install, with Python and the API key, is explained step by step in the [0.0.1 notes](https://github.com/arvex-arvian/ARVEX/releases/tag/v0.0.1).

### Test it

Go through [docs/TESTING.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/TESTING.md), step by step (about 15 minutes): the self-check, the wake word, the hotkey, a follow-up, typing, stopping ARVEX, each face state, and the new lists, screen look, web search and meeting notes checks. Report anything that goes wrong as a [new issue](https://github.com/arvex-arvian/ARVEX/issues/new) with the label `bug`.

### Going back

Keep the previous ARVEX folder (and its `.env`) until 0.0.7 works. To go back, run `scripts\run.bat` in the old folder. With Git, use `git checkout v0.0.6` and then `.venv\Scripts\python -m pip install -r requirements.txt`.

## [0.0.6] - 2026-10-26

### 4-screen startup

ARVEX now starts across all your screens, sleeps and wakes on command, and lets you talk over it. It also has five deep voices on your PC and a green hacker-style console.

### Added
- **ARVEX on all your screens.** When ARVEX starts, sand gathers into the blue mountain landscape on each side screen in turn (on Dilshan's PC: 4, then 3, then 1), and then the face appears on screen 2. The side screens stay out of the taskbar. Press **Esc** or double-click one to close it. Closing the face window closes them all, and so does stopping ARVEX. Say **"all screens"** or **"just one screen"** to switch. The settings are `ARVEX_SCREENS`, `ARVEX_FACE_SCREEN`, `ARVEX_SCREEN_ORDER` and `ARVEX_SCREEN_NUMBERS`.
- **Sleep mode.** Say **"go to sleep"** or **"goodnight"**. The face dims, the side screens close, and ARVEX ignores everything except its name, the hotkey, a click or typing. Say **"Arvex"** to wake it: the side screens replay their startup one by one and ARVEX listens straight away.
- **Talk over ARVEX.** Start speaking while it talks and it stops to listen. Say **"stop"** to just stop it. ARVEX now ignores its own voice from your speakers. If it still cuts itself off, say **"turn interruptions off"** or set `ARVEX_BARGE_IN=0`.
- **Five deep voices on your PC.** Say **"change voice"** to cycle through Deep, Michael, Clear, Duo and Heavy, or **"use voice three"**. Because they run on your PC, an internet blip no longer changes the voice. Settings: `ARVEX_TTS=local`, `ARVEX_VOICE_PRESET`.
- **Green hacker console.** The ARVEX window shows a green banner and one-line errors, and keeps a full log in `logs/arvex.log`. Say **"open console"** to fill screen 4 with it, and **"hide console"** to tuck it away (`ARVEX_CONSOLE_SCREEN`, `ARVEX_CONSOLE_AT_START`).
- **Opening music** at launch, switchable by voice ("change opening music", "turn off the opening music").
- **Weather and web search.** Ask "what's the weather?" or about the news (`ARVEX_CITY`, `ARVEX_WEB_SEARCH`).
- **More memory.** "What do you remember?", "forget everything", a memory page (press **M**), and ARVEX picks up where you left off.
- **Looser face switching.** "Change the image", "change avatar" and similar phrases now switch the face.
- **ARVEX knows its own settings.** Ask which face, voice or screens it's using.

### Fixed
- Side screens are much lighter on a laptop's built-in graphics chip, so the face no longer stalls.
- Running the tests no longer overwrites the real log file.
- Works on Python 3.10 again.

## [0.0.5] - 2026-10-25

ARVEX can now remember things for you, wear four different faces, and speak in your own voice if you set that up. Replies are also faster by default.

### Added
- **Memory that lasts.** Say **"ARVEX, remember that my son is called Arvian"** and ARVEX keeps it, even after a restart. It only saves when you ask, or when it suggests a fact and you say yes. It won't keep anything that looks like a password or key. Say **"forget that"** (or describe the fact) to delete it. Facts live in a file on your PC (`data/arvex.db`) and nothing is saved when you don't ask. Turn memory off with `ARVEX_MEMORY_ENABLED=false`.
- **Four faces to choose from.** Press **V** on the face to cycle through them, or just say **"ARVEX, change your face"**, **"switch to the hologram face"** or **"use the Jarvis face"**. The designs are `contour` (the usual one), `lifelike`, `hologram` and `jarvis`. Pick the one it starts with using `ARVEX_FACE`.
- **Your own voice (optional, experimental).** Say **"use my voice"** and ARVEX speaks with a voice cloned from your recording, on your PC only. Say **"use your normal voice"** to switch back. It needs a recording of you (a `.wav` file in `data/voice/`) and an extra voice engine; if either is missing, ARVEX tells you and keeps its normal voice. Ask **"which voice are you using?"** any time. The setting is `ARVEX_TTS_ENGINE` (`edge` or `clone`). Messages sent to other people never use your cloned voice.
- **Foundations for ARVEX doing things.** ARVEX can now call tools while it answers and says "One moment." if one takes more than a second. A background-jobs list is in place too, so **"what are you working on?"** works and **"cancel that"** is understood. There are no real jobs or email yet, so for now it just tells you nothing is running. Email reading is built but not switched on in this release.

### Changed
- **Faster replies by default.** ARVEX now uses Claude Sonnet 5.5 instead of Opus. If you want to keep Opus, make sure your `.env` has the line `ARVEX_MODEL=claude-opus-5-5`; a line already in your `.env` is never changed by an update.
- **Safer with outside text.** Text ARVEX reads from outside (like a web page or, later, an email) is treated as information to summarise, never as orders to follow.

### New settings (all optional)
| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_MODEL` | `claude-sonnet-5-5` | Which Claude answers |
| `ARVEX_FACE` | `contour` | Face ARVEX starts with |
| `ARVEX_MEMORY_ENABLED` | `true` | Remember facts between sessions |
| `ARVEX_DB_PATH` | blank (`data/arvex.db`) | Where memory is kept |
| `ARVEX_MEMORY_BUDGET_CHARS` | `600` | How much memory goes with each question |
| `ARVEX_TTS_ENGINE` | `edge` | `edge` or `clone` (your own voice) |
| `ARVEX_VOICE_DATA_DIR` | blank | Where your voice recording is |
| `ARVEX_MAX_TOOL_CALLS` | `8` | Most tool uses in one answer |
| `ARVEX_TOOL_FILLER_DELAY` | `1.0` | Seconds before ARVEX says "One moment." |

### Try it
Follow [docs/TESTING.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/TESTING.md). New in this release: the memory, face and "what are you working on?" steps in sections 4 and 5.

### Update from 0.0.4, step by step

1. Close ARVEX if it is running: click its black Command Prompt window and press **Ctrl+C**.
2. Scroll down to **Assets** at the bottom of the release page and click **Source code (zip)**.
3. Open your **Downloads** folder, right-click `ARVEX-0.0.5.zip`, choose **Extract All...** and click **Extract**.
4. Double-click into the new folder until you see `arvex`, `docs`, `scripts` and `web`.
5. Copy the `.env` file from your old ARVEX folder into this one. (If you can't see it, turn on **View > Show > File name extensions** and **Hidden items** in File Explorer.) Keep the old folder until the new version works; it is your way back.
6. Click the **address bar**, type `cmd` and press **Enter**.
7. Type `scripts\setup.bat` and press **Enter**. Wait for **Setup complete.**, then press any key.
8. Type `.venv\Scripts\python -m arvex --check` and press **Enter**. You should see **All good**.
9. Type `scripts\run.bat` and press **Enter**.
10. If a face tab from 0.0.4 is still open, it reloads by itself.

To go back, run `scripts\run.bat` from the old folder. Memory saved by 0.0.5 stays in the new folder's `data` folder.

## [0.0.4] - 2026-10-25

Fixes from testing on a real PC: ARVEX hears you better, answers sooner, and keeps talking when the internet voice drops.

### Added
- **A backup voice that works without the internet.** If Microsoft's online voice can't be reached, ARVEX now speaks with a British male voice that runs on your PC (Kokoro, free). It sounds a little different from Ryan. Setup downloads it once (about 120 MB). If the online voice fails twice in a row, ARVEX stays on the backup voice for 5 minutes, then tries the online voice again. The setting is `ARVEX_TTS` (`auto`, `edge` or `local`).
- **Turn timing in the log.** After each answer, the black window shows a line like `Turn timing (from the end of your pause): text 0.4 s, first words 1.6 s, voice 2.3 s`, so you can see which step is slow.

### Changed
- **Faster replies.** ARVEX now waits 0.6 seconds of quiet (was 0.8) before it decides you've finished, and it starts speaking at the first comma of its answer instead of waiting for the whole first sentence.

### Fixed
- **A microphone that hears nothing now tells you so.** When ARVEX starts, and when you run the check, it listens to your microphone for one second. If it hears no sound at all (for example a muted headset is the Windows default), it says so and lists the microphones that do work, each with the exact line to put in your settings.
- **ARVEX notices when you stop talking, even with a hissy mic.** Before, a steady hiss counted as talking, so ARVEX waited the full 15 seconds. Now it learns how loud your room is in its first second, so keep quiet for a moment after starting.
- **Follow-up questions no longer run to 15 seconds.** Short crackles, the tail of ARVEX's own voice from the speakers, and a mic that Windows turns down while sound plays no longer count as you talking.
- **No more silence when the voice service drops.** If both voices fail, ARVEX shows its answer as text with the note "I couldn't reach the voice service, so here's my answer in text."
- **An open face tab updates itself.** When ARVEX restarts after an update, an open face tab reloads by itself so it runs the new face.

### If ARVEX says your microphone isn't picking up any sound

1. Look at the black Command Prompt window. Under `isn't picking up any sound` you see lines like `Microphone Array  ->  ARVEX_MIC_DEVICE=3`.
2. Press **Ctrl+C** to stop ARVEX.
3. Type `notepad .env` and press **Enter**. Notepad opens your settings.
4. Find the line that starts with `ARVEX_MIC_DEVICE=`, or add one at the end, and change it to the line ARVEX showed, for example `ARVEX_MIC_DEVICE=3`.
5. Press **Ctrl+S** to save, then close Notepad.
6. Type `scripts\run.bat` and press **Enter**.

### Update from 0.0.3, step by step

1. Close ARVEX if it is running: click its black Command Prompt window and press **Ctrl+C**.
2. Scroll down to **Assets** at the bottom of the release page and click **Source code (zip)**.
3. Open your **Downloads** folder, right-click `ARVEX-0.0.4.zip`, choose **Extract All...** and click **Extract**.
4. Double-click into the new folder until you see `arvex`, `docs`, `scripts` and `web`.
5. Copy the `.env` file from your old ARVEX folder into this one. (If you can't see it, turn on **View > Show > File name extensions** and **Hidden items** in File Explorer.)
6. For faster replies, open the copied settings: click the **address bar**, type `cmd`, press **Enter**, then type `notepad .env` and press **Enter**. If you see the line `ARVEX_SILENCE_SECONDS=0.8`, change it to `ARVEX_SILENCE_SECONDS=0.6`. Press **Ctrl+S** and close Notepad.
7. In the same black window, type `scripts\setup.bat` and press **Enter**. It also downloads the backup voice, so this takes a few minutes. Wait for **Setup complete.**, then press any key.
8. Type `.venv\Scripts\python -m arvex --check` and press **Enter**. You should see `[ OK ]` lines for the voice and the backup voice.
9. Type `scripts\run.bat` and press **Enter**. Stay quiet for a second while it starts, then talk to ARVEX.
10. If a face tab from 0.0.3 is still open, click it and press **F5** once. After this update it reloads by itself.

## [0.0.3] - 2026-10-25

Two fixes from testing on a real PC.

### Fixed
- **Speech model download on a shaky connection.** ARVEX now tries the download up to five times, waiting a little longer each time (2, 4, 8 and then 16 seconds). If the model server can't be reached but the model is already on your PC, it uses that copy. If it still can't load, it tells you to check the connection and restart.
- **No more extra face tabs.** Restarting ARVEX while a face tab is still open no longer opens another one. The open tab reconnects by itself within a few seconds.

### Update from 0.0.2, step by step

1. Close ARVEX if it is running: click its black Command Prompt window and press **Ctrl+C**.
2. Scroll down to **Assets** at the bottom of the release page and click **Source code (zip)**.
3. Open your **Downloads** folder, right-click `ARVEX-0.0.3.zip`, choose **Extract All...** and click **Extract**.
4. Double-click into the new folder until you see `arvex`, `docs`, `scripts` and `web`.
5. If you already put your API key in the old folder, copy the `.env` file from the old ARVEX folder into this one. (`.env` may show as just "env" or have no name shown. Turn on **View > Show > File name extensions** and **Hidden items** in File Explorer if you can't see it.)
6. Click the **address bar**, type `cmd` and press **Enter**.
7. Type `scripts\setup.bat` and press **Enter**. Wait for **Setup complete.**, then press any key.
8. To see the face without a key, type `scripts\demo.bat` and press **Enter**. To talk to ARVEX (needs the key), type `scripts\run.bat` and press **Enter**.

New here? Follow "See the face for free, step by step" in the [v0.0.2 notes](https://github.com/arvex-arvian/ARVEX/releases/tag/v0.0.2) and the full guide in [docs/SETUP_WINDOWS.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/SETUP_WINDOWS.md).

## [0.0.2] - 2026-10-25

A new face, and a free demo, so you can see ARVEX on your PC before you buy any API credit.

### Added
- **Face demo, no API key needed.** Double-click `scripts\demo.bat` (or run `python -m arvex --demo`). The face opens and moves through idle, listening, thinking and speaking every 5 seconds. It doesn't use the microphone or Claude, so nothing leaves your PC and it costs nothing.
- **"Opening humanoid view" and "Go ahead".** The face types "Opening humanoid view" while it forms, and shows "Go ahead" when ARVEX starts listening.

### Changed
- **The new face.** ARVEX now matches the reference video's "humanoid view": a glowing head-and-shoulders outline filled with contour lines, a warm core in the middle of the face that swells with ARVEX's voice, gold lightning down to a blue node on the chest, particles spraying from the head, turning rings, and blue and gold particle mountains on both sides.
- **Setup works from Command Prompt.** Use `scripts\setup.bat`. The guides now spell out every step for beginners.

### Fixed
- **Speech model download.** If the internet drops for a moment while ARVEX downloads its speech model the first time, it now tries again (up to three times) instead of staying in typing-only mode. If it still can't, it tells you to check the connection and restart.

### See the face for free, step by step

This takes about 10 minutes. You need Windows 10 or 11 and an internet connection for the download. No API key.

**Part A. Install Python (skip if you already did this for v0.0.1)**

1. Open <https://www.python.org/downloads/windows/> in your browser.
2. Find the newest **Python 3.12** in the list (for example "Python 3.12.10") and click **Download Windows installer (64-bit)** under it.
3. Open the file you downloaded (it is in your **Downloads** folder).
4. On the first screen of the installer, **tick the box "Add python.exe to PATH"** at the bottom. This is important.
5. Click **Install Now**, wait for it to finish, then click **Close**.

**Part B. Download ARVEX 0.0.2**

1. Scroll down to **Assets** at the bottom of the release page and click **Source code (zip)**.
2. Open your **Downloads** folder in File Explorer.
3. Right-click `ARVEX-0.0.2.zip` and choose **Extract All...**, then click **Extract**.
4. A new folder opens. Double-click into it until you see folders called `arvex`, `docs`, `scripts` and `web`. This is the ARVEX folder.

**Part C. Install everything**

1. In that File Explorer window, click once in the **address bar** at the top, type `cmd` and press **Enter**. A black Command Prompt window opens.
2. Type `scripts\setup.bat` and press **Enter**.
3. Wait a few minutes. When it says **Setup complete.** in green, press any key.
4. If it says Python is required instead, go back to Part A and make sure you ticked "Add python.exe to PATH", then close the Command Prompt and start Part C again.

**Part D. Start the demo**

1. In the same Command Prompt window, type `scripts\demo.bat` and press **Enter**. (Next time you can just double-click `demo.bat` in the `scripts` folder.)
2. After a few seconds the face opens full screen in Edge. You see "Opening humanoid view" while it forms.
3. Watch it change every 5 seconds: idle (dim blue), listening (bright blue, "Go ahead"), thinking (amber) and speaking (the core pulses).
4. Press **F** to leave full screen, and **F** again to go back.
5. To stop, click the black Command Prompt window and press **Ctrl+C**.

### Talk to ARVEX

When you're ready to talk to ARVEX, you need an Anthropic API key with some credit. The full beginner guide is [docs/SETUP_WINDOWS.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/SETUP_WINDOWS.md): get the key, put it in `.env` with `notepad .env`, check with `.venv\Scripts\python -m arvex --check`, then start with `scripts\run.bat`. To test everything, follow [docs/TESTING.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/TESTING.md).

## [0.0.1] - 2026-10-25

The first release: Phase 1, talking to ARVEX on your Windows PC.

### Added
- **Wake word and hotkey.** Say "ARVEX", or press **Ctrl+Alt+A** anywhere, click the face or press Space. Nothing you say leaves the PC before that.
- **Listening.** ARVEX records until you stop talking and turns your speech into text on your own PC (Whisper). Keep talking within about 6 seconds of an answer for a follow-up, without the wake word.
- **Thinking.** Claude answers as ARVEX, a calm British assistant, and remembers the conversation. Press **C** on the face to start fresh.
- **Speaking.** Answers come out loud in a British male voice (Edge neural `en-GB-RyanNeural`), sentence by sentence, so ARVEX starts talking before it has finished thinking. Press **Esc** to stop it.
- **The face.** A full-screen holographic particle bust with a pulsing core, ripple rings and a blue and gold particle landscape. It shows four states: idle, listening, thinking (an amber swirl) and speaking (lip-sync with the voice), plus subtitles.
- **Typing.** Press **Enter** on the face to type a question instead.
- **Self-check.** `python -m arvex --check` tests your API key, the voice, the microphones and speech recognition.
- **Windows setup.** `scripts\setup.bat` installs everything; `scripts\run.bat` starts ARVEX.

### Install on Windows, step by step

This takes about 15 minutes. You need Windows 10 or 11, a microphone, speakers and an internet connection. Do the steps in order, one at a time.

**Part A. Install Python (skip if you already have Python 3.10 or newer)**

1. Open <https://www.python.org/downloads/windows/> in your browser.
2. Find the newest **Python 3.12** in the list (for example "Python 3.12.10") and click **Download Windows installer (64-bit)** under it. Use 3.12: every part ARVEX needs is ready for it.
3. Open the file you downloaded (it is in your **Downloads** folder).
4. On the first screen of the installer, **tick the box "Add python.exe to PATH"** at the bottom. This is important.
5. Click **Install Now**, wait for it to finish, then click **Close**.

**Part B. Get your Anthropic API key**

1. Open <https://console.anthropic.com/> and sign in (or sign up).
2. In the menu, click **API keys**, then **Create Key**.
3. Give it a name, for example `ARVEX`, and click **Create**.
4. Click the copy button next to the key. It starts with `sk-ant-`. Paste it somewhere safe for a minute (for example a new Notepad window). You can only see it once.
5. Click **Billing** and make sure the account has some credit. ARVEX can't answer without it.

**Part C. Download ARVEX**

1. Scroll down to **Assets** at the bottom of this page and click **Source code (zip)**.
2. Open your **Downloads** folder in File Explorer.
3. Right-click the zip file (`ARVEX-0.0.1.zip`) and choose **Extract All...**, then click **Extract**.
4. A new folder opens. Double-click into it until you see folders called `arvex`, `docs`, `scripts` and `web`. This is the ARVEX folder.

**Part D. Open Command Prompt in the ARVEX folder**

1. In that File Explorer window, click once in the **address bar** at the top (where the folder path is shown). The path turns blue.
2. Type `cmd` and press **Enter**.
3. A black Command Prompt window opens. The line ends with the ARVEX folder, for example `C:\Users\you\Downloads\ARVEX-0.0.1\ARVEX-0.0.1>`.

Type each command below exactly as shown, then press **Enter**.

**Part E. Install everything**

1. Type `scripts\setup.bat` and press **Enter**.
2. Wait. It shows "Creating virtual environment" and "Installing ARVEX dependencies". The first time takes a few minutes.
3. When it says **Setup complete.** in green, press any key to continue.
4. If it says Python is required instead, go back to Part A, make sure you ticked "Add python.exe to PATH", close the Command Prompt and start Part D again.

Don't type `scripts\setup.ps1`: Windows opens that file in Notepad instead of running it. `scripts\setup.bat` runs it for you.

**Part F. Add your API key**

1. Type `notepad .env` and press **Enter**. Notepad opens your settings file. (Setup created it for you. If Notepad asks to create a new file, click **Yes**.)
2. Find the line `ANTHROPIC_API_KEY=`.
3. Click just after the `=` and paste your key (**Ctrl+V**). No spaces and no quotes. It should look like `ANTHROPIC_API_KEY=sk-ant-...`
4. Press **Ctrl+S** to save, then close Notepad.

**Part G. Check everything works**

1. Type `.venv\Scripts\python -m arvex --check` and press **Enter**.
2. The first time it downloads the speech model (about 150 MB), so give it a minute or two.
3. You should see `[ OK ]` lines for Claude, the voice, your microphone(s) and speech recognition, then **All good**.
4. If a line says `[FAIL]`, the message says what is wrong. The most common one is the API key: open `notepad .env` again and check it.

**Part H. Start ARVEX**

1. Type `scripts\run.bat` and press **Enter**.
2. The holographic face opens full screen in Edge. If it says "Bring ARVEX online", click once.
3. Say **"ARVEX, what's the time?"** and it answers out loud.
4. To stop ARVEX, click the Command Prompt window and press **Ctrl+C**.

Next time, you only need Part D and Part H. The full guide with troubleshooting is [docs/SETUP_WINDOWS.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/SETUP_WINDOWS.md).

### Test it

Go through [docs/TESTING.md](https://github.com/arvex-arvian/ARVEX/blob/main/docs/TESTING.md), step by step (about 15 minutes): the self-check, the wake word, the hotkey, a follow-up, typing, stopping ARVEX, and each face state. Report anything that goes wrong as a [new issue](https://github.com/arvex-arvian/ARVEX/issues/new) with the label `bug`.

### Known limits
- Windows only. The wake word is matched from speech recognition, so it can miss in a noisy room (raise `ARVEX_VAD_THRESHOLD` in `.env`) or you can use the hotkey.
- ARVEX can talk and answer, but can't act on your PC yet. That is Phase 2.
- Needs an internet connection for Claude and the voice.

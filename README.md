# ARVEX

A Jarvis-style AI voice assistant for Windows, named after Arvian.

Say **"ARVEX"** (or press **Ctrl+Alt+A**) and ask anything. ARVEX listens, thinks with Claude, and answers out loud in a British voice, while a full-screen holographic particle face swirls, listens, thinks and speaks.

## What ARVEX can do

This list is kept up to date: every change that adds or changes something you can do updates it in the same PR. The exact words to say are in [docs/VOICE_COMMANDS.md](docs/VOICE_COMMANDS.md); you can also just say it your own way. Every tool, how risky it is, how to switch one off and the kill switch: [docs/abilities.md](docs/abilities.md).

Tap a group to open it. Each starts with a few things to say.

<details>
<summary><b>🗣️ Talk & stop</b>: "ARVEX, stop", "stop everything", "be brief", "why are you slow?"</summary>

- **Talk:** wake it with "ARVEX", Ctrl+Alt+A, a click or Space, ask anything, and keep talking for follow-ups. It answers with Claude in a deep British voice, can search the web for news and facts, and asks "Did you mean...?" when it isn't sure what it heard.
- **Stop it:** talk over it or say "stop" while it speaks. "ARVEX, stop", "stop everything" or Ctrl+Alt+Esc stops everything and pauses its tools until you say "resume". "Turn interruptions off" means only "ARVEX, stop" cuts it off.
- **Reply speed:** "how fast are you today?" gives today's average time to ARVEX's first word against recent days, says when today is slower than usual and names the slowest step (speech to text, the brain or the voice), read from its own log. "Show my speed chart" (or R) shows the last 7 days as bars beside the face. "How fast are you?" gives the median and worst time to the first word over your last ten turns ("how fast are you on the phone?" for hands-free phone turns, "how fast are you offline?" for the last offline bench).
- **Reply length:** "be brief", "you can say more" and "talk normally" set how long ARVEX's answers are, and the choice is kept across restarts. "How much are you saying?" tells you the current setting.
- **Why slow?:** "why are you slow?" or "what's slowing you down?" says why the last slow reply was slow: which step took longest (speech to text, the AI service, a command or the voice), how long, and whether the laptop's CPU was busy. "Show what's slow" puts the last 8 replies with their reasons beside the face, and the iPhone app's Dashboard has the same "Why slow?" list.
- **Small things:** flip a coin, roll a die.
- **Incidents:** Ask **"any incidents?"** and ARVEX names how many of its own failures are open and the most frequent one, from a local list that never holds what you said.
- **Say it your way:** "make it quieter", "kill the monitors" or "time for bed" work like the usual words, even with a small mishear. "Stop guessing commands" keeps it to close matches.
- **Yes or no:** "yes start", "yep" and "go ahead" count as yes; an unclear "hmm" gets one "Sorry, was that a yes?".
- **Sound goes down while you talk:** when you say "ARVEX", other apps drop to 20% and come back after. "Stop lowering the sound when I talk" turns it off.
- **When something goes wrong:** "ARVEX, report a problem" saves the last 2 minutes of its log in `data\reports\` on this PC. "Any glitches today?" counts its own glitches (`/bugs` on this PC lists them).

</details>

<details>
<summary><b>✨ Face & screens</b>: "change your face", "pin the clock", "move to screen 2", "throw this to the left"</summary>

- **Its face and screens:** four faces (say "change your face" or press V), captions under the face, "pin the clock" (or K) to keep the clock showing, "announce the hour" to hear the time on each full hour while you're at the PC, startup sand across all your screens, "go to sleep" and "ARVEX" to wake, "move to screen 2" and "which screen are you on?" (remembered for next time), "go to the TV" and "come back" (HDMI or Win+K), "close all screens", the green console on a screen, and a choice of opening music.
- **Throw a window:** "throw this to the left", "send this down" or "move this to the left screen" moves the window you were using to the screen in that direction. "Send this left" without the word "screen" still snaps it to the left half of the same screen.
- **Screen nicknames:** "move this to the laptop" or "put Spotify on the left screen" moves a window by the name or place of a screen, not only its number.
- **Window trails:** "turn window trails off" / "turn window trails on" (or **W** on the face) switches the particle trail the face draws when a window changes screens.
- **Themes:** "blue and green theme", "burgundy and gold theme" or "white and rose" recolours the face; "next theme" (or **E**), "list themes" and "theme off". Kept after a restart.
- **TV layout:** "TV mode" (or **D**) makes the text big enough to read from the sofa, with a coloured ring for listening, thinking and speaking; "desk layout" goes back.
- **Which brain is talking:** a small corner label on the face says Claude, Local brain or Backup brain after each reply, amber with "offline" when Claude can't be reached.
- **Send the face by place:** "move your face to the top screen" or "go to the laptop screen" (a nickname from `ARVEX_MONITOR_NAMES`).
- **Wake and sleep show, off by default:** "turn the wake show on" plays the light scene, moves the desk and sends a gold sand stream across your screens (both laptops with `ARVEX_SHOW_ROLE`) before the face forms. "Where is your face?" and "show your face here" pick the laptop.

</details>

<details>
<summary><b>🎙️ Voice & hearing</b>: "remember the word Kottawa", "when I say acex I mean ARVEX", "learn my voice"</summary>

- **Its voice:** five voices to pick from by name or number, or your own voice.
- **Hearing you better:** teach it words ("remember the word Kottawa"), fix mishearings ("when I say acex I mean ARVEX"), an accent check, "learn my voice" (or L) to record your voiceprint step by step, and, if you turn it on, learning from your corrections. Once your voiceprint is enrolled it only answers your voice ("listen to anyone" or the hotkey lets anyone in, "who did you hear?" names the voices it ignored, and "show ignored voices" or I lists them with their scores on the face).
- **Quick listening:** with a fan or game noise on, ARVEX ends your turn about a second after your words stop. "Turn off quick listening" if it cuts you off.
- **Sinhala:** "say good morning in Sinhala" speaks it in a Sinhala voice; "speak Sinhala", "switch to English" and "what language are you on?" set the language (hearing stays English for now).
- **Voice training:** "record my reading set" records ten lines a session on this PC (`data/voice-samples/`) for a future accent fine-tune; "delete my voice samples" removes them.

</details>

<details>
<summary><b>🧠 Memory & lists</b>: "remember that ...", "what do you remember?", "what did you do today?"</summary>

- **Memory:** "remember that ...", "forget that", "what do you remember?", "forget everything" (it asks first), a memories page on the face, and short notes of past chats you can turn off or clear.
- **Its own log:** "what did you do today?" reads back what it did on your PC.
- **Daily log, off by default:** "start keeping a daily log" keeps your chats on this PC for 90 days (`ARVEX_DAILY_LOG_DAYS`), without anything that looks like a password. "What did we talk about yesterday?" or "what did we say about the VPN?" searches it offline; "forget today's log" and "delete the whole log" clear it.
- **Find by meaning:** with `ARVEX_MEMORY_EMBED_MODEL` set to an Ollama embedding model on this PC, "what's my wife's name?" finds a memory that shares no words with the question.
- **Lists and contacts:** shopping and to-do lists, shown as a card beside the face that hides by itself, on Esc or on "hide the list", and your contacts list.

</details>

<details>
<summary><b>💻 Your PC</b>: "open Chrome", "What's on my screen?", "minimise everything", "turn the camera on"</summary>

- **Your PC:** volume, music keys, brightness and lock. Open and close apps by name ("open Chrome", "close Spotify"; closing asks first; if the app doesn't come to the front it says so, and `ARVEX_CHROME_PROFILE` picks Chrome's profile). Open a site or search it ("open YouTube and search lo-fi", "google best ramen") from a fixed list of well-known sites, including the office dashboard and your earnings dashboard; add "on screen 1" (to 9) to open it maximised in Chrome on that screen ("open the dashboard on screen 1"). Sleep and shut down, and typing or pressing keys for you, only after your spoken yes; it never types into the wrong window: not if the app you just opened isn't in front, and not into a chat app (WhatsApp, Claude, Slack...) unless you name it. "What's on my screen?" looks once at the screen you're working on (or "what's on screen 3?") and forgets the picture. Arrange windows by voice: "switch to VS Code", "minimise everything" and "bring them back", "put Chrome on the left", "maximise Chrome", "minimise this", and between screens: "move Chrome to screen 2", "put this on the next screen", "which screen is Spotify on?". It never closes a window or touches ARVEX's own screens, and if the app isn't open it asks before opening it.
- **Clipboard:** "summarise what I copied" has Claude read the plain text on it, only when you ask. "Copy that" copies ARVEX's last reply, and "clear the clipboard" empties it.
- **Webcam, off by default:** say "turn the camera on" (until ARVEX restarts), or set `ARVEX_WEBCAM=true` to keep it on. "What am I holding?" takes one photo for that answer and keeps nothing.
- **Run commands:** "run git status in ARVEX" or "run the tests in ARVEX" run in the background and tell you the result; other commands are read back and need your yes, dangerous ones are refused, and "stop that command" stops one.
- **PC health:** "how's the PC doing?" gives CPU, memory, free disk space and battery in a sentence, answered locally. "Turn on PC health alerts" (off by default) tells you once about a low battery, a nearly full drive, or CPU or memory stuck high.
- **What this PC can run:** "what can this PC run?" (or `python -m arvex --hardware`) checks memory, free disk and the graphics card and says which free local brain fits, with what to free up if it is too small.
- **Away mode:** before a trip say "I'm going away" and the PC stops sleeping while plugged in, so your iPhone can start ARVEX from anywhere; "I'm back home" puts your sleep settings back and "is away mode on?" checks. Guide for coming back after a power cut: [docs/IPHONE.md](docs/IPHONE.md#away-from-home-keep-the-pc-awake).
- **Air Control:** Say "turn air control on" and move the mouse with your hand in front of the webcam: point to move, pinch to click, a fist to pause. Off by default, never runs while the camera is off, and stops at once by voice, hotkey or locking the screen.
- **Updates itself:** after 10 idle minutes ARVEX updates its own copy (fast-forward only, your files untouched, restart once). Ask "Are you up to date?" or say "Update yourself".
- **Your room lights:** "party mode", "wake scene", "sleep scene" and "lights off" play light scenes on the WLED strips (zones in your copy of `config/lights_zones.json`, scenes in `config/scenes/`).
- **Your mouse:** ask "is the mouse linked?" to hear whether Mouse Without Borders is connected between your PCs.
- **Game mode:** say or type "game mode" (or "PS5 mode") and every screen on that PC except the middle one goes black, with no internet needed; on the PC with the desk it starts to your game height (M2). "Game mode off" or "normal screens" brings your normal screens back, Esc twice hides the black screens, and creating the file `data/game.stop` ends game mode if voice can't. It is off after a restart.
- **Wall touchscreen:** with `ARVEX_WALL_TOUCH=true` and Air Control on, say "calibrate the wall" and pinch the four corners the face shows. Then a quick pinch on the wall, projected picture or spare screen clicks there on the face's screen, and a fist pauses it. "Wall touch off" goes back to the normal air mouse. Off by default.
- **Local vision:** with `ARVEX_LOCAL_VISION_MODEL` set to a vision model on this PC (for example `moondream` in Ollama) and local tools on, "what's on my screen?" and "what am I holding?" also work offline on the local brain. The picture goes only to that model on this PC.
- **Standing desk:** with `ARVEX_DESK_URL` set, "desk up", "desk down", "standing desk", "sitting desk" or "desk preset 2"; "stop" or "desk stop" stops it at once. "Turn on desk up on wake" and "turn on desk down on sleep" move it with ARVEX (off by default).
- **The TV:** "turn on the TV", "open YouTube on the TV", "TV volume to 20", "mute the TV" and "is the TV on?" on the Hisense over your home network (`ARVEX_TV_HOST`, `ARVEX_TV_MAC`); with a Google TV Streamer (`ARVEX_TV_KIND=googletv`) also off, pause and play. "The TV is screen 3" sends alerts there as cards; "keep the TV private" stops that. Steps: [docs/TV.md](docs/TV.md).
- **Lights:** "what scenes do you have?" lists the scenes, and "find the lights" says where each WLED controller is.
- **Air Drums:** "open drum studio" opens the drum page in Chrome or Edge; R records your hits and L loops them.
- **Ports:** "what's using your ports?" names the program holding ARVEX's face, phone or starter port.
- **Stays up:** with `ARVEX_KEEP_RUNNING=1` ARVEX starts with no console window and comes back 2 minutes after a crash, a kill or a reboot.
- **Backup and restore:** the 2am backup locks `.env` and `data\` with your backup password on Google Drive, and `RESTORE-ARVEX.bat` brings ARVEX back on a new laptop. Steps: [docs/RESTORE.md](docs/RESTORE.md).

</details>

<details>
<summary><b>🌐 Browser</b>: "open Upwork in your browser", "stop the browser"</summary>

- **ARVEX's own browser:** "open Upwork in your browser" opens a site from its browser list in a Chrome window of its own, so your mouse, keyboard and front window stay as they were. "Fill this form: title ..., rate ..." fills the fields from what you said after one yes, and leaves passwords, card details, codes and CAPTCHAs for you. Every button asks first, except view-only ones like show more or next page, and "stop the browser" stops it at once. It can work up to three sites at once, each window on its own screen ("what are you working on", "stop the Fiverr one", "use screens three and four for your browser"). Setup: `pip install -r requirements-browser.txt`, then sign in to your sites once in its window.

</details>

<details>
<summary><b>📁 Files & meetings</b>: "move it to Documents", "take notes", "read me my standup notes"</summary>

- **Files and pages:** find files in your allowed folders, open the folder, and read and summarise text, PDF and Word files, or a web page you name. Move, copy and rename a file you just found, or make a new folder, after your spoken yes ("move it to Documents", "rename it tax 2026"); "delete it" sends it to the Recycle Bin and needs "yes, do it". It never overwrites a file, never leaves your allowed folders, keeps a file's extension when renaming, and never gives a file a program's ending like .bat or .exe. `ARVEX_FILE_CHANGES=off` turns these off.
- **Meeting notes:** "take notes" listens to your mic, the PC's sound or both, until you say "stop notes". Then it reads you what was decided and what you took on ("notes local only on" keeps the transcript off Claude). Each meeting is saved on this PC as a Markdown file in `data/meetings/`; ask "read me my standup notes", "what did I say I'd do yesterday?" or "open today's notes". Notes stay until you delete them: "delete my standup notes", "delete old meeting notes" (older than 30 days) or "delete all meeting notes", each only after your "yes, do it". Set `ARVEX_NOTES_KEEP_DAYS` if you want old notes deleted by themselves when ARVEX starts.
- **Meetingport, off by default:** Google Meet picks the "OBS Virtual Camera" and sees your webcam; "ARVEX, cover me" shows ARVEX's face and mutes your browser's mic, "I'm back" (or Ctrl+Alt+M) brings you back, "am I covered?" says which. Setup: install OBS 26+ and start its virtual camera once, `pip install -r requirements-meetingport.txt`, then `ARVEX_MEETINGPORT=true` ([steps](docs/SETUP_WINDOWS.md#meetingport-arvex-covers-you-on-a-video-call-optional)).

</details>

<details>
<summary><b>📱 Phone & iPhone</b>: "Hey Siri, ARVEX", "message me ...", "is my phone connected?"</summary>

- **Your phone and alerts:** "message me ..." sends to your phone (Telegram, or ntfy if Telegram isn't set up), urgent ntfy alerts repeat until you stop them, and ARVEX knows when you're away so alerts go to your phone.
- **iPhone app:** the face on your iPhone with the same sand startup and opening music as the PC (tap once to start it; "Intro on/off" in the toolbars), hands-free "ARVEX", typing, toolbars you open by voice, a Dashboard with the PC's battery, CPU, jobs and watchers and a big **Stop everything** button ("is my phone connected?" answers at the PC), a Start ARVEX button that opens ARVEX on the PC when it's closed, phone alerts (tap "Turn on alerts" in the Home Screen app; "send a test alert to my phone"), and "Hey Siri, ARVEX" (a free Shortcut) to ask anything or have your iPhone text, call, remind, set an alarm, get directions ("navigate home", "directions to the office", driving, walking or transit), turn Do Not Disturb on or off, or open an app (it can open the app but can't tap inside it); texts and calls wait for your yes; "call Sam" or "FaceTime Sam" rings the right person from your ARVEX contacts and asks which Sam if there are two; ask "how do I set up Siri?" for the steps; an "ARVEX context" Shortcut sends today's calendar and your city, so "what's on today?", "when am I free today?" and "where am I?" work without a Google or Microsoft account, and ARVEX says "Stand-up in 10 minutes" before each event ("stop warning me about meetings" turns that off; "forget my phone calendar" drops it). "Open quick actions" puts buttons on the phone (lock the PC, take a screenshot, start a Claude Code task in a project, and more); one that needs your OK asks out loud at the PC ("From your phone: ...") and runs on your yes there, or on the phone with Face ID: say "set up Face ID on my phone" once at the PC, and when ARVEX asks "Shall I go ahead?" the phone shows the exact action, a countdown, **Approve with Face ID** and **Deny** ("yes, do it" questions, blocked actions and anything while voice lock is on stay at the PC). Setup: [docs/IPHONE.md](docs/IPHONE.md).
- **More from Siri:** "Hey Siri, ARVEX, set a timer for 10 minutes" rings on the iPhone itself, and "WhatsApp Sam running late" sends after your yes. An "ARVEX status" Shortcut says whether ARVEX is up, and "Run ARVEX PC action" runs a saved phrase ([shortcuts/README.md](shortcuts/README.md)).
- **Hands-free on the phone:** ask a follow-up straight after the reply without saying "ARVEX" again; "ARVEX, turn off hands-free" switches the phone's mic off.
- **Android:** install the phone app from Chrome on Android; typed phone asks ("text Mum I'm on my way") give an Open Messages, Call or Directions button, and the free HTTP Shortcuts app gives you a voice shortcut. Setup: [docs/ANDROID.md](docs/ANDROID.md).
- **Phone calls, getting ready:** "call Mum" or "ring the Bistro to book a table for three at 7pm" finds the contact and writes a short call script for your yes; you still dial yourself. "Are calls recorded?" says recording is off. "Show the call card" (or O) shows the call on the face.

</details>

<details>
<summary><b>📅 Calendar & briefing</b>: "add dentist to my calendar Friday at 3", "good morning", "brief me", "start a stopwatch"</summary>

- **Calendar:** "put lunch with Sam in my calendar tomorrow at 1", "add dentist to my calendar Friday at 3" (iPhone Shortcut only). ARVEX reads the event back and adds it after your "yes".
- **Morning briefing:** "good morning" or "brief me" gives the weather, what's left on today's calendar, today's reminders and your free time in a few sentences, with no call to Claude.
- **Reminders, timers and alarms:** reminders that survive a restart (one-off or repeating, with snooze), timers with a countdown ring, a stopwatch that counts up on the face ("start a stopwatch", "how long has it been?", "stop the stopwatch", or the S key), and wake-up alarms. "Tell me when the download finishes" (or a job, or a program like Blender) watches it and tells you when it is done. "Tell me when PR 42's checks finish" and "any reviews on my PRs?" do the same for your GitHub pull requests (read-only), and "how's the office?", "what got merged today?" and "anything waiting on me?" give a short spoken report on the AI office. "Pause the office", "resume the office", "is the office paused?", "build ticket 64 next", "queue ticket 932" and "start working" (queues the earning tickets) steer it on our own Gitea (your voice only). "Keep me posted on the office" tells you about merges, verdicts, red checks on main, tickets waiting on you and releases as they happen ("only tell me what needs me" for just the last two kinds).

</details>

<details>
<summary><b>🧩 Brains & cost</b>: "which brains are on?", "how much have you used today?", "Is the backup brain ready?"</summary>

- **Brain sources:** "stop using the API", "use the Max plan", "turn off free models" and "which brains are on?" switch where ARVEX's thinking comes from, and your choice is kept after a restart. The Max plan is off by default. Every Claude reply is counted (numbers only) for a per-source cost breakdown ([docs/design/brain-sources.md](docs/design/brain-sources.md)). Ask "how much have you used today?" for the shares by source, or open the private `/usage` page on the PC. Big work drafts can go through Claude Code on the Max plan, with daily caps so the office keeps its share: `ARVEX_MAX_JOBS_PER_DAY` (10) and `ARVEX_MAX_MINUTES_PER_DAY` (60), counted from the usage ledger so a restart doesn't reset them. "How much Max plan is left today?" says the work jobs and minutes left. When a cap is reached, or Max is off or signed out, the draft uses the API instead.
- **Backup brain:** when Claude is over this month's budget, down or out of credit, a free backup answers instead (Ollama on your PC). "Is the backup brain ready?" checks it. "Let the free brain use tools" lets it check the weather, use your lists and change its face, voice or sleep too. Setup: [docs/LOCAL_BRAIN.md](docs/LOCAL_BRAIN.md).
- **Local brain memory:** with Ollama as the backup brain, ARVEX keeps the model loaded for 60 minutes after each use (`ARVEX_LOCAL_KEEP_ALIVE`, e.g. `2h` or `-1` for always), and loads it at start-up when local first is on. "Free the GPU" or "unload the local brain" gives its memory back now; "load the local brain" gets it ready. Steps: [docs/LOCAL_BRAIN.md](docs/LOCAL_BRAIN.md).
- **Claude spending:** "how much have I spent on Claude this month?" says what the Claude API has cost. Set `ARVEX_CLAUDE_MONTHLY_CAP_USD` (e.g. 20) for a monthly cap: ARVEX warns at 80%, and at the cap stops using Claude for chat until the 1st (other features still run and count).
- **Local first:** "use local first" makes the brain on your PC answer first, and "stop using local first" goes back; kept after a restart. "Which local models do you have?", "download qwen 2.5 7b" and "remove qwen 2.5 7b" (asks first) manage its models by voice.
- **Offline:** "can you work offline?" says which of the brain, hearing and voice are ready on this PC. With the backup brain, the downloaded speech model and the offline voice, ARVEX keeps listening, thinking and talking with the internet down. What works and how to check it: [docs/OFFLINE.md](docs/OFFLINE.md).

</details>

<details>
<summary><b>🏢 Office</b>: "start the autopilot", "what's waiting for my OK?", "start fresh with Claude Code in ARVEX"</summary>

- **Claude Code jobs:** "ask Claude Code to fix the failing test in ARVEX" starts Claude Code in one of your listed projects after your yes, keeps talking, and says a short summary when it ends. The next task in that project carries on the same Claude Code conversation ("also make it the default"); "start fresh with Claude Code in ARVEX" begins a new one. "Cancel the Claude Code job" stops it.
- **Claude Code watcher:** ARVEX tells you when a Claude Code job finishes or needs your answer; "stop telling me about Claude Code" turns it off (docs/CLAUDE_CODE_HOOKS.md).
- **Autopilot:** "start the autopilot" runs a schedule of background jobs (hourly, daily or a few days a week) one at a time while ARVEX keeps talking to you; "stop the autopilot", "is the autopilot on?" and "what's the autopilot doing?" switch and check it. Off by default. A missed slot runs once after the PC was off, and a job that fails three times in a row is paused with one note. Set `ARVEX_AUTOPILOT=1` to turn it on at start-up, on one PC only. While it is on, the PC stays awake (the screens can still turn off), and `scripts\install-autostart.bat` starts ARVEX each time you sign in. With it on, the always-on starter (`scripts\install-starter.bat`) opens ARVEX again if it crashes: after 2 minutes gone, at most once every 10 minutes and 3 times a day, then one push. Quitting ARVEX yourself or shutting Windows down never triggers a restart. Its jobs save drafts only, never send or upload: hourly buyer reply drafts, a daily Gumroad sales sync, a read-only niche scan each morning at 8 (saved in `data/autopilot/niche-scans/`; "what did the niche scan find?" reads out the top niche), and a finished Short three days a week (idea, script, voiceover, video), which waits for your OK as "upload the new Short". "Run the email check now", "run the niche scan" or "make a Short now" runs one right away. "What did the autopilot do today?" sums up the day's runs in one line. Anything it would send, publish or upload waits for your OK: "what's waiting for my OK?", then "yes, send it" (or "yes, upload it" for a Short), "not now" or "drop it". It reminds you every 5 minutes until you answer (spoken at the PC, ntfy when away, never in quiet hours); any answer stops the reminders until something new arrives. Items expire after 7 days. Money and ID steps are always yours to do by hand. Each morning at 7 it plans the day: "what's the autopilot plan?", "skip the Short today", "make two Shorts today"; with more than 5 OKs waiting it makes nothing new until you catch up. The gig check comes later (#857).
- **Tickets and PRs by voice:** "create a ticket: captions flicker" (or "file a bug that the lights flicker") reads the title back and files it after your yes (your voice only). "What is ticket 1702?" says where one ticket stands and whether its PR's checks are green. "Open PRs" and "pending tickets" read what is waiting. "How's the office?" says how many tickets are building and how many wait for a runner.
- **ARVEX HQ:** "open the office" (or "open HQ") opens the office app in your personal Chrome profile, and "show live", "show work", "show jobs" or "show HQ usage" open it on that tab. The USAGE tab shows the week's Claude plan use against today's line, with a green, amber or red light. Every other tab opens by voice too ("open HQ inbox", "open HQ gallery", "open HQ drums"); GALLERY hangs your photos in a 3D room in the browser and uploads nothing.
- **Laptops and office health:** "is the laptop ready?" says whether a laptop's Remote Control session answers ("stop keeping the laptop warm" switches that), and "did the office come back?" checks the office after a reboot.
- **Office alarm:** a small script on your PC checks the office every 5 minutes and every hour, and pushes your phone when it stops, a runner or the merge helper goes quiet, a workflow is off or a release is a day late. It also tops up the ticket queue, at most 3 tickets a run and 6 an hour; "stop topping up the queue" and "start topping up the queue" switch that (asks first). "Turn off office alerts" silences all but Gitea down and DILSHAN down.
- **How it works:** "how does the wake word work?" or "explain barge-in" gets a short plain explanation that names the file, and "go deeper" adds the main parts. It reads only ARVEX's own code, offline.
- **All your reports:** "open all reports" opens the office live page, office usage, bug tracker, earnings and the repo, each in its own tab; add "on screen 2" to put them in one Chrome window on that screen.

</details>

<details>
<summary><b>💰 Earning</b>: "give me Short ideas", "write a Short about ...", "How's the long video going?"</summary>

- **YouTube:** say "make Nova's long video about ..." and ARVEX builds a 5 to 8 minute draft locally (script, Edge voice, animated scenes, Nova in the corner, captions, chapters) and pings your phone. "How's the long video going?", "read me the chapters" and "review the long video" (four questions, including "did you test every tool yourself?") steer it. Nothing is uploaded.
- **YouTube Shorts ideas:** "give me Short ideas" reads out five new ideas for your niche; "what should Byte make next?" or "next video ideas" bases them on this week's best and worst Shorts (titles only go to Claude); "use idea two" picks one and "skip idea four" drops it for good.
- **YouTube Shorts:** "write a Short about ..." drafts a 30 to 50 second script with a shot list and sources, "make it shorter" tightens it, "read me the script" reads it back. "Which styles do we have?" and "use template T3" (or "... in the slam-word style") write it to a template from the style library, with captions to match. "Write a dialogue Short about phishing with Byte" writes a two-voice dialogue (Byte against a Hacker, or Revo against a Customer) with a stock Edge voice and a caption colour for each speaker. Every script keeps the channel rules: our own characters, no real accounts, no money promises. "Make the voiceover" records it in ARVEX's own voice (Edge if that is slow), loudness-matched for YouTube, with word timings for captions (`voice.wav`, `words.json`). Saved in `data/youtube/shorts/`.
- **More Shorts styles:** "use the top five style" (T4) writes a ranked countdown of 5 to 7 invented items; "use template five" (T5) draws a stick-figure explainer; "use the stopwatch style" (T7) makes a split screen with a running stopwatch and a "STEP k/N" counter. "Make stickman the default for Byte" gives a channel its own usual style. Nothing goes live without your own Publish press.
- **Weekly free Shorts:** with `ARVEX_WEEKLY_SHORTS=1` and the autopilot on, each Monday at 7 AM ARVEX makes two Shorts each for Nova, Byte and Revo from the free templates, each with a joke and one sourced tip. They wait for your OK. "Make this week's Shorts" starts it; "what Shorts are ready?" says where each stands.
- **Sunday Short:** every Sunday at 9 AM ARVEX cuts one 30 to 60 second tip from the week's long Nova video into a vertical Short. "Cut a Short from this week's Nova video" does it now; "turn the Sunday Short off" or "on" switches it. It waits for your OK and never goes public before the long video.
- **Short visuals:** "make the visuals for this Short" makes a clip per script line (title card, the face, free Pexels stock with credits); "record line 2" records the screen (no sound, 60 s at most, private text hidden or the clip is deleted). "Use stock for line 3" changes a line.
- **Short edit:** "put the Short together" joins the clips, the voiceover and captions into one 1080x1920 `short.mp4` (up to 60 seconds), each clip under its spoken line, with the captions burned in and saved as `captions.srt` for the upload.
- **Short review:** "review the Short" puts the checklist on the face, says what ARVEX's own checks found, then asks your questions one by one; only a clear yes to each, and to "Approve it for upload?", approves it (with the voice lock on, only your voice can start it). "Read me the credits" names the Pexels creators, and "is the Short approved?" answers yes, no or "it changed since".
- **Flow clips:** after you approve a Short's storyboard, "make the clips for the storyboard" makes one 8 second Veo clip per shot in Google Flow, in ARVEX's own Chrome on your signed-in account, each starting from the last frame of the one before. ARVEX reads the plan and your credits back and waits for "go ahead"; it never spends more than today's free credits (at most 50), never buys any, and stops on a payment dialog, sign-in or human check. Clips, a credit ledger and a report land in the Short's folder. "Stop the clips", "how are the clips going" and "how many Flow credits are left" steer it.
- **AI character channel:** with `ARVEX_CHARACTER_CHANNEL=1` and the autopilot on, ARVEX makes Byte the cyber owl's videos every Saturday at 9 AM (4 a week, 3 to 5 with `ARVEX_CHARACTER_VIDEOS_PER_WEEK`): script, Byte's own edge-tts voice, your pose drawings from `data/earning/ai-character/poses`, burnt-in captions and a post pack for YouTube, Instagram and TikTok with the AI-label steps. Every video waits in the OK queue; "yes, publish it" at the PC opens it and you post it yourself. ARVEX never uploads, posts or signs in. "Make this week's character videos", "change the character's voice", "turn the character channel on / off" and "is the character channel on?" steer it.
- **YouTube sign-in:** "connect YouTube" signs in once in your browser (read your channel's numbers and comments, post the comment replies you say yes to, and upload a Short you approved, always as private with a publish time; kept in Windows Credential Manager; signed in before 28 Oct 2026? say it once more for the reply and upload permissions), "is YouTube connected?" answers yes or no, "disconnect YouTube" removes it. Setup: [docs/YOUTUBE_SETUP.md](docs/YOUTUBE_SETUP.md).
- **YouTube upload:** "upload the Short" puts the oldest approved Short on YouTube as private, with a publish time and the AI label ticked, after your yes. A Short for Nova or Byte goes public at its channel's slot (11 AM and 12 PM, Melbourne time, one per channel per day), Revo alternates slots A and B, and other Shorts keep one a day at `ARVEX_YOUTUBE_PUBLISH_TIME`. "Move Nova to one pm" changes a slot. Uploads run in the background, and a stopped upload is finished instead of being sent twice. They work only at the PC and only in your voice, never from the phone or for a guest voice. "What's ready to upload?" lists what is waiting. When autopilot offers a new Short, say "yes, upload it". Setup: [docs/YOUTUBE_SETUP.md](docs/YOUTUBE_SETUP.md).
- **YouTube upload check:** "did today's uploads go live okay?" or "check my uploads" reads every Short that went public in the last two days against what you approved, and names the Short that needs you and why. An hourly check does the same and sends one phone push per Short with a problem, and nothing when all is well. It only reads from YouTube and changes nothing there.
- **YouTube numbers:** "how's the channel doing?", "which Short did best?" and "make the YouTube report" give the week's views, subscribers and Partner Program progress (needs YouTube connected).
- **YouTube comments:** "any new comments?" sorts new comments into questions, kind words and spam or rude, then reads its draft replies five at a time ("read the rest", "skip reply 3"). "Send those replies" posts only the drafts you have heard, after a spoken yes; spam and rude comments are set aside, never read out or answered.
- **Channel round-up:** "how are my channels doing?" or "how is Byte doing?" gives a short spoken round-up per channel: views and new subscribers over the last 7 days, the best Short and what waits on you. One YouTube sign-in covers one channel, so the others say "not connected yet".
- **Platforms:** "any news on my platforms?", "check Redbubble", "check my platforms now", "stop checking Legiit" / "start checking Legiit". The autopilot's daily 7:15 AM check counts message and sale notification mail from Freelancer.com, Legiit, Payhip, TeePublic and Redbubble and drafts replies for your OK (`ARVEX_PLATFORM_CHECKS` picks the platforms). Turn on each site's email notifications to the Earning mailbox first.
- **Shop products:** "make the budget planner" builds an Excel workbook with working formulas and a chart, "make the AI assistant guide" builds a Word guide, and "add a savings tab" extends the planner. Each is checked before you see it. "Write the listing" drafts a ready-to-paste Gumroad listing and three cover images, "show me the cover" puts them on a side screen (or G), and "read me the listing" reads the title. You publish it yourself; ARVEX never changes anything on Gumroad or Payhip. "Any sales today?", "best-selling product?" and "how are sales?" read your Gumroad sales (read-only token) and your imported Payhip export ("import my Payhip sales") and say what you keep after fees, and "draft replies to buyers" saves reply drafts for you to check and send.
- **Shop sales and earnings:** "how much did Apify make this month?" reads the Apify Analytics export you save in `data\earning\apify\`; with `LEANPUB_API_KEY` and `LEANPUB_BOOK_SLUG`, "any sales today?" counts Leanpub beside Gumroad; "import my Payhip sales" adds a Payhip export. Read-only, and no buyer names or emails are kept.
- **Shop check:** every morning at 7:30 the autopilot counts new sales and messages on Apify, Leanpub, Gumroad and PeoplePerHour from their mail and drafts a reply for your OK. "How are the new shops doing?", "run the shop check now" and "any PeoplePerHour messages?" ask it by voice. Nothing is sent.
- **Freelance:** "what services do we offer?" reads the services and starting prices, DevOps and cloud work first (CI/CD pipelines, Docker and cloud deploys, MLOps, AI coding-agent setup), then AI chatbots and small scripts. The autopilot's hourly gig check scores new Upwork, Fiverr and Freelancer alert emails out of 100 against those services, your rate and the never-take list; "any new gigs?" reads the best ones, and "check this gig: ..." or "check the gig I copied" scores one on the spot. ARVEX never applies or messages anyone. Plan: [docs/design/freelance-worker.md](docs/design/freelance-worker.md).
- **Freelancer bids and Legiit:** "draft a Freelancer bid for the top gig" puts a fixed-price bid on your clipboard (at most 5 a day; you press Submit). "Which Legiit service is next?" and "Legiit service C is live" step through the Legiit kit, one service a day. ARVEX never signs in to Legiit.
- **Cross-posting Shorts:** "what needs cross-posting?" lists Shorts that went live in the last 14 days with a Reel/TikTok pack still to post; "Nova's Short is on TikTok" ticks one off. You post them; ARVEX gets them ready.
- **Publish check:** "did everything I published go live okay?" or "check my listings" compares each published item's public page with what you approved.
- **Guide comments:** with a channel's guide link set, "any guide requests?" reads viewers who commented GUIDE, and "send those replies" sends the link after your yes.
- **Edit my raw clips:** put your own takes in `data/youtube/raw-inbox/` and say "edit these": ARVEX cuts the silences and "um"s into a captioned Short of up to 60 seconds, on this PC only.
- **Flow credits:** before Flow clips ARVEX says the balance and the cost; "how many credits did the last video use?" gives the real total.

</details>

<details>
<summary><b>🔒 Safety & privacy</b>: "voice lock on", "guest mode on", "who's enrolled?"</summary>

- **Your rules:** ARVEX follows your standing rules from [docs/owner-rules.md](docs/owner-rules.md): times in Melbourne time, asking you only for what it must, bringing windows to the front, reminding you until you answer, never moving money and always saying it's an AI. Private rules go in `data/owner-rules.local.md`.
- **Voice lock:** only your voice can run actions, and only your voice can say yes to them. Say "voice lock on", "voice lock for everything" or "voice lock off". Needs a saved voiceprint.
- **Guest mode:** with voice lock on, a voice that isn't yours gets simple, child-safe answers with nothing personal and no actions. Say "guest mode off" or "guest mode on". Family members can be enrolled too (`--enroll-voice amma.wav --profile amma`): "make amma family" gives them a few more harmless things (volume, play and pause, open a site), and "who's enrolled?" lists everyone.

</details>

Coming next, such as reading your email, is in [docs/ROADMAP.md](docs/ROADMAP.md).

## How it works

```
mic -> voice detection -> wake word ("ARVEX") or hotkey
    -> speech to text (faster-whisper, on your PC)
    -> Claude (streams the reply, remembers the conversation)
    -> Edge neural TTS (en-GB-RyanNeural), sentence by sentence
    -> the face in your browser plays the voice and lip-syncs
```

| State | What the face does |
| --- | --- |
| Idle | Dim blue head-and-shoulders outline, slow waves, a ripple every few seconds |
| Listening | Bright blue, "Go ahead", lines and ripples follow your voice |
| Thinking | Amber, lines flow fast, rings spin faster |
| Speaking | Blue, the core in the face swells and the lines ripple with ARVEX's voice |

Audio stays on your PC until the wake word or hotkey: speech recognition runs locally, and only the transcribed text goes to Claude. If you set an online backup brain (`ARVEX_BACKUP_BRAIN_URL`, such as a free Groq tier) it gets only the question you just asked, never earlier turns, memory or notes, unless you set `ARVEX_PRIVATE_TO_FREE_CLOUD=true`. A backup brain on your PC (Ollama) keeps everything on the PC.

## Quick start (Windows)

In Command Prompt or PowerShell:

```bat
git clone https://github.com/arvex-arvian/ARVEX.git
cd ARVEX
scripts\setup.bat
notepad .env
.venv\Scripts\python -m arvex --check
scripts\run.bat
```

`setup.bat` installs everything. On a first setup it asks one question: Claude, the free local brain, or both (press Enter for the suggested one; `powershell -File scripts\setup.ps1 -ChooseBrain` asks again). In Notepad, paste your `ANTHROPIC_API_KEY` and save. `--check` tests the key, voice and microphone, and `run.bat` starts ARVEX. No Claude key? ARVEX also starts with only a backup brain set (`ARVEX_BACKUP_BRAIN_URL` and `ARVEX_BACKUP_BRAIN_MODEL`): it answers without tools, and the built-in commands still work. For a free backup brain on your PC, double-click `scripts\setup-local-brain.bat` (installs Ollama and a small model, about 2 GB).

Using Mouse Without Borders between two PCs? Run `powershell -File scripts\install-mwb.ps1` once on each PC: it adds two sign-in tasks that start it and restart PowerToys once if the link is down. Then ask "is the mouse linked?".

Or use the one-click installer, `ARVEX-Setup-<version>.exe` (built with `python scripts\build_installer.py`). For a PC with no internet, `ARVEX-Offline-Setup-<version>.exe` (`--offline`) brings the local brain, speech-to-text and voice inside, about 4 GB. Full guide with troubleshooting: [docs/SETUP_WINDOWS.md](docs/SETUP_WINDOWS.md). Teach ARVEX your voice (and your family's): [docs/VOICE_SETUP.md](docs/VOICE_SETUP.md). The face on your TV: [docs/TV.md](docs/TV.md). ARVEX on your iPhone: [docs/IPHONE.md](docs/IPHONE.md). ARVEX on Android: [docs/ANDROID.md](docs/ANDROID.md).

Or download a tested version from [Releases](https://github.com/arvex-arvian/ARVEX/releases); what changed is in [CHANGELOG.md](CHANGELOG.md), and [docs/TESTING.md](docs/TESTING.md) is the checklist to try it on your PC.

## Controls

- **Talk:** say "ARVEX", press Ctrl+Alt+A, click the face or press Space
- **Follow-up:** keep talking within a few seconds of the answer
- **Type:** Enter. **Stop:** Esc. **Clear the conversation:** C. **Change face:** V. **Full screen:** F. **Next theme:** E. **TV or desk layout:** D. **Window trails:** W. **Ignored voices:** I. **Call card:** O
- **Remember:** say "ARVEX, remember that ..." and "forget that". More phrases: [docs/VOICE_COMMANDS.md](docs/VOICE_COMMANDS.md)

## Options

All settings live in `.env` (see [.env.example](.env.example)): model, voice, wake word, hotkey, microphone, speech model and more.

```
python -m arvex --check       test everything and exit
python -m arvex --list-mics   list microphones
python -m arvex --no-mic      typing only
python -m arvex --no-wake     hotkey and click only
python -m arvex --windowed    face in a window
python -m arvex --demo        the face only, no API key needed (scripts\demo.bat)
python -m arvex --debug       verbose logs
```

Preview the face without the backend: open `web/index.html` through the server and add `?demo` (cycles states) or `?state=thinking`.

## Development

```bash
pip install --require-hashes -r requirements-dev.lock
ruff check .
python -m pytest
```

`requirements.txt` and `requirements-dev.txt` say what ARVEX wants; `requirements.lock` and `requirements-dev.lock` pin every
package (and what it pulls in) to one exact version with hashes, so your PC, CI and the security scan install the same
thing. After changing a `requirements*.txt` file, run `python scripts/lock_requirements.py` and commit the `.lock` files
(`--check` says whether they are up to date).

Tests never need a microphone, speakers or a real API key.

| Path | What it is |
| --- | --- |
| `arvex/` | Python backend: loop, audio, wake word, speech, Claude, server |
| `web/` | The holographic face |
| `tests/` | Tests |
| `scripts/` | Windows setup and run scripts |
| `docs/` | Setup guide and AI team docs |

AI team: see [docs/agents.md](docs/agents.md).

## Licence

Copyright © 2026 Dilshan. All rights reserved. The code is public to view only: you may not copy, use, change or share it without written permission. See [LICENSE](LICENSE) and [COPYRIGHT.md](COPYRIGHT.md).

To report a security problem privately, see [SECURITY.md](SECURITY.md).

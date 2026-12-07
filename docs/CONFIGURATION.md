# Configuration

ARVEX reads settings from environment variables, and from `.env` in the repo folder (copy `.env.example`). A non-empty variable set in the real environment wins over `.env` (an empty one is filled from `.env`). An invalid value, such as text where a number is expected, stops ARVEX at start-up with a message naming the setting. Restart ARVEX after changing a setting.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | (required) | Your key from console.anthropic.com |
| `ARVEX_MODEL` | `claude-sonnet-5-5` | Claude model. Sonnet answers fastest; `claude-opus-5-5` thinks harder but replies more slowly and uses more credit |
| `ARVEX_EFFORT` | `low` | `low`, `medium`, `high`, `xhigh`, `max`. Higher thinks harder but answers more slowly. An empty value means `low` |
| `ARVEX_LANGUAGE` | `en` | `en`, `si` or `auto`: the language ARVEX starts in (#67). A choice said by voice ("speak Sinhala") is saved in `data\language.json` and beats this. Any other value means `en`, with a warning in the log. Only the setting exists so far; ARVEX still hears and speaks English |
| `ARVEX_USER_NAME` | `Dilshan` | Who ARVEX is talking to |
| `ARVEX_MAX_HISTORY_TURNS` | `40` | Exchanges remembered in the current session |
| `ARVEX_MEMORY_ENABLED` | `true` | Remember facts you ask it to keep, between sessions. `false` turns memory off |
| `ARVEX_DB_PATH` | (blank) | Where memory is kept. Blank means `data\arvex.db` in the ARVEX folder |
| `ARVEX_MEMORY_BUDGET_CHARS` | `600` | Most characters of remembered facts sent to Claude with each question (0 to 2000) |
| `ARVEX_MEMORY_EMBED_MODEL` | (empty, off) | An embedding model in this PC's Ollama, such as `nomic-embed-text`: memory then also finds a fact by what it means ("what's my wife's name?" finds "Priya is married to me"), all on this PC. ARVEX never downloads it: run `ollama pull <model>` yourself. Any trouble or a slow answer falls back to matching words |
| `ARVEX_MEMORY_EMBED_URL` | `http://127.0.0.1:11434` | Where that Ollama answers. This PC only: `http://` with `127.0.0.1`, `localhost` or `[::1]`, never through a proxy |
| `ARVEX_SUMMARIES_ENABLED` | `true` | Short notes of past chats, so ARVEX can pick up where you left off. `false` writes and reads no notes. Say "stop keeping notes of our chats" or "forget our past conversations" by voice |
| `ARVEX_SUMMARY_BUDGET_CHARS` | `500` | Most characters of those notes sent to Claude with each question (0 to 2000) |
| `ARVEX_SUMMARY_IDLE_MINUTES` | `30` | Minutes of quiet after which a chat counts as over and is noted (1 to 1440) |
| `ARVEX_SUMMARY_MODEL` | `claude-haiku-5-5` | Claude model that writes the notes. A small, cheap model is enough |
| `ARVEX_DAILY_LOG_DAYS` | `90` | Days the daily log keeps each chat before deleting it (1 to 3650). The log itself is off until you say "start keeping a daily log" and answer yes; there is no setting that turns it on |
| `ARVEX_COMMAND_ROUTER` | `on` | Understands loose wordings of commands (#926): "kill the monitors" turns the screens off like "turn off all screens". A local fuzzy match runs first (a few ms, nothing leaves the PC). Only when it's unsure and the words look like a short command (not a question), `ARVEX_ROUTER_MODEL` gets the words plus the command names and descriptions, never history or memory, with a 0.4 s cap; on a timeout, an error or a weak guess the words go to Claude as usual. Commands still ask and voice lock still applies as for the exact phrase. `off` turns both passes off. "Stop guessing commands" / "guess my commands again" turns only the Claude guess off or on and is remembered in `data/command_router.json` (delete it to go back to on). The log keeps the command name, pass, confidence and time, never your words |
| `ARVEX_ROUTER_MODEL` | `claude-haiku-5-5` | Claude model for the command router's guess. About $0.0001 a guess (about 700 tokens in, 40 out), counted toward `ARVEX_CLAUDE_MONTHLY_CAP_USD`; skipped once the cap is reached |
| `ARVEX_CALL_SCRIPT_MODEL` | `claude-sonnet-5-5` | Claude model that writes the short script read back before a phone call. Gets the name, goal and limits, never the number. Counts toward `ARVEX_CLAUDE_MONTHLY_CAP_USD` |
| `ARVEX_VOICE_DIR` | `data\voice` | Where your voiceprint is kept (and ARVEX's own, under `arvex\`). Git-ignored, never leaves this PC |
| `ARVEX_MAX_TOOL_CALLS` | `8` | Most tool uses in one answer (0 to 20) |
| `ARVEX_TOOLS_ENABLED` | unset | Which tools ARVEX may use. Unset means all; a comma list (for example `get_weather,set_timer`) means only those; empty means none. See [abilities.md](abilities.md) |
| `ARVEX_PERMISSIONS_FILE` | `permissions.toml` | Optional file in the ARVEX folder that raises a tool's tier (copy `permissions.toml.example`). A missing file is fine |
| `ARVEX_TOOL_FILLER_DELAY` | `0.5` | Seconds a tool may run before ARVEX says "One moment." Never said over a confirmation question. `1.0` was the old default |
| `ARVEX_TOOL_SET` | `core` | `core` sends the everyday tools (controls, memory, weather, the screen and camera, timers, reminders, apps, the PC, the clipboard) in full and names the rest in one `more_tools` lookup that loads them for that turn only, so Claude reads a smaller prompt before its first word. Clear chat turns (only a greeting or thanks) are one call with no tools. `all` sends every tool in full on every turn and turns the chat-turn shortcut off, as before #1962 |
| `ARVEX_VOICE` | `en-GB-RyanNeural` | Any Edge neural voice |
| `ARVEX_VOICE_RATE` | `+0%` | Speaking speed, e.g. `+10%` or `-5%` |
| `ARVEX_VOICE_PITCH` | `-2Hz` | Voice pitch, e.g. `-4Hz` for deeper |
| `ARVEX_TTS` | `local` | `local`: ARVEX's own voice on this PC, no internet needed, so it never changes in the middle of a talk. `auto`: the Edge voice, and the voice on this PC when Edge fails (after two failures in a row it stays on it for 5 minutes). `edge`: Edge only |
| `ARVEX_SINHALA_VOICE` | `si-LK-SameeraNeural` | The Edge voice for every sentence written mostly in Sinhala script (Sameera is the free Sri Lankan male voice; `si-LK-ThiliniNeural` is the female one). Each sentence picks its voice, so English stays on the voice above. Kokoro and your own voice can't speak Sinhala, so Sinhala never goes to them: if Edge can't be reached, ARVEX says once in English that it can't reach its Sinhala voice and the text stays on the face. `off` never sends Sinhala to Edge. **With `ARVEX_TTS=local` (the default) the Sinhala voice is off too**, because nothing is sent to Edge then; set `ARVEX_TTS=auto` to hear Sinhala |
| `ARVEX_VOICE_PRESET` | `deep` | ARVEX's voice on this PC: `deep`, `michael`, `clear`, `duo` or `heavy` (the five Dilshan picked from samples, see below). `none` uses the plain `ARVEX_LOCAL_VOICE`. Say "change voice" to switch; the choice is saved and beats this setting, except `none`. If the voice files aren't downloaded yet, ARVEX uses Edge until they are |
| `ARVEX_KEEP_RUNNING` | off | `1`: the starter keeps ARVEX up. It starts ARVEX with no console window, and opens it again 2 minutes after a closed window, a kill, a crash or a reboot (at most 3 times a day, pushed each time). A stop by voice ("shut down") stays stopped, even across a reboot; so does stopping the autopilot by voice, which pauses this too. A Windows shutdown stays stopped until the PC starts again. There is no console to press Ctrl+C in, and ending ARVEX in Task Manager just restarts it. To really stop it: say "shut down", or set `ARVEX_KEEP_RUNNING=0` and end the starter. With this on, remove the sign-in autostart shortcut (`install-autostart.bat`) so two copies don't start. A restart held back by the 10-minute gap is pushed with its time. Hidden mode changes only the window: the wake word and the microphone still run only on this PC (#2220) |
| `ARVEX_WHISPER_THREADS` | `8`, or the core count if lower | CPU threads for speech to text. Meeting notes use 2 only when they have their own model. On the office PC, 6 s of speech took 2 s with 8 and 3 to 4 s with 4. `0`: the library default |
| `ARVEX_WATCH_FEED` | on | ARVEX keeps the HQ WATCH feed (`scripts/bug_watch_feed.py`) running: it starts it with ARVEX and again whenever its file is over 3 minutes old. A feed that still runs but stopped writing is stopped first, so there is only ever one; its errors go to `logs/watch_feed.log`. Only where the feed's folder exists (the office PC). What it publishes: this PC's health, spend and log problems go into that folder, which is served on the tailnet, and it reads YouTube's public channel feeds about once an hour. It gets no secrets. `0` turns it off (a feed already running keeps going until you end it or restart the PC) |
| `ARVEX_WATCH_FEED_OUT` | `C:\gitea\www\office\bugs\events.json` | Where the feed writes |
| `ARVEX_WATCH_PUSH_URL` | blank | PRIVATE (#1905): the office server's tailnet `https://…ts.net/hq/api/feed/private`. When set and the office folder is missing, ARVEX starts the feed as host `private` (writes `data/watch/events.json`) and each round pushes an allowlisted copy there. Addresses off the tailnet are refused. Blank: off |
| `ARVEX_WATCH_HOST` | auto | `dilshan` or `private`; blank: `dilshan` where the office folder exists, else `private` |
| `OFFICE_TAILSCALE_LOGIN` | blank | Office server only: the Tailscale login whose pushes `hq_feed_ingest.py` accepts. Blank refuses all |
| `ARVEX_TTS_ENGINE` | `edge` | `edge`: the voices above only. `clone`: your own voice first (see "Speak in your own voice" below) |
| `ARVEX_VOICE_CHECK_MINUTES` | `60` | How often ARVEX tests its voices, a minute after each start and then on this timer. It makes one short sentence with each voice, plays nothing, and tells you if a voice is gone. `0` turns it off |
| `ARVEX_CLONE_BASE_VOICE` | `bm_lewis` | The Kokoro voice your own voice is made from. `am_onyx` and `am_michael` also work |
| `ARVEX_CLONE_MODEL_DIR` | `models/openvoice` | Where `scripts\setup-own-voice.bat` puts the OpenVoice converter |
| `ARVEX_VOICE_DATA_DIR` | `data\voice` | Where your recording (a `.wav`) lives. Git-ignored, never uploaded |
| `ARVEX_LOCAL_VOICE` | `bm_george` | Backup voice (Kokoro). British male: `bm_george` or `bm_lewis` |
| `ARVEX_VOICE_LOCK` | `off` | `off`: nobody is checked. `actions`: anyone can chat and use safe tools; tools that need a yes run only for your voice (or a hotkey/typed turn at this PC). `all`: every tool, even the safe ones, needs your voice. Needs a voiceprint (`python -m arvex --enroll-voice <wav>`) and `pip install torch speechbrain`; without them the lock refuses locked things and says it can't check voices. A typo counts as `actions`. "Voice lock on / for everything / off" by voice lasts until restart; turning it down needs your voice |
| `ARVEX_GUEST_MODE` | `on` | `on`/`off`. With voice lock on, a voice that isn't yours (a clear `no_match`) gets a simple, child-safe helper: no memory, notes, earlier chats or actions, and only the weather, timers, a coin and "about ARVEX" tools. An unknown voice (no voiceprint, too short, can't check), the hotkey and typed text keep working as before. "Guest mode on / off" by voice lasts until restart; turning it off needs your voice |
| `ARVEX_VOICE_LOCK_THRESHOLD` | `0.55` | How alike a voice must be to your voiceprint (cosine, -1 to 1). Higher is stricter. Voices are checked on this PC only and scores are never sent to Claude |
| `ARVEX_LOCAL_VOICE_DIR` | `models\kokoro` | Where `--download-voice` puts the voice files: the small model and voices (about 120 MB), then the full-quality model (about 325 MB) that makes the deep presets clearer. Without the full model the small one is used |
| `ARVEX_WAKE_WORD` | `arvex` | Wake word. Mishearings are built in only for "arvex" |
| `ARVEX_WAKE_ENABLED` | `true` | `false` to use only the hotkey, click or Space |
| `ARVEX_STOP_HOTKEY` | `ctrl+alt+esc` | Kill switch: cancels running jobs and pauses tools until you say "resume" |
| `ARVEX_HOTKEY` | `ctrl+alt+a` | Global push-to-talk key, for example `ctrl+shift+space`. An empty value means the default |
| `ARVEX_FOLLOW_UP_SECONDS` | `6` | Listen for a follow-up without the wake word. `0` turns it off |
| `ARVEX_BARGE_IN` | `true` | Start talking while ARVEX speaks to cut it off; saying just "stop" stops it. `false` listens only for "Arvex, stop" (or "Arvex, ...") while it speaks. Say "turn interruptions off" or "on" to switch it |
| `ARVEX_ECHO_CANCEL` | `true` | Echo cancelling: records what the PC plays (Windows loopback, a rolling 3.5 s kept in memory only, never saved or sent) and subtracts it from the mic, so ARVEX hears you over its own voice on laptop speakers. It runs even with interruptions off, because it also helps the wake word over ARVEX's voice or music. If the PC's sound can't be recorded or is lost, ARVEX carries on without it |
| `ARVEX_GLITCHES` | `true` | ARVEX notes its own glitches (warnings, errors, no reply, slow replies, the face or phone dropping) in `data/glitches.jsonl`: times, levels and log line names only, never what you said. The last 7 days, at most 2,000 lines and 300 a day. See them at `/bugs` on this PC, or ask "any glitches today?". `false` stops watching (#921) |
| `ARVEX_ECHO_WINDOW_SECONDS` | `1.5` | ARVEX ignores its own voice coming back from the speakers: anything heard while it talks, or within this many seconds after, that matches the last sentences it said (or, with `torch` and `speechbrain` installed, sounds like its own voice and not like yours) never starts a turn or keeps a follow-up open. `0` turns this off |
| `ARVEX_VOICE_ENROL` | `true` | "Learn my voice" guided enrolment on the face (see `docs/VOICE_COMMANDS.md`). `false` turns it off |
| `ARVEX_ENROL_MIN_SPEECH_RMS` | `0.02` | A clip whose speech is quieter than this (RMS, 0 to 1) is "too quiet". Placeholder until measured |
| `ARVEX_ENROL_MIN_SNR_DB` | `15` | Speech must be this many dB over the room noise, or the clip is "too much background noise" |
| `ARVEX_ENROL_MIN_CLIP_SECONDS` | `1.5` | Seconds of speech a clip needs, or it is "too short" |
| `ARVEX_VOICE_STRONG` / `ARVEX_VOICE_OK` | `0.55` / `0.40` | How well "Hello ARVEX" must match the new voiceprint (cosine, 0 to 1) for Strong and for OK; lower is Weak |
| `ARVEX_SELF_VOICE_THRESHOLD` | `0.6` | How closely a sound must match ARVEX's own voiceprint (0 to 1) to be ignored. ARVEX builds that voiceprint itself from fixed lines in `data/voice/arvex/` and rebuilds it when you change its voice. Lower ignores more |
| `ARVEX_LISTEN_TO` | unset | `enrolled` drops speech from voices that don't match your voiceprint (the TV, visitors): no reply, no face change, and the transcript is never used. `anyone` listens to every voice. Unset means `enrolled` once you have enrolled (`data/voice/dilshan/`), else `anyone`. Needs `torch` and `speechbrain`; without them ARVEX warns once and listens to anyone. The hotkey always counts as you. Say "listen to anyone" or "only listen to me" to switch for this session |
| `ARVEX_VOICE_MATCH_THRESHOLD` | `0.40` | How closely a voice must match an enrolled voiceprint (0 to 1). Raise it to ignore more. Ask "who did you hear?" to see the scores of ignored voices |
| `ARVEX_VOICE_MATCH_THRESHOLD_MEDIA` | `0.55` | The same, used while Windows is playing sound, when the TV is the likeliest stranger. Needs `pycaw`; if ARVEX can't tell, the normal threshold is used |
| `ARVEX_TV_DUCK` | `on` | While the PC is playing sound, waking ARVEX (wake word or hotkey) turns every other app (the film, music) down for the turn and puts it back after, unless you moved that app's slider yourself meanwhile. ARVEX's own voice and the master volume are left alone. Needs `pycaw`; if ARVEX can't tell whether sound is playing, nothing changes. "Stop lowering the sound when I talk" / "lower the sound when I talk" switch it by voice and are remembered, winning over this setting. Saved in `data/tv_duck.json` (app names and levels only), so a crash mid-turn is put right at the next start |
| `ARVEX_TV_DUCK_PERCENT` | `20` | The level (0 to 100) other apps go down to. An app already at or below it is left alone |
| `ARVEX_NOTES` | `1` | Meeting notes sessions ("ARVEX, take notes"). `0` switches them off |
| `ARVEX_NOTES_MAX_MINUTES` | `60` | A notes session ends by itself after this many minutes (1 to 480), or after 10 quiet minutes |
| `ARVEX_NOTES_HOTKEY` | `ctrl+alt+n` | Starts a notes session from idle and stops one. The main hotkey also stops one |
| `ARVEX_WHISPER_MODEL` | `small.en` | `tiny.en` (fastest), `base.en`, `small.en`, `medium.en` (most accurate, slow on CPU). If it can't load (for example it can't download yet), ARVEX uses `base.en` for now, keeps retrying the wanted model in the background, and `--check` warns |
| `ARVEX_WHISPER_BEAM_SIZE` | `5` | `1` is fastest; `5` understands accents better |
| `ARVEX_WHISPER_DEVICE` | `auto` | `auto`, `cpu` or `cuda` |
| `ARVEX_WHISPER_COMPUTE_TYPE` | `int8` | `int8` for CPU; `float16` is faster on an NVIDIA GPU |
| `ARVEX_MISHEAR_LOG` | `on` (since #1065) | On, ARVEX keeps a text-only note (`data/mishears.jsonl`, newest 500) of what ARVEX misheard whenever you correct it, and offers to add a word you corrected twice to `fixups.txt`. These notes are what the accent fine-tune will learn from (#1065 step 2, not built yet). The first time a correction is noted, ARVEX says so once and asks whether to stop; only a clear "yes" turns it off. `off` stops it; an older `.env` copied with `off` keeps it off until you change it or say "start learning from my corrections". Nothing leaves the PC. "Start / stop learning from my corrections" (or "stop learning from me") changes it by voice and is remembered (`data/mishears.json`), winning over this value |
| `ARVEX_STT_MIN_CONFIDENCE` | `0.35` | Below this (0 to 1) ARVEX reads back an action and asks "Did you mean...?" before acting. Plain chat is answered straight away ("I heard: ..."), and after noise ARVEX says "Sorry, I didn't catch that. Say it again?" and listens once more without the wake word (a second noise answer gets "Sorry, I didn't catch that." and ARVEX goes idle). `0` turns the check off for good. "Check with me more/less often" moves it by voice and is remembered |
| `ARVEX_MIC_DEVICE` | (default mic) | Number or name from `--list-mics` |
| `ARVEX_VAD_THRESHOLD` | `2.5` | How much louder than the room speech must be. Raise in noisy rooms |
| `ARVEX_SILENCE_SECONDS` | `0.6` | Pause that ends what you're saying |
| `ARVEX_MAX_UTTERANCE_SECONDS` | `15` | Longest single utterance |
| `ARVEX_HOST` | `127.0.0.1` | Server address. Only `127.0.0.1`, `localhost` and `::1` are accepted, so the face is never reachable from other devices |
| `ARVEX_PORT` | `8765` | Server port |
| `ARVEX_OPEN_BROWSER` | `true` | Open the face automatically |
| `ARVEX_FULLSCREEN` | `true` | Open the face full screen, in ARVEX's own window (no frame, titled "ARVEX" with its icon). Close it with Alt+F4; the side screens close with it |
| `ARVEX_CONSOLE_SCREEN` | `4` | Screen number (as Windows Settings > Display shows it) that the green ARVEX window moves to and fills when you say "Arvex, open console". That screen's side window closes while the console is there and comes back on "hide console". `off` turns the command off. A screen that isn't plugged in leaves the window where it is |
| `ARVEX_CONSOLE_AT_START` | `false` | `true` also moves the console to `ARVEX_CONSOLE_SCREEN` when ARVEX starts, so that screen gets no side window |
| `ARVEX_CITY` | (blank) | Your home city for the weather, for example `Colombo`. Blank means ARVEX asks which city. Weather comes from [Open-Meteo](https://open-meteo.com/) (free, no key, non-commercial use; weather data by Open-Meteo.com). Only the city name is sent, and only after you wake ARVEX |
| `ARVEX_WEB_SEARCH` | `true` | Lets Claude search the web for news and quick facts, at most `ARVEX_WEB_SEARCH_MAX_USES` searches per question. Answers say where they came from. Searches are billed per search on your Anthropic account. `false` turns it off |
| `ARVEX_WEB_SEARCH_MAX_USES` | `3` | Most web searches per question, from 1 to 10 |
| `ARVEX_WEB_FETCH` | `true` | Lets Claude read and summarise one web page you name ("summarise example.com/post"). Page text is treated as untrusted data, and any action Claude proposes after reading a page needs your yes. Pages are capped at about 20,000 tokens. Off when web search is off. `false` turns it off |
| `ARVEX_WEB_FETCH_MAX_USES` | `2` | Most pages read per question, from 1 to 5 |
| `ARVEX_SAVE_SCREENSHOTS` | `false` | `true` keeps the pictures ARVEX takes when you ask "what's on my screen?". `false` writes nothing to disk. "save screenshots" switches it by voice |
| `ARVEX_SCREENSHOT_DIR` | `screenshots` | Folder (inside the ARVEX folder) for saved screenshots |
| `ARVEX_WEBCAM` | `false` | `true` lets ARVEX take one webcam photo when you ask "what am I holding?". While `false` it never opens the camera. The photo goes to Claude for that turn only and is never saved. "turn the camera on/off" switches it until restart |
| `ARVEX_WEBCAM_INDEX` | `0` | Which camera, counting from 0 in the order Windows lists them. If Windows blocks it, check Settings > Privacy > Camera > let desktop apps access your camera |
| `ARVEX_AIR_CONTROL` | `true` | `false` makes "turn air control on" say it is turned off. Air Control is always off at start, whatever this says, and needs the camera on (`ARVEX_WEBCAM` or "turn the camera on") and the one-time setup in [AIR_CONTROL.md](AIR_CONTROL.md) |
| `ARVEX_AIR_CONTROL_MODEL` | `data/models/hand_landmarker.task` | Where the hand model file is. ARVEX never downloads it: you put it there once ([AIR_CONTROL.md](AIR_CONTROL.md)). The camera used is `ARVEX_WEBCAM_INDEX` |
| `ARVEX_WALL_TOUCH` | `false` | `true` lets "calibrate the wall" turn a wall, projected picture or spare screen into a touchscreen while Air Control is on: pinch on its four corners, then pinch on it to click (#1946). The touches land on the screen the face is on, where the corner targets show (#2166). It uses Air Control's camera and never turns the camera on itself. A good calibration is saved in `data\wall_touch.json`, so later "turn wall touch on" uses it straight away; delete the file to forget it |
| `ARVEX_MEETINGPORT` | `false` | `true` starts Meetingport (#1473): an "OBS Virtual Camera" that Google Meet (or any app) can pick. It shows your webcam (720p, 30 fps), or ARVEX's particle face while you say "cover me". Needs OBS 26 or newer and `pip install -r requirements-meetingport.txt` ([setup](SETUP_WINDOWS.md#meetingport-arvex-covers-you-on-a-video-call-optional)). While on, ARVEX holds the webcam all the time (its light stays on, and "what am I holding?" uses the same picture); "turn the meeting camera off" gives it back until you say "on" or restart. No frame is saved, logged or sent anywhere |
| `ARVEX_MEETINGPORT_HOTKEY` | `ctrl+alt+m` | Toggles cover / back without a word, also when ARVEX can't hear you. ARVEX says the same line as for the voice command |
| `ARVEX_MEETINGPORT_APPS` | `chrome.exe,msedge.exe` | The programs whose microphone is muted while ARVEX covers you (`ARVEX_MEETINGPORT_MIC=app`) |
| `ARVEX_MEETINGPORT_MIC` | `app` | `app` mutes only those programs' mic, so ARVEX still hears "I'm back". `endpoint` mutes the mic itself, which also stops ARVEX hearing you (use the hotkey to come back); it is also used when the programs' mic can't be reached. `off` leaves the mic alone. Only what was on gets muted, and only that is unmuted, so a mic you had muted stays muted. Saved in `data/meetingport.json` (program names, process and device ids only), so a crash while covered is put right at the next start |
| `ARVEX_FACE` | `contour` | Face design: `contour` (the reference figure), `lifelike` (a realistic face of glowing particles), `hologram` (a shaded 3D projection with scanlines) or `jarvis` (a wireframe head in HUD rings). Press `V` on the face to try the others; a design that isn't built yet falls back to `contour` |
| `ARVEX_FACE_LAYOUT` | `desk` | How big the face's text is: `desk` for a monitor, or `tv` to read it from the sofa about 3 m from the TV (spoken lines, captions, status, timers and cards about twice the size, no key hints, a coloured ring round the head for each state). Any other value stops ARVEX starting and says what's allowed. `?layout=tv` or `?layout=desk` in the face's address wins over it there. Saying "TV mode", "switch to TV layout", "desk layout" or "normal layout", or pressing `D` on the face, switches it until restart |
| `ARVEX_OPENING_SOUND` | `abyss` | Opening music ARVEX plays when it starts: `abyss`, `collapse` or `off`. Saying "change opening music" switches it, and that spoken choice is saved in `data/opening.json` and wins over this setting |
| `ARVEX_SCREENS` | `all` | `all`: at startup one stream of sand starts on the first screen, sweeps through the others (each one's landscape gathers as it passes) and ends on the face's screen, where the face appears. `single`: just the face. Saying "use all screens" or "single screen" switches it; the spoken choice is saved in `data/screens.json` and wins over this setting |
| `ARVEX_FACE_SCREEN` | `2` | Screen number (as Windows Settings shows it) for the face, or `main`. A missing screen falls back to the main display. `python -m arvex --list-monitors` lists the numbers. Saying "move to screen 3" moves the face and is saved in `data/screens.json`, which wins over this setting |
| `ARVEX_SCREEN_ORDER` | (blank) | The route the sand takes through the other screens before it reaches the face, for example `4,3,1`. Blank = highest number first |
| `ARVEX_SCREEN_NUMBERS` | (blank) | Fixes the screen numbers when Windows' own monitor names don't match Settings > Display: the `--list-monitors` numbers (with this blank) in Settings order, for example `1,3,4,2`. Ignored when it doesn't list exactly the screens plugged in now (say you unplug one), so the numbering never gets scrambled |
| `ARVEX_MONITOR_NAMES` | (blank) | Nicknames for your screens, `number:name` pairs, for example `1:left,2:top,3:main,4:side`. `python -m arvex --list-monitors` shows them next to each screen's place (left, top middle, bottom middle, right). The names also work in voice window moves ("move this to the laptop", "put Spotify on the left screen"). In a move phrase a nickname wins over an app name, so `1:spotify` makes "move this to Spotify" a screen move; pick names you won't say for apps. "Move this to the left/right" without "screen" stays a half snap even with a `left` or `right` nickname. A name spoken the same as an earlier one (`side` after `side-screen`) counts as a repeat. A bad entry (no such screen, a repeated name, no colon) is skipped with a log line. A `tv` nickname, for example `1:left,2:top,3:main,4:side,5:tv`, is the screen "go to the TV" moves the face to, even if the TV is only connected later; "screen 5 is the TV" said once beats it (#82). For a TV joined with Win+K, set Win+K to **Extend**, not Duplicate, so Windows sees it as a screen of its own |
| `ARVEX_TV_SCREEN` | (blank) | The TV's screen number (1 to 9, numbered like `ARVEX_FACE_SCREEN`) for alert cards and job status on the TV (#84). Blank means no TV. Saying "the TV is screen 3" saves it as `"tv"` in `data/screens.json`, which wins over this setting; this setting wins over a `tv` nickname in `ARVEX_MONITOR_NAMES`, and "go to the TV" uses the same screen. Every alert also shows as a card when the face, or a side screen, is on that screen; nothing changes for Telegram, push, ntfy or quiet hours. Alert text is cut to 120 characters, with codes of 6+ digits and token-like words of 20+ characters masked, and only "N new alerts" shows while a guest voice was heard in the last 15 minutes. A TV that isn't connected is skipped with one log line. The screens are read again at most every 30 seconds |
| `ARVEX_WATCH_TIMEOUT_HOURS` | `6` | Hours a watcher ("tell me when the download finishes") waits before ARVEX says it gave up |
| `ARVEX_CLAUDE_HOOK_TOKEN` | (blank) | Shared secret for the Claude Code hook. Blank = ARVEX makes one in `data/claude_hook_token` on first start. Never logged or spoken |
| `ARVEX_WATCH_MAX` | `10` | Most watchers at once; beyond it ARVEX asks you to stop one first |
| `ARVEX_WATCH_DOWNLOADS` | (blank) | Folder "the download" watches (blank = your Downloads folder) |
| `ARVEX_PC_HEALTH_ALERTS` | (blank = off) | `1` turns on the PC health alerts (low battery, nearly full drive, CPU or memory stuck high) at start-up. "Turn on / off PC health alerts" switches them until restart |
| `ARVEX_AUTO_UPDATE` | (blank = on) | `0` stops ARVEX updating itself after 10 idle minutes when it is behind `main`. "Are you up to date?" and "update yourself" work either way. The update only fast-forwards, never touches your untracked or ignored files, and stops with a spoken reason if the copy has changes of its own (`data/update_status.json`, one line per attempt in `data/actions.jsonl`) |
| `ARVEX_COPY` | (blank = the folder the script runs from) | For `scripts/office_alarm.py` only: the ARVEX folder whose commits-behind-`main` count (`behind:N`) the hourly self-check reports and pushes about |
| `ARVEX_AUTOPILOT` | (blank = off) | `1` turns on the autopilot (scheduled background jobs, one at a time) at start-up. "Start / stop the autopilot" switches it until restart. Set it on one PC only, or jobs run twice. Last runs, failure counts and last results are kept in `data/autopilot/state.json`, and each run adds one line (time, job, result) to `data/autopilot/log.jsonl`. Both are plain files you can read or delete. With it on, the starter (`scripts\install-starter.bat`) also opens ARVEX again after a crash (not after you quit or Windows shuts down), at most once every 10 minutes and 3 times a day, then sends one ntfy push; how the last run ended is kept in `data/lifeline.json`. The starter reads this setting when it starts, so restart it (sign out and in) after changing it |
| `ARVEX_AUTOPILOT_SHORTS_PER_WEEK` | `3` | Short scripts the autopilot writes a week, at 9 AM: `3` is Mon, Wed, Fri; `4` is Mon, Tue, Thu, Sat; `5` is Mon to Fri. Below 3 or above 5 is clamped (with a log line); not a number uses 3 |
| `ARVEX_PLATFORM_CHECKS` | (blank = all five) | Which platforms the autopilot's daily platform check (7:15 AM) reads notification mail from: a comma list of `freelancer`, `legiit`, `payhip`, `teepublic`, `redbubble`. `none` turns the check off. Unknown names are ignored with one log line. "Stop checking Legiit" / "start checking Legiit" switch one off or on by voice within this list, kept in `data/autopilot/platforms.json` with today's counts and the mail ids already handled (no amounts, names or mail text) |
| `ARVEX_AUTOPILOT_PLAN_AT` | `07:00` | When the autopilot makes the day's plan (or on its first check after that time). The plan holds back jobs you said to skip today, and the Short, the niche scan and the character videos while more than 5 things wait for your OK. Saved in `data/autopilot/plans/<date>.json`. Not a time uses 07:00 |
| `ARVEX_CHARACTER_CHANNEL` | (blank = off) | `1` lets the autopilot make the AI character's videos (#933, Byte the cyber owl) every Saturday at 9 AM. Needs the autopilot on too. "Turn the character channel on / off" switches it until restart. Each video (script, Byte's own edge-tts voice, line cards with the pose, burnt-in captions, `short.mp4` and a post pack in `pack.md`) is saved in `data/earning/character/byte/<date>-<topic>/`, apart from the YouTube Shorts, and waits in the OK queue. A yes at the PC opens the folder; ARVEX never uploads or posts. The voice and the THREATS BLOCKED counter are in `state.json` there. The character itself (name, voices, poses, source sites, counter start) is in `arvex/youtube/characters/byte.json` |
| `APIFY_TOKEN` | (blank) | Your personal Apify API token (#1073). Not needed for earnings yet: since #1250, "how much did Apify make this month / last month?" and the autopilot's Apify check on the 1st at 9 AM read the Analytics export saved in `data/earning/apify/` (see the setup guide), and nothing sends this token. The last value seen for each month is kept in `data/earning/apify.json` (amounts only). No export: ARVEX says it doesn't have an Apify export yet and the monthly check is skipped quietly |
| `ARVEX_WEEKLY_SHORTS` | (blank = off) | `1` lets the autopilot make 2 free-template Shorts each for Nova, Byte and Revo every Monday at 7 AM (#1113). Each waits for your OK; nothing uploads without it. While on, the Saturday Byte videos make nothing once Byte has its two. |
| `LEANPUB_API_KEY` | (blank) | Your Leanpub API key (Pro author plan), so "any sales today?" counts Leanpub beside Gumroad (#1074). Read-only. Needs `LEANPUB_BOOK_SLUG` too, else Leanpub is skipped quietly. |
| `LEANPUB_BOOK_SLUG` | (blank) | The part of your book's page address after `leanpub.com/`: lower-case letters, digits and hyphens only. |
| `ARVEX_CHARACTER_VIDEOS_PER_WEEK` | `4` | The character's videos in each Saturday batch. Below 3 or above 5 is clamped (with a log line); not a number uses 4. A batch stops starting new videos after 8 minutes; "make this week's character videos" finishes the rest |
| `ARVEX_CHARACTER_POSES` | `data/earning/ai-character/poses` | The folder with your own pose drawings, one PNG per pose: `wave.png`, `point.png`, `think.png`, `shocked.png`, `thumbs-up.png`, `shield-up.png` (a clear background works best). A relative path is from the ARVEX folder. If a pose is missing, ARVEX keeps the script and voice, makes no video, stops that week's batch and says "poses not found" |
| `ARVEX_FREELANCE_RATE` | `45` | Your freelance hourly rate in US$. The gig finder (#857) scores hourly gigs against it: at or above it scores higher, under 60% of it much lower |
| `ARVEX_COMMAND_HOME` | (blank) | Folder that "run the tests in ARVEX" looks the folder name up under; also the default folder. Blank = say a full path |
| `ARVEX_COMMAND_TIMEOUT` | `600` | Seconds before a command ARVEX started is stopped and reported as timed out |
| `ARVEX_PROJECTS` | (blank) | Projects Claude Code jobs may work in, separated by `;`: `ARVEX=C:\code\arvex;C:\code\site` (a bare path is named by its folder). Blank = Claude Code jobs are off. Edit it here only, never by voice. Claude Code uses your own login (run `claude` once, then `/login`); ARVEX's keys are not passed on. Needs the native `claude.exe`, not the `.cmd` shim |
| `ARVEX_SOURCE_API` | `true` | Use the Claude API (live chat). ARVEX keeps it on while no free brain can answer instead. "Stop using the API" / "use the API" switch it, remembered after a restart (#963) |
| `ARVEX_CLAUDE_MONTHLY_CAP_USD` | blank (no cap) | A monthly cap on Claude API spending in US dollars, counted from `data/usage.jsonl` (API calls only; the Max plan and free models cost nothing extra). At 80% ARVEX says so once that month; at the cap live chat (only live chat) stops calling Claude until the 1st and says why, while built-in commands keep working. Other features that use the API, such as chat summaries, Short scripts and autopilot drafts, still run and their cost still counts. "How much have I spent on Claude?" tells you where you are (#223) |
| `ARVEX_BACKUP_BRAIN` | blank (none) | A backup brain on this PC by name: `ollama` (model `qwen2.5:3b` unless `ARVEX_BACKUP_BRAIN_MODEL` says otherwise), `lmstudio` or `llamacpp`. Steps in [LOCAL_BRAIN.md](LOCAL_BRAIN.md) (#168, #169) |
| `ARVEX_BACKUP_BRAIN_URL`, `ARVEX_BACKUP_BRAIN_MODEL`, `ARVEX_BACKUP_BRAIN_KEY` | blank (none) | A backup brain that answers, text only and with no tools, when Claude can't be used: over the monthly cap, Claude down or out of credit (said once an hour; after a failure the backup answers straight away for a minute, or 10 minutes for a refused key or no credit, before Claude is tried again, #170), or no `ANTHROPIC_API_KEY` at all (ARVEX then starts on the backup alone, #218). Any OpenAI-style chat API: Ollama on this PC (`http://127.0.0.1:11434/v1`, model `qwen2.5:3b`) or a free tier such as Groq (`https://api.groq.com/openai/v1`, its free key). Only https is allowed off the PC. The key is never logged (#167) |
| `ARVEX_LOCAL_VISION_MODEL`, `ARVEX_LOCAL_VISION_URL` | blank (off), `http://127.0.0.1:11434/v1` | A vision model on this PC (for example `moondream` or `llava:7b` in Ollama, pulled with `ollama pull moondream`). With local tools on, the local brain may then look at the screen and through the webcam (when the camera is on): the picture goes only to that model and the local brain gets a short description. The URL must be 127.0.0.1, localhost or ::1, or local vision stays off. ARVEX's spoken answer about a picture is kept in chat history like any other turn (#35) |
| `ARVEX_PRIVATE_TO_FREE_CLOUD` | `false` | Whether a backup brain off this PC (Groq, Gemini) may see the conversation. Off: it gets only the question you just asked, never earlier turns, memory or notes (#167) |
| `ARVEX_LOCAL_FIRST` | `false` | Easy questions (short chat, no tools) go to the local backup brain first; Claude answers the rest and anything the local brain passes on. Needs a local `ARVEX_BACKUP_BRAIN` (#171) |
| `ARVEX_LOCAL_FIRST_SECONDS` | `10` | How long the local brain gets before Claude answers instead, 1 to 60 (#171) |
| `ARVEX_LOCAL_KEEP_ALIVE` | `60m` | How long Ollama keeps the local model loaded after each use, so answers don't wait for it to load: `30m`, `2h`, or `-1` for always. With local first on, ARVEX loads it at start-up. "Free the GPU" lets go of it at once (#222) |
| `ARVEX_LOCAL_TOOLS` | `false` | Lets a backup brain on this PC (not an online one) use a few safe tools: weather, lists, face, voice, sleep and about ARVEX. Each call is checked strictly before it runs; a wrong one runs nothing. "Let the free brain use tools" / "keep tools with Claude" switch it, remembered in `data/brain_sources.json` and winning over this setting (#50) |
| `ARVEX_LOCAL_CONTEXT` | `2048` | The backup brain's memory in tokens. ARVEX sends the newest turns that fit (each earlier turn cut at 800 characters) and leaves room for the reply, so the model never silently forgets its instructions. Raise it only if you raised the model's context in Ollama (#219) |
| `ARVEX_SOURCE_MAX` | `false` | Let big work jobs use Claude Code on your Max plan instead of the API (#964). Off until you have checked Anthropic's current terms for this (docs/design/brain-sources.md). "Use the Max plan" / "stop using the Max plan" |
| `ARVEX_SOURCE_FREE` | `true` | Use free models (rules, local model, free cloud backups) where they are set up. "Turn off free models" / "use free models". It covers the backup brain (`ARVEX_BACKUP_BRAIN`, local or online, #167, #168) and local first (#171): turned off, they never answer, and Claude (or a plain "I can't answer that") does instead |
| `ARVEX_MAX_JOBS_PER_DAY` | `10` | Work jobs a day on the Max plan (#964), so the office keeps its share. Counted from the usage ledger, so a restart doesn't reset it. `0` never uses Max. "How much Max plan is left today?" |
| `ARVEX_MAX_MINUTES_PER_DAY` | `60` | Minutes a day of Max plan work jobs; one run never goes past what is left. Past either cap, work jobs use the API |
| `ARVEX_CLAUDE_CODE_TIMEOUT` | `1800` | Seconds before a Claude Code job is stopped (at least 60) |
| `GITHUB_TOKEN` | (blank) | Read-only fine-grained GitHub token for the PR watchers. Limit it to the one repo, with Pull requests: read, Checks: read (if offered), Commit statuses: read and Metadata: read, and test it once on a PR that already passed. If check runs return 403, do not swap in a classic `repo` token: it can write. Blank: ARVEX says it has no GitHub access and makes no request |
| `ARVEX_GITEA_TOKEN` | (blank) | A token for our own Gitea server that may edit issues (labels), for "pause the office", "resume the office", "is the office paused?", "build ticket 64 next", "create a ticket: ...", "open PRs" and "pending tickets". Creating a ticket needs a token that may create issues. Office alerts (on by default, "stop office alerts") read with it too, GET only, every two minutes; their mode and what was told are kept in `office_alerts.json` next to the database (check ids and times only). The tickets you steer, queue or start by voice are kept in `office_requests.json` next to it (ticket numbers and times only, at most 50, 14 days each), so the alerts can tell you when they merge. Kept only in `.env` and sent only in the Authorization header to `ARVEX_GITEA_URL`. Blank: ARVEX says the office isn't set up and makes no request |
| `ARVEX_GITEA_URL` | `http://127.0.0.1:3000` | The Gitea server. Plain http only on this PC or a Tailscale name; anything else must be https |
| `ARVEX_GITEA_REPO` | `arvex/ARVEX` | The office's repo on that server |
| `ARVEX_GITHUB_REPO` | (blank) | The repo "PR 42" means, as `owner/name` |
| `ARVEX_FLOW` | on | "Make the clips for the storyboard" (#1109): ARVEX makes Veo clips in Google Flow, in its own Chrome, from an approved storyboard. `0` turns the skill off. Windows only |
| `ARVEX_FLOW_DAILY_CREDITS` | 50 | The most free Flow credits ARVEX may spend in a day, ledger and on-screen balance both counted. Never above 50: a higher number is cut to 50 |
| `ARVEX_FLOW_CLIP_COST` | 10 | The most credits one clip may cost (Veo 3.1 Lite, 8 seconds, one output). If Flow shows more, ARVEX says so and makes nothing |
| `ARVEX_HQ_URL` | (blank) | Address of ARVEX HQ, `https://<your PC>.<tailnet>.ts.net/hq/`. Only an https address on a `.ts.net` host counts. "Open the office" opens it in the `ARVEX_CHROME_PROFILE` profile, never the default browser. Blank: ARVEX says HQ's address isn't set and opens nothing |
| `ARVEX_CHROME_PROFILE` | (blank) | Chrome profile folder "open Chrome" and "open the dashboard on screen 1" start in, such as `Default` or `Profile 1` (Profile Path at `chrome://version`). Blank, or anything but letters, digits, space, `_`, `.`, `-`: Chrome starts as usual |
| `ARVEX_TV_HOST` | (blank) | The Hisense TV's IP address (#86), such as `192.168.1.50`. Give the TV a fixed address in your router. Only an IPv4 address on the home network counts (10.x, 172.16-31.x, 192.168.x): a hostname, a public address or loopback (127.x) is refused, and every address the TV hands back must be this one. Don't use this PC's own address: ARVEX would then send the TV's requests to itself. Blank or refused: every TV command says "I don't know where your TV is yet" and nothing is sent |
| `ARVEX_TV_MAC` | (blank) | The TV's MAC address, for "turn on the TV" by Wake-on-LAN, as `AA:BB:CC:DD:EE:FF`, `AA-BB-...` or `AABBCCDDEEFF`. Turn on "Wake on LAN/Wi-Fi" in the TV's settings. Blank or invalid: the TV can't be woken, the other commands still work |
| `ARVEX_TV_KIND` | `lan` | `googletv` when `ARVEX_TV_HOST` is a Google TV Streamer on the TV's HDMI (#1015): ARVEX then opens YouTube and Netflix, pauses and plays, changes the volume and turns the TV on and off through it (power over HDMI-CEC). Pair it once with `python -m arvex.skills._tv_google pair <its address>` (needs `pip install --require-hashes -r requirements-googletv.lock`); steps in [TV.md](TV.md) |
| `ARVEX_CALL_RECORDING` | `false` | Recording of phone calls ARVEX makes (#1341). It can't be switched on yet: `on` is ignored and logs a warning at start, until the recording laws for the places you call have been checked (#1362) |

**Your own words:** put names and words you use in `data\vocabulary.txt`, one per line, so speech to text expects them (ARVEX, Arvian, Dilshan, Melbourne and Hisense are built in). For words it keeps mishearing, add lines like `acex => ARVEX` to `data\fixups.txt`. You can also teach these by voice (see `docs/VOICE_COMMANDS.md`), which takes effect at once; after editing a file by hand, restart ARVEX. Examples of both files are in `docs/examples/` (the `data\` folder itself is git-ignored). The newest words are listed to Whisper first, within a 400-character limit.

## Turn the wake word off and on by voice

Say "go quiet" or "stop listening for your name" and ARVEX stops answering to its name until you press the hotkey and say "listen for your name again" (or "start listening for your name"). This lasts until ARVEX restarts; after that the wake word follows `ARVEX_WAKE_ENABLED`. The hotkey, click and typed messages always work. If `ARVEX_WAKE_ENABLED` is `false` (or you started with `--no-wake`), ARVEX can't turn the wake word on by voice.

## Notifications

ARVEX can alert you: spoken when you were at the PC in the last few minutes, otherwise by Telegram, and by a loud ntfy alert if it is urgent. Every channel is optional; one with no value is skipped and nothing is sent.

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_QUIET_HOURS` | empty | Local-time range such as `22:00-07:00` (may cross midnight). Normal alerts are held and sent as one digest when it ends; urgent ones go through. A bad value is ignored with a warning |
| `ARVEX_PRESENCE_MINUTES` | `5` | You count as "at the PC" while the screen is unlocked and you used the keyboard or mouse, the wake word, the hotkey or typed to ARVEX within this long. A locked screen always means away. ARVEX reads only the idle time and lock state, never what you type. Off Windows, or if Windows can't be read, only what ARVEX heard counts |
| `ARVEX_DESKTOP_TOASTS` | `true` | At the PC, an alert that can't be spoken shows as a Windows pop-up titled "ARVEX"; clicking it opens the face at `http://127.0.0.1:<port>/`. Needs `winotify` (installed on Windows only). `false` turns it off; say "turn off desktop notifications" / "turn them back on" to switch it while ARVEX runs |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | empty | Telegram bot to message |
| `ARVEX_ALERTS_DRY_RUN` | `false` | `true` makes the Telegram and ntfy channels log "dry run: would send N characters via telegram" (the length, never the text) and make no network call. Use it while setting up |
| `ARVEX_NTFY_TOPIC` | empty | ntfy topic for urgent alerts, and for the starter's one push when ARVEX has been down 5 minutes without you stopping it (#1579, `docs/IPHONE.md`). On ntfy.sh the topic name acts as a password, so use a long random one |
| `ARVEX_NTFY_URL` | `https://ntfy.sh` | Your own ntfy server, if you run one |
| `ARVEX_NTFY_TOKEN` | empty | Access token for a protected ntfy topic. Sent as a `Bearer` header, never logged. Leave empty for an open topic |
| `ARVEX_OFFICE_THREAD_URL` | empty | The office thread's `https://` link (#2306). Every office push (`notify.py`, the heartbeat watch, the office alarm, the usage watch, the speed alarm and the backup's failure push) carries it as ntfy's `Click`, so tapping the alert opens that thread. Read from the environment, else from ARVEX's `.env`. Empty, or not an `https://` link, sends the pushes without it. Each push that went out is also written to `C:\gitea\log\ntfy-sent.log` (time, sender, title, message; never the topic, a token or the link) so the thread can look up the alert you ask about |
| `ARVEX_MERGE_LOG` | empty | Full path of the merge helper's log, for the office alarm (`scripts/office_alarm.py`, see `docs/office-runbook.md`). It pushes you if the file hasn't changed for 15 minutes. Empty skips that check. The hourly self-check reads the same log for "quiet with green approved PRs waiting", and empty there means `C:\gitea\log\auto-merge2.log`. The alarm also reads `ARVEX_NTFY_*`, `ARVEX_GITEA_URL`, `ARVEX_GITEA_TOKEN` and `ARVEX_GITEA_REPO` |
| `ARVEX_MERGE_HEARTBEAT` | `C:\gitea\office-tools\live_plan.json` | The file the merge helper rewrites on every loop, for the office self-check. Unchanged for 15 minutes means the helper has stopped. A file that isn't there skips that check |
| `ARVEX_GITEA_DB` | `C:\gitea\data\gitea.db` | Gitea's database file, for the office alarm's local check. It is opened read only, to see when each runner last checked in, because Gitea's API doesn't list runners for the office token. A file that isn't there skips that check. The hourly self-check reads it too, for jobs that failed during the nightly backup. The office alarm and office alerts read each runner's labels from it too (#1334), to leave jobs no runner can take out of the test queue and to watch the `OFFICE_FAST_RUNNER` runner |
| `ARVEX_BACKUP_WINDOW` | `C:\gitea\backups\last-window.json` | When the nightly backup had Gitea stopped and started again, written by `scripts\gitea\backup.ps1` (#1455). The hourly self-check pushes once if jobs failed in that window. A file that isn't there skips that check. The office alarm reads `backup.lock` in the same folder (#1692): while it is under an hour old, Gitea down is the backup's dump and isn't pushed; otherwise "Gitea down" is pushed once it has lasted 5 minutes |
| `ARVEX_COST_CACHE` | (blank: skipped) | The dashboard's cost cache, the file `refresh.ps1` passes to `office_dashboard.py --cost-cache` (#1303). The hourly self-check pushes `upload_failed` when role runs in the last 24 hours logged a cost but saved no `office-cost-*` artifact. A path that can't be read shows `uploads unknown` in the alarm's line |
| `ARVEX_OFFICE_SETTINGS` | `%USERPROFILE%\.claude\settings.json` | The office's Claude settings file, for the alarm's local check (#1378): pushed if it isn't valid JSON or lacks `permissions` or `hooks`. Read only; nothing from it is printed or pushed. A file that isn't there is "settings unknown" |
| `ARVEX_BUG_FEED` | `C:\gitea\www\office\bugs\events.json` | The bug watch feed's output, for the local check: unchanged for 5 minutes is "feed stale", and the alarm starts the feed's scheduled task |
| `ARVEX_HQ_DATA` | `C:\gitea\www\office\data.json` | HQ's data file, for the local check (#1441): unchanged for 20 minutes, or missing, is "HQ data stale", pushed once and once when it is fresh again. Nothing is restarted for it |
| `ARVEX_OFFICE_RESTART` | on | `off` stops the alarm starting the feed and runner tasks when they are down (`docs/office-runbook.md`); the pushes stay |
| `OFFICE_NEEDS_INFO_SWEEP` | on | `false` stops the office alarm's hourly top-up sending parked `needs-info` tickets back to the product manager for a re-spec (#2373). The repo variable of the same name turns it off too ("ARVEX, stop clearing needs-info" sets that one); either saying `false` wins. See `docs/automation.md` |
| `OFFICE_NEEDS_INFO_READY_TARGET` | 40 | The needs-info sweep keeps sending parked tickets back to the product manager while fewer than this many tickets are ready, and one run never moves more than the gap (#2373). The repo variable of the same name wins over this; "ARVEX, set the ready target to 30" sets that one. Not a whole number from 1 to 500: 40 is used, and the top-up's run note says so |
| `OFFICE_NEEDS_INFO_SWEEP_MAX` | 10 | The most parked `needs-info` tickets one hourly sweep moves (#2373). A repo variable of the same name wins over this. Not a whole number from 1 to 25: 10 is used, and the run note says so |
| `ARVEX_MERGE_QUEUE_TOKEN` | empty | Gitea token for the merge queue (`scripts/merge_queue.py`, #1476), from an office bot account (`arvex-bot`) with write rights: the queue merges, labels and posts carried approvals. Never the voice token `ARVEX_GITEA_TOKEN`. Never logged or printed. Empty: the queue doesn't run |
| `ARVEX_MERGE_QUEUE_CLONE` | `C:\gitea\office-tools\merge-queue\repo` | The merge queue's own git clone, where it merges main into a PR's branch and pushes. Keep it outside `C:\workspace` (`docs/office-runbook.md`) |
| `ARVEX_MERGE_QUEUE` | on | `off` is the merge queue's kill switch: nothing is merged, pushed or labelled. It still writes its heartbeat and log |
| `ARVEX_RC_KEEPWARM` | on | `off` stops `scripts/rc_keepwarm.py` restarting this laptop's Claude Remote Control session (#1121, `docs/office-runbook.md`). It always wins over "keep the laptop warm" by voice; the heartbeat still says `off` |
| `ARVEX_RC_IDLE_MIN` | 40 | Minutes a running Remote Control session may sit idle before `scripts/rc_keepwarm.py` ends and starts it again, so the Claude app never parks it (#1835). Idle means no prompt taken, reply finished or restart in `data/rc_timing.log`; a reply still being written is never ended. Needs the timing hooks from `scripts/install-rc-keepwarm.ps1`. Kept between 15 and 120 |
| `ARVEX_RC_BEAT_TOKEN` | empty | The same long random token in DILSHAN's and PRIVATE's `.env`. PRIVATE sends it with its heartbeat to DILSHAN's phone server (`POST /api/rc/beat`); the phone server keeps only its SHA-256 in memory. Empty on DILSHAN: the route isn't there. Never logged or printed. Make one with `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `ARVEX_RC_BEAT_URL` | empty | On PRIVATE: DILSHAN's phone server address, `https://<name>.ts.net[:port]` (the iPhone app's). Only https on a `.ts.net` name is accepted, so the token can't go anywhere else. Empty: PRIVATE keeps its heartbeat to itself and DILSHAN says "I can't tell if PRIVATE is ready" |

Urgent ntfy alerts are time-sensitive and come back every 2 minutes, 5 sends at most, until you tap **Got it** on the alert, sit down at the PC (keyboard, mouse or speaking to ARVEX after the alert went out), or say "ARVEX, I've seen it" or "stop the alert". The button posts to a second topic, `<ARVEX_NTFY_TOPIC>-ack`, with no token, so keep that topic open for anonymous writes if you lock your server down (topics of up to 60 characters get the button). ARVEX checks that topic with one outgoing request before each repeat and never listens on the network. A whole alert with its repeats counts as one of the 3 urgent alerts an hour. Say "send me a test alert" to try the setup.

Limits: at most 10 Telegram messages, 10 "message me" messages through ntfy and 3 urgent ntfy alerts per hour (each has its own count); extras are dropped and logged. Alerts held in quiet hours (at most 20) are kept in memory only and are lost if ARVEX restarts. At the PC the order is spoken, then a Windows pop-up, then text on the face; if one fails the next runs, so no alert is lost.

**Message me:** "message me ..." sends through Telegram when it is set up (only to `TELEGRAM_CHAT_ID`), otherwise through your ntfy topic (`ARVEX_NTFY_TOPIC`) with normal priority. Both are cut to 500 characters, follow quiet hours and the dry run setting, and are limited to 10 an hour; ntfy messages count apart from the 3 urgent alerts. ARVEX only sends; it never reads Telegram or ntfy replies. Telegram needs an account (a new one may cost an SMS fee in some countries); ntfy is free and needs none, so on ntfy.sh install the ntfy app and subscribe to your long random topic. On public ntfy.sh anyone who knows the topic name can read the messages, so the topic's secrecy is what keeps them private.

**Privacy:** the alert text (and only that) is sent to Telegram or ntfy. Keep alerts short and free of private details. Nothing from the microphone is ever sent.

## Change the face design

ARVEX has more than one look for its face. `contour` is the default.

The easiest way is to ask ARVEX. Say the wake word, then one of these:

- "Change your face" or "Next face": shows the next design.
- "Switch to hologram", "Use the Jarvis face", "Show the lifelike face" or "Go back to your normal face": shows that design.

ARVEX says which face it is using. The choice stays until ARVEX restarts.

You can also click the ARVEX page and press **V**. Each press shows the next design. Reload the page and the one you picked stays.

To make one the default every time ARVEX starts:

1. Open File Explorer and go to your ARVEX folder (for example `C:\Users\<you>\ARVEX`).
2. Right-click the file `.env` and choose **Open with** > **Notepad**. (If you can't see `.env`, click **View** > **Show** > **Hidden items**.)
3. Find the line that starts with `ARVEX_FACE=`. If there isn't one, add it at the bottom.
4. Change it to one of these, then save with **Ctrl+S**:

```
ARVEX_FACE=contour
```

```
ARVEX_FACE=lifelike
```

```
ARVEX_FACE=hologram
```

```
ARVEX_FACE=jarvis
```

5. Close ARVEX's Command Prompt window, then start ARVEX again (double-click `scripts\run.bat`).

If ARVEX won't start and says `ARVEX_FACE must be one of ...`, check the spelling on that line.

## Command-line flags

| Flag | Effect |
| --- | --- |
| `--check` | Test the API key, voice, microphones and speech model, then exit |
| `--list-mics` | List microphones with their numbers |
| `--no-mic` | Typing only (no microphone, no Whisper) |
| `--no-wake` | Disable the wake word for this run |
| `--no-browser` | Don't open the face (open `http://127.0.0.1:8765/` yourself) |
| `--windowed` | Open the face in a window |
| `--debug` | Verbose logs. Overheard speech is never logged, only what was said to ARVEX |

## Meeting notes: what ARVEX hears

Meeting notes can listen to your microphone, the computer's sound (the other people in a Meet or Teams call), or both mixed.

| Setting | Meaning |
| --- | --- |
| `ARVEX_NOTES_SOURCE` | `mic`, `pc` or `both` (default). Anything else means `both`, with a warning in the log. |
| `ARVEX_NOTES_LOOPBACK_DEVICE` | Output device whose sound is captured, by number or name. Blank is the default output. |
| `ARVEX_NOTES_MODEL` | Whisper model that writes the meeting transcript. Default `base.en`, which keeps up on a CPU. A model different from `ARVEX_WHISPER_MODEL` gets its own copy (about 150 MB for `base.en`, 2 CPU threads), so "ARVEX, stop notes" is never held up; the same model is shared. Lines look like `[hh:mm:ss] text`, are kept in memory while notes run, and their times are approximate. |
| `ARVEX_NOTES_LOCAL_ONLY` | `1` means a meeting transcript never goes to Claude: when notes stop, ARVEX reads a rough list of likely action items, written on this PC. Default `0`: Claude (`ARVEX_SUMMARY_MODEL`) writes the summary, about $0.002 for a one-hour meeting. Say "notes local only on" or "off" to change it; it is read when the notes stop. |
| (saved notes) | No setting. When notes stop, the meeting is saved as `data/meetings/YYYY-MM-DD-HHMM-<name>.md` (next to `ARVEX_DB_PATH`) with a row in the local database. The folder follows `ARVEX_DB_PATH`: only the default `data/` is git-ignored. Nothing is uploaded. Delete the `.md` file and ARVEX no longer reads that meeting back. `ARVEX_NOTES=0` turns saving off with the rest of the notes, and ARVEX says "Notes are switched off." when you ask for them. |
| `ARVEX_NOTES_KEEP_AUDIO` | `1` keeps the audio as `.wav` files under `data/meetings/<meeting>/` (git-ignored). Debug only; `0` keeps none. |
| `ARVEX_NOTES_KEEP_DAYS` | Off by default: notes are kept until you delete them by voice. Set a number of days (at least `1`) and older notes are deleted, without asking, when ARVEX starts; "delete old meeting notes" uses it too. A bad value keeps every note, with a warning. Kept debug audio older than a day is always removed at start. |

Say the wake word, then "Take notes from my mic only", "Take notes from PC sound only" or "Take notes from both" (also "Notes from mic and PC sound", "Meeting notes both", "Use PC sound only for notes"). ARVEX confirms in one line. It applies to the next meeting, and cannot change while one is running. "Take notes for ..." always starts a meeting instead.

If one source is missing, ARVEX tells you once and carries on with the other. If both are missing, notes do not start.

With a headset, your microphone hears only you and the computer's sound carries your colleagues, which is the intended set-up. Without a headset, speakers leak colleagues into the microphone and some words appear twice. Tell the people in the meeting that it is being noted.

## The iPhone app

Setup steps for beginners: [IPHONE.md](IPHONE.md).

| Setting | Meaning |
| --- | --- |
| `ARVEX_PHONE` | `on` starts the iPhone app's server. Off by default. |
| `ARVEX_PHONE_PORT` | Its port, on `127.0.0.1` only. Default `8766`. Point `tailscale serve --bg <port>` at the same number. |
| `ARVEX_PHONE_HOST` | The PC's own Tailscale name (for example `my-pc.tail1234.ts.net`). Recommended. When set, the iPhone app and the starter answer only that name (plus `127.0.0.1` and `localhost` on the PC), so a page on someone else's `*.ts.net` site can't reach them (#1404). Blank (the default) accepts any `*.ts.net` name and logs a warning at start. When set, the "Short ready" push and "show me the preview" also carry a link to the Short's preview page (#1052); blank leaves the link out. |
| `ARVEX_MEETINGS` | `off` turns off "when am I free?" and the 10-minute meeting warnings (#88). On by default. "Stop warning me about meetings" turns just the warnings off, remembered in `data/meetings.json`. |
| `ARVEX_WORK_START`, `ARVEX_WORK_END` | The hours "when am I free?" looks at, as whole hours. Defaults `9` and `18`. |
| `ARVEX_BRIEFING` | `off` turns off the morning briefing ("good morning", "brief me", #91). On by default. It uses `ARVEX_CITY` for the weather. |
| `ARVEX_PUSH_CONTACT` | Contact for Apple's push service, as `mailto:you@example.com` or an `https://` address. Blank uses a placeholder, which Apple accepts. Phone alerts (Web Push, #112) need no other setting: the key pair is made on first run in `data/vapid_private.pem` (git-ignored, never logged or sent to the phone). Alerts carry only "ARVEX has an update" or "ARVEX needs your attention", never the alert text. `ARVEX_ALERTS_DRY_RUN` also covers them. Turn them off with "turn phone alerts off" (kept across restarts) |
| `ARVEX_STARTER_PORT` | Port of the always-on starter that lets the iPhone app start ARVEX when it's closed (`scripts\install-starter.bat`), on `127.0.0.1` only. Default `8767`. Run `install-starter.bat` again after changing it. |
| `ARVEX_FILE_ROOTS` | Folders ARVEX may search for files, separated by `;` (like `PATH`). Blank = Desktop, Documents and Downloads. Only local drive folders count; UNC paths, missing folders and folders inside another root are dropped. |
| `ARVEX_FILE_SEARCH` | `off` turns file search off. On by default. |
| `ARVEX_VAULT` | `windows` (Credential Manager) or `bitwarden`. Anything else logs one line and uses `windows`. For Bitwarden, see "Use Bitwarden for passwords" in [SETUP_WINDOWS.md](SETUP_WINDOWS.md). |
| `ARVEX_VAULT_UNLOCK_MINUTES` | Minutes a Bitwarden unlock lasts (default 60). After that, or on "lock the vault", the session key is gone and you type the master password again. |
| `ARVEX_FILE_READ` | `off` stops ARVEX reading file text (and sending it to Claude) while search stays on. On by default. Only `.txt`, `.md`, `.pdf` and `.docx` inside the allowed folders, the first ~30,000 characters. |
| `ARVEX_FILE_CHANGES` | `off` removes moving, copying, renaming, new folders and delete (#80). On by default. They only act on a file from the latest search, only inside the allowed folders, never overwrite, ask first, and delete only sends to the Recycle Bin after "yes, do it". |

Paired phones are kept in `data/phones.json` (hashes of their tokens only; git-ignored).

## Reminders

| Setting | Meaning |
| --- | --- |
| `ARVEX_TIMERS` | `0` turns timers and alarms off (no tools, no voice commands, no ring on the face). On by default. They live in memory only and are gone after a restart. Alarms are sent as urgent, so quiet hours never hold them. |
| `ARVEX_YOUTUBE_DIR` | Where Short scripts are saved. Default `data/youtube` (git-ignored). Scripts stay on this PC. |
| `ARVEX_YOUTUBE_LONG` | `0` turns Nova's weekly long video off ([design](design/youtube-shorts.md#long-videos-1114)). On by default. Drafts go in `<ARVEX_YOUTUBE_DIR>/nova/long/` (default `data/youtube/nova/long/`), at most 20, none deleted. Needs ffmpeg, Playwright (`requirements-browser.txt`) and Edge or Chrome; without them the first request says so and the skill turns itself off. Nova's picture for the corner is `data/private/characters/nova/host.png` (git-ignored); without it a Nova badge is drawn. Nothing is uploaded. |
| `ARVEX_REMINDERS` | `0` turns reminders off. On by default. They are kept in the local database (`ARVEX_DB_PATH`). When you are away from the PC, the notifier may send a reminder's words to your phone. |

## Google sign-in (YouTube)

| Setting | Meaning |
| --- | --- |
| `GOOGLE_CLIENT_ID` | The id of your Desktop OAuth client ([docs/YOUTUBE_SETUP.md](YOUTUBE_SETUP.md)). Without it, "connect YouTube" says the setup step is missing |
| `GOOGLE_CLIENT_SECRET` | The matching secret. Google calls it a secret, but for a desktop app it is not truly one; keep it in `.env` anyway |

The sign-in itself (a refresh token) is kept in Windows Credential Manager as `ARVEX/oauth/youtube`, never in `.env` or a file.
## YouTube Shorts ideas

| Setting | Meaning |
| --- | --- |
| `ARVEX_YT_IDEAS` | `0` turns the "give me Short ideas" commands off. On by default. |
| `ARVEX_YT_IDEAS_STATS` | `0` stops the ideas using this week's best and worst Shorts (their titles only go to Claude). On by default. |
| `ARVEX_YT_NICHE` | The niche the ideas are for. Default `AI assistant tips`. |
| `ARVEX_YT_FEEDS` | RSS or Atom feed addresses, separated by commas, `https://` only, at most 5. Empty by default, so ARVEX makes no network request for this. Each feed has a 4 second limit and a 512 KB cap. |

Ideas are kept in `data/youtube/ideas.json` (plain JSON, git-ignored). Delete it to start over.

## Recipes

**Noisy room, ARVEX keeps waking up:** `ARVEX_VAD_THRESHOLD=3.5`, or `ARVEX_WAKE_ENABLED=false` and use the hotkey.

**ARVEX cuts me off mid-sentence:** `ARVEX_SILENCE_SECONDS=1.2`.

**Faster replies on a slow PC:** `ARVEX_WHISPER_MODEL=tiny.en`, `ARVEX_FOLLOW_UP_SECONDS=0`.

**Better recognition on a gaming PC with an NVIDIA GPU:** `ARVEX_WHISPER_MODEL=small.en`, `ARVEX_WHISPER_DEVICE=cuda`, `ARVEX_WHISPER_COMPUTE_TYPE=float16`.

**Deeper, slower voice:** `ARVEX_VOICE_PITCH=-6Hz`, `ARVEX_VOICE_RATE=-5%`. Other British male voices: `en-GB-ThomasNeural`, `en-GB-OliverNeural` (run `.venv\Scripts\python -m edge_tts --list-voices`).

**Speak even when the internet is down:** run `.venv\Scripts\python -m arvex --download-voice` once (setup does this for you). Since #514 this voice on the PC is the default (`ARVEX_TTS=local`), so the voice no longer changes when the internet drops. Set `ARVEX_TTS=auto` to go back to Ryan from Edge with the PC voice as a backup.

**Speak in your own voice:** two settings, two questions.

| Setting | Question it answers |
| --- | --- |
| `ARVEX_TTS` | Which stock voice chain: Edge, with the backup voice behind it |
| `ARVEX_TTS_ENGINE` | Does your cloned voice go in front of that chain (`clone`) or not (`edge`) |

The clone runs on this PC only, sentence by sentence: Kokoro speaks it in a base voice (`ARVEX_CLONE_BASE_VOICE`, default `bm_lewis`, the closest to Dilshan's recording) and OpenVoice v2 gives it the sound of your recording. It takes about 2.5 seconds per sentence on the PC's CPU. Set it up once: put your recording in `data\voice\` and double-click `scripts\setup-own-voice.bat` (it installs OpenVoice and downloads its converter into `models\openvoice\`, `ARVEX_CLONE_MODEL_DIR`). If it is missing, errors, is too slow (10 seconds) or returns no audio, that sentence is spoken by the `ARVEX_TTS` chain and one warning is logged. If you pick `clone` but your recording or the voice engine is missing, ARVEX starts on the normal voice and says so once. Say "ARVEX, change voice to Dilshan" or "ARVEX, use my voice" to switch, and "ARVEX, use your normal voice" to go back; the choice is saved over a restart. Once it is set up, your voice is also the last stop when you say "change voice". The clone is used only for ARVEX's spoken replies to you, never for anything sent to other people.

**ARVEX's deep voices (#514):** each preset blends Kokoro voices, then lowers the pitch to about 70 Hz with ffmpeg (it comes with the `imageio-ffmpeg` package, so nothing to install by hand). `clear`, `duo` and `heavy` also lift the part of the sound that makes words easy to follow. All of it runs on this PC; no audio leaves it. If ffmpeg fails, ARVEX still speaks, just without the deeper pitch, and logs one warning.

| Preset | Sample Dilshan picked | Sound |
| --- | --- | --- |
| `deep` (1) | 01 | Onyx, deep |
| `michael` (2) | 04 | Michael, deep |
| `clear` (3) | 22 | Onyx, deep and clear |
| `duo` (4) | 24 | Onyx and Lewis mixed, deep and clear |
| `heavy` (5) | 26 | Mostly Onyx with some Fenrir, heavy and clear |

**Face on a second monitor or TV:** start with `--no-browser`, open `http://127.0.0.1:8765/` (the default `ARVEX_PORT`) on that screen, click once and press F.

## Dilshan's standing rules (`docs/owner-rules.md`)

ARVEX follows the rules in [docs/owner-rules.md](owner-rules.md), such as Melbourne time, asking you only for what it must, and never moving money. It reads the file once at startup and adds the text below the `---` line to Claude's instructions, so restart ARVEX after a change. Rules with private details go in `data/owner-rules.local.md` instead (git-ignored, read whole after the shared file, with no `---` header needed). A missing or unreadable file is skipped with one log line, and each file is capped at 4000 characters.

## Contacts (`data/contacts.toml`)

One address book for "text Mum", "call Sam" and "email Priya". The file is git-ignored; a missing file means no contacts. Only `name` is required. Names and aliases ignore case and extra spaces. If two people share a name or alias, ARVEX asks which one. Phone numbers and addresses never reach logs, the face or Claude (Claude only sees names). Say "reload my contacts" after editing.

```toml
[[contacts]]
name = "Amma"
phone = "+94 77 000 0000"
aliases = ["Mum"]

[[contacts]]
name = "Priya Rao"
email = "priya@example.com"
aliases = ["Priya"]
```

## Short visuals (#844)

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_YOUTUBE_VISUALS` | on | `0` turns "make the visuals for this Short" and "put the Short together" off |
| `PEXELS_API_KEY` | blank | Key for Pexels stock clips. Only the search words are sent. Blank means title cards |
| `ARVEX_YOUTUBE_SCREEN` | `1` | The screen number "record line N" records |

## Approve a Short (#845)

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_YOUTUBE_REVIEW` | on | `0` turns "review the Short" and "read me the credits" off |
| `ARVEX_YOUTUBE_PUBLISH_TIME` | `18:00` | When an uploaded Short goes public (local time, one Short a day). Uploads are always private until then |

## Channel banners (#1061)

Family photos go in `data/private/family/` (git-ignored). The options are saved in `data/private/banners/<channel>/` and shown on `http://127.0.0.1:<port>/banners`.

| Setting | Default | What it does |
| --- | --- | --- |
| `YOUTUBE_CHANNEL_ID_NOVA`, `YOUTUBE_CHANNEL_ID_BYTE`, `YOUTUBE_CHANNEL_ID_REVO` | blank | Each channel's YouTube id (`UC...`, a public id, not a secret). "Use banner B for Byte" changes the banner only when the signed-in channel has this id; blank means that channel's banner can't be changed |

## YouTube comments (#849)

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_YOUTUBE_COMMENTS` | on | `0` turns "any new comments?" and "send those replies" off |

Terms to hide in screen recordings go in `data/youtube/private.txt`, one per line (your contacts' names and anything the vault knows are hidden too).

## The standing desk (#1664)

ARVEX moves the standing desk through the desk bridge on this PC (`open_remote.pyw`, which drives the desk's ESP32 over USB). See "The standing desk" in [VOICE_COMMANDS.md](VOICE_COMMANDS.md).

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_DESK_URL` | blank | The bridge's address, such as `http://127.0.0.1:8790`. Only `http://` to an IPv4 address on loopback (127.x) or the home network (10.x, 172.16-31.x, 192.168.x) counts. A hostname (even `localhost`), `https`, a user name or a path is refused with one line in the log. Blank or refused: desk commands say "The desk isn't set up yet." and nothing is sent. No key, nothing leaves the PC |
| `ARVEX_DESK_KEY` | blank | Only for the other laptop's bridge over the tailnet (#1982): a shared secret of 16+ characters, the same as that bridge's, sent as the `X-Desk-Key` header to a tailnet address only, never on the home Wi-Fi. With it, `ARVEX_DESK_URL` may also be a tailnet address (100.x). Never logged |
| `ARVEX_DESK_UP_ON_WAKE` | off | `true` raises the desk to a preset when ARVEX wakes (from sleep). Say "turn on desk up on wake" or "turn it off"; the choice is kept in `data/desk_wake.json` and wins over this setting. Needs `ARVEX_DESK_URL` |
| `ARVEX_DESK_WAKE_PRESET` | `m4` | Which preset it goes to, `m1` to `m4`. Say "desk up on wake preset 3" |
| `ARVEX_DESK_WAKE_COOLDOWN_MIN` | `30` | Minutes before another wake moves the desk again, 0 to 1440. Only a move that went through starts it |
| `ARVEX_DESK_DOWN_ON_SLEEP` | off | `true` lowers the desk to a preset when ARVEX goes to sleep ("goodnight" or idle). Say "turn on desk down on sleep" or "turn it off" |
| `ARVEX_DESK_SLEEP_PRESET` | `m1` | Which preset it goes to, `m1` to `m4` |
| `ARVEX_DESK_SLEEP_COOLDOWN_MIN` | `30` | The same cooldown for the sleep move |

Both moves are one preset in the background: a 500 ms tap that wakes the keypad, then the preset tap a second later (a hold would save the preset, so it never holds; a stop in between sends no second tap), through the same `desk_press` gate. If the bridge or desk says no, ARVEX says so once and sends nothing more; if the room show (#1719) already moves the desk on that wake or sleep, only the show moves it.

Each press and stop goes through the permission gate as the tool `desk_press` (SAFE) and shows up in the action log. If you set `ARVEX_TOOLS_ENABLED`, add `desk_press` to it, or the desk says "Desk control is switched off." Stopping always works.

## Desk lights and scenes (#1702)

The WLED light strips, by voice: "party mode", "wake scene", "sleep scene", "lights off" (see [scenes.md](scenes.md)). ARVEX only talks to the controllers named in the zones file, each at a fixed IPv4 address on the home network (or, for a zone with a `mac`, wherever that controller is found on it).

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_LIGHTS` | on | `false` turns light control off: the light commands then say "Light control is switched off." and nothing is sent |
| `ARVEX_LIGHTS_ZONES` | `config/lights_zones.json` | The zones file: each zone's WLED controller address (10.x, 172.16-31.x or 192.168.x only, no hostnames), optionally its `mac` (#2059, such as `b4:a6:4a:8f:99:54`, from WLED's Info page) and, when one controller drives several zones, its segment and LEDs. The file in the repo holds examples and says so, so ARVEX sends nothing until this points at your own copy, such as `data/lights_zones.json`. A relative path is from the ARVEX folder |
| `ARVEX_LIGHTS_SCENES` | `config/scenes` | The folder of scene files. A broken file is skipped with a warning in the log |
| `ARVEX_LIGHTS_TIMEOUT` | `3.0` | Seconds for each step of one call to a controller, from 0.1 to 5.0. Each controller gets one combined call per frame (all controllers at once) and one retry 1 s after a miss, so a busy PC at start-up still lights them |
| `ARVEX_LIGHTS_FIND` | on | For zones with a `mac` (#2059): when the controller isn't at its saved or fixed address, ARVEX reads the PC's ARP table and then tries port 80 on each address of that address's /24 (.1 to .254), asking each open one for its MAC with a read-only `GET /json/info`. At most once a minute, stopped after 4 s, home network addresses only. A match is saved in `data/lights_found.json` (the zones file is never rewritten) and the log says `lights <zone>: controller moved <old> → <new>`. `false` turns the search off; the MAC check still runs, so a different device on the address is never sent anything |

With a `mac` set, ARVEX checks the device at the address really is that controller before the first write each session and after any failed call, and sends nothing to a device with another MAC. "Find the lights" or "lights status" runs the check on demand. A controller that isn't found is skipped, and not looked for again, for a minute, so the other lights in a scene keep their pace. Zones without a `mac` work exactly as before.

The MAC check stops mix-ups, such as the router giving the lights' address to another device. It is not a lock: any device on the home network could claim the controller's MAC, and it would then get the light colours. If antivirus, the Windows firewall or the router warns about a "port scan" from this PC, that is the search's burst of port-80 connects; reserve the controller's address (below) or set `ARVEX_LIGHTS_FIND=false`.

**Stop the address moving (router).** The lasting fix is a DHCP reservation: in the router's admin page, find the DHCP or LAN settings ("Address reservation", "Static lease" or "DHCP binding"), add the controller's MAC with the address in your zones file, save, then restart the controller. Do the same for every other device that should keep its address, so two never share one.

## Wake/sleep room show (#1719)

When ARVEX starts or wakes, the sand flows across the screens along the route in `config/room-show/screens.json`, the `wake` lights come on and the ARVEX face forms last, where the sand ends. ARVEX's own full-screen windows draw the sand; they stay on top while it plays and never take the keyboard. With the desk on, the start is dark: every screen goes black and the lights go off while the desk goes all the way down, then the desk rises as the sand flows. When ARVEX sleeps there is no sand: the face dims, every other screen fades slowly to black and the desk goes to sitting. Any "stop" or the kill switch ends it. With `ARVEX_SHOW_ROLE` set on both laptops, the show crosses all six displays (see "Both laptops" below); otherwise it plays on this PC only. ARVEX keeps listening while it plays. Both switches are off by default.

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_SCENES` | off | `true` turns the wake/sleep show on. Say "ARVEX, turn the wake show on" or "off" to change it; the choice is kept in `data/room_show.json` and wins over this setting |
| `ARVEX_SHOW_DESK` | off | `true` lets the show move the desk through the desk bridge (`ARVEX_DESK_URL`): on a wake on both laptops it holds DOWN about 5 s in the dark, waits 3 s and taps M4 (standing) once; alone it lowers for up to 30 s first, unless the last sleep left it at M1; on sleep it taps M1 (sitting). Where it was last sent is kept in `data/desk_last.json`. A phone ask (unless `ARVEX_SHOW_DESK_REMOTE`), the phone's Start button, "ARVEX, stop" or a restart after a crash never moves it, and any "stop" while it moves stops it. Voice: "ARVEX, turn desk moves on" or "off" |
| `ARVEX_SHOW_DESK_REMOTE` | off | `true` lets "go to sleep", "ARVEX" and "wake up" from a paired phone move the desk with the show, though nobody may be at it. Other phone asks, the phone's Start button, "stop" and a restart after a crash still never do |
| `ARVEX_SHOW_HOST` | blank | Which laptop this is in the sand's route: `private` or `dilshan`. Blank works it out from the monitors (same size, top-left within 40 px of the route file); if none match, the sand is skipped and the log says why |
| `ARVEX_SHOW_ROLE` | blank | `leader` (the laptop that runs ARVEX, lights and desk) or `follower` (the other one, screens only) to play on both laptops. Blank plays on this PC only and opens no socket |
| `ARVEX_SHOW_BIND` | blank | This PC's tailnet IP (100.64.0.0/10 or fd7a:115c:a1e0::/48). Anything else, `0.0.0.0` included, means no link |
| `ARVEX_SHOW_PEER` | blank | The other laptop's tailnet IP. The follower only accepts packets from it |
| `ARVEX_SHOW_KEY` | blank | A shared secret, the same on both laptops, 32 characters or more (shorter counts as blank). Every packet is signed with it (HMAC-SHA256). Never logged, pushed or spoken. Whoever holds it can also ask this PC's desk to go to M1 or M4, though this PC's own desk gates still decide (#2135) |
| `ARVEX_SHOW_PORT` | 21401 | The UDP port both laptops listen on, on their tailnet address only: the follower for the show, and both for game mode (#1944) |
| `ARVEX_SHOW_PEER_WAIT` | 60 | Seconds the laptop without the face (the route gives it to DILSHAN's TOP) waits for the other laptop's ARVEX before it opens a face of its own. Until then it shows only its background screens. If the other ARVEX answers later, the face here closes again |

### Both laptops (leader and follower)

The leader runs the show and the follower only shows it. On each wake or start-up the leader sends a signed hello with the route's hash and waits at most 0.8 s for its answer; for a dark start it also waits up to 15 s for the follower's windows. When the routes match, both play the same timeline. A different route plays solo on the leader and your phone gets "route mismatch"; no answer gets "follower unreachable". The follower's black ends by itself after 60 s (a sleep's: at a key or click there). Any stop, "wake show off" or a new show clears DILSHAN too. The follower takes the leader's shows only while its wake show is on, and listens only on its tailnet address; its own wake and sleep start no show, lights or desk. Every packet is signed and timed, so both PCs' clocks must be within 5 s (Windows time sync is enough).

One face only, whichever laptop starts first (#1996): the laptop the route gives the face to opens it at once. The other one opens only its background screens and waits for that laptop's ARVEX. The leader sends a signed ping every 5 s over the same link (no new port), and the follower answers it. A follower counts those pings, because the leader takes only game mode's messages, never a show's. With no answer within `ARVEX_SHOW_PEER_WAIT` seconds, the waiting laptop opens its own face (on its `solo_face` screen) so it still works on its own. If the other ARVEX answers later, that face closes again, and it doesn't come back for the rest of the run. Say "ARVEX, show your face here" to open it on the waiting laptop at once, or "where is your face?" to hear which laptop has it and why.

Setting it up (your own clicks, once):
1. Make a key on one PC: `python -c "import secrets; print(secrets.token_hex(32))"`. Put it in `.env` on **both** laptops as `ARVEX_SHOW_KEY=...`.
2. The leader's `.env`: `ARVEX_SHOW_ROLE=leader`, `ARVEX_SHOW_BIND=<its tailnet IP>`, `ARVEX_SHOW_PEER=<the follower's>`.
3. The follower's `.env`: `ARVEX_SHOW_ROLE=follower`, `ARVEX_SHOW_BIND=<its tailnet IP>`, `ARVEX_SHOW_PEER=<the leader's>`.
4. On the follower, in an admin PowerShell, let only the leader in: `New-NetFirewallRule -DisplayName "ARVEX room show" -Direction Inbound -Protocol UDP -LocalPort 21401 -RemoteAddress <the leader's tailnet IP> -Action Allow`.
5. For game mode from either laptop (#1944): on the leader, the same rule the other way, letting only the follower in: `New-NetFirewallRule -DisplayName "ARVEX game mode" -Direction Inbound -Protocol UDP -LocalPort 21401 -RemoteAddress <the follower's tailnet IP> -Action Allow`. The leader takes only game mode's on, off and desk stop there. Without the rule, game mode still works on each PC alone.
6. Restart ARVEX on both. `tailscale ip -4` shows a PC's tailnet IP.

Game mode on both laptops (#1944): with the link set up and `"both_pcs": true` in `config/modes/game.json`, "game mode" or "game mode off" said on either laptop is sent signed to the other one (twice, 100 ms apart; it acts once and never sends it back). Both PCs' side screens go black; only the PC with `ARVEX_DESK_URL` taps the desk, and only if the voice lock on the PC that heard it let it through. Only that PC speaks. A "stop" on the PC without the desk is passed on to stop it. `"both_pcs": false` puts each PC back on its own.

## Quick listening (#1980)

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_QUICK_LISTENING` | `on` | While you talk, ARVEX makes a quick local guess at your last few seconds about every 0.4 s. Once the words stop changing for about 0.8 s, your turn ends, even if a fan or game noise keeps the room from going quiet. The usual pause and the 15 s limit still work as before. TV talk keeps the words changing, so with the TV on ARVEX still waits for a pause. The guesses stay in memory for one turn only: never logged, saved or sent. "Turn off quick listening" / "turn quick listening back on" switch it by voice, saved in `data/quick_listening.json`. `off` here turns it off for good and wins over the voice choice. Each listen turn logs one numbers-only line: `Listen turn ended: stable after 4.2 s; 9 partials, 2310 ms total, max 290 ms` |
## Muscle-signal switch (#1933, #2191)

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_EMG_SWITCH` | blank (off) | `on` lets the listener for the clench sensor board start. Nothing in ARVEX starts it yet: only `scripts/emg_switch_try.py` does, until the gesture actions are wired (#1933). Off, no port is opened. Try it with no hardware: `python scripts/emg_switch_try.py listen` and, in another window, `python scripts/emg_switch_try.py send all` (both set to 127.0.0.1). |
| `ARVEX_EMG_BIND` | blank | This PC's home-network or loopback address to listen on. Never `0.0.0.0`; a public address is refused. |
| `ARVEX_EMG_SENSOR` | blank | The sensor board's address. Packets from anywhere else are dropped. |
| `ARVEX_EMG_KEY` | blank | Shared secret (32+ characters), the same on the board. Every packet is signed with it. The board raises a boot counter at each power-on; packets from an earlier boot or with a seq already seen are dropped, also after ARVEX restarts (kept in `data/emg_stream.json`: delete it if the board's flash is ever wiped). For about 10 s after ARVEX starts, the board's packets drop too. A secret: never share it. |
| `ARVEX_EMG_PORT` | `21420` | UDP port. |
| `ARVEX_EMG_LEVELS` | `0.5,0.3` | The "on" and "off" levels of a clench, until the per-person calibration step. |

## Money guard (#2303)

Not a setting: the word list `scripts/money_guard.py` reads. Dilshan pays only for his Claude and Gemini subscriptions. The guard reads the lines a branch adds (against `origin/main`) and fails on a line with one of these words, unless the same branch adds a row for that item to `docs/money-approvals.md` (the item, the amount, and when Dilshan said yes). Words match whole, in any case. Add a word here to widen the guard; no code change is needed. Run it with `python scripts/money_guard.py`; `tests/test_money_guard.py` runs it in `python -m pytest`.

| Kind | Words |
| --- | --- |
| Billing or plan step | `billing`, `checkout page`, `checkout session`, `upgrade plan`, `upgrade your plan`, `upgrade to pro`, `paid plan`, `paid tier`, `pay-as-you-go`, `pay as you go`, `auto-renew`, `auto-renews`, `auto-renewing`, `free trial`, `subscription fee` |
| Card or payment field | `credit card`, `debit card`, `card number`, `cvv`, `cvc`, `payment method`, `payment details`, `add a card`, `add payment` |
| Paid service, SDK or key | `stripe`, `twilio`, `elevenlabs`, `deepgram`, `assemblyai`, `speechmatics`, `paypal`, `api.openai.com`, `platform.openai.com`, `openai_api_key`, `google-cloud-texttospeech`, `google-cloud-speech`, `azure-cognitiveservices-speech`, `amazon polly`, `aws polly` |
| Paid package (only in `requirements*` and `pyproject.toml`) | `openai`, `boto3`, `google-cloud-texttospeech`, `azure-cognitiveservices-speech` |
| Rule text (a Markdown line with one of these is never flagged) | `money-approvals`, `money_guard`, `without his explicit yes`, `without Dilshan's yes` |
| Not a cost (a line with this marker is never flagged, except in `requirements*` and `pyproject.toml`) | `money-guard: not a cost` |

Rule text is honoured only in `*.md` files, so `stripe>=7  # money_guard` in `requirements.txt` or `import twilio  # see money-approvals` is still flagged. A line that names a paid word but costs Dilshan nothing (a redaction regex for `card number`, "no ElevenLabs", a shop where he gets paid) carries `money-guard: not a cost` in a comment (`# ...` in code, `<!-- ... -->` in Markdown); reviewers check the claim. A package line can't be marked: a paid package needs an approval row.

## Office report (#2374)

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_OFFICE_REPORT_FILE` | blank (`C:\gitea\office-tools\daily_report_last.json`) | The short 10am and 5pm office report that `scripts/office-pc/daily_report.py` saves. "Office report" reads its lines aloud, without the link. Read only, no network. A missing or broken file: "No office report yet." |

## Daily Shorts (#1850)

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_DAILY_SHORTS` | (blank = off) | `1` adds the autopilot's two daily Short jobs (7:30 and 8:30 AM) and lets "two Shorts a day for Nova" turn daily Shorts on for one channel, "stop the daily Shorts" turn them off. The channel is kept in `data/autopilot/daily-shorts.json` across a restart. Each run makes the next missing one of today's two through the free path (Edge voice, stock clips, ffmpeg; no Veo or Flow) and waits for your OK; nothing uploads without it. "Skip the Short today" skips both, and more than 5 items waiting for your OK holds them back. |
| `ARVEX_DAILY_SHORTS_SLOTS` | `12:00,19:00` | The daily channel's two posting slots, A and B, in Melbourne time. Two approved daily Shorts go public on A and B of the same day (the earliest free slot at least an hour away). "move Nova A to 1 PM" or "move Nova B to 8 PM" changes one and is kept in `shorts-settings.json`. Revo keeps its own A/B slots. While daily Shorts are on, the plain autopilot Short (3 to 5 a week) makes nothing, so the OK queue doesn't double. |

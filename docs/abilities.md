# What ARVEX can do, and how permissions work

One page: every tool ARVEX has, what to say, how risky it is, how to switch it off, and how to stop everything at once.

**Just ask:** say "ARVEX, what can you do?" and it answers from its own docs (`about_arvex`, topic `docs`, which reads `README.md` and every page in `docs/`, this one included). The exact words for each command are in [VOICE_COMMANDS.md](VOICE_COMMANDS.md); the settings are in [CONFIGURATION.md](CONFIGURATION.md).

## Tiers: does it run, or does it ask first?

| Tier | What happens | Example |
| --- | --- | --- |
| **safe** | Runs straight away | "What's the weather?" |
| **confirm** | ARVEX reads back what it will do and waits for your "yes" (a tap on the face or the hotkey also works) | "Close Spotify" |
| **strong** | Needs the full phrase "yes, do it". A tap or a bare "yes" is not enough | "Forget everything", or an email to a new address |
| **blocked** | Never runs | A dangerous command such as one that wipes a drive |

Two rules apply to every tool:

- **Outside text bumps the tier.** If ARVEX proposes an action after it has read a web page, a file, an email or the clipboard in the same turn, that action goes up one tier (safe becomes confirm, confirm becomes strong). Text from outside is data, never an order.
- **A local or free brain gets one more step.** The backup brain and local first (Ollama, Groq and the like) answer with no tools at all today. When a brain other than Claude proposes an action (#220), it goes through this same gate, and anything above safe goes up one tier, so a confirm action needs the stronger confirmation. Small models make more mistakes with tools (#172).
- **`permissions.toml` can only make a tool stricter.** The built-in tier is the floor. A line that tries to lower it is ignored with a warning in the log.

If the voice lock is on, anything above safe also needs your voice ([VOICE_COMMANDS.md](VOICE_COMMANDS.md)).

## Abilities

The tool name is the one ARVEX registers, and the one to use in `ARVEX_TOOLS_ENABLED` and `permissions.toml`. The tier is the built-in one, before any bump or `permissions.toml` change.

### Memory

| Tool | What it does | Say | Tier |
| --- | --- | --- | --- |
| `remember` | Saves one short fact about you | "Remember that my son is called Arvian" | safe |
| `suggest_memory` | Offers to remember a useful fact, saves nothing until you say yes | "Yes, remember that" (after ARVEX asks) | safe |
| `forget_memory` | Deletes one remembered fact | "Forget that" | safe |
| `delete_meeting_notes` | Deletes saved meeting notes. Only the voice command uses it, to ask; Claude is never given it | "Delete today's standup notes", "Delete all meeting notes" | strong |
| (voice command, not a tool) | Deletes every memory | "Forget everything" | strong ("yes, do it") |

### PC and apps

| Tool | What it does | Say | Tier |
| --- | --- | --- | --- |
| `open_app` | Opens an app by name | "Open Chrome" | safe |
| `close_app` | Closes an app | "Close Spotify" | confirm |
| `arrange_windows` | Switches to, minimises, maximises or restores an app's window, puts it on the left or right half, or clears the desktop and brings the windows back. Never closes, opens or types, and leaves ARVEX's own windows alone | "Get Chrome out of the way", "put VS Code on the left" | safe |
| `open_site` | Opens a well-known site or its search results, `https` only. Name a screen (1 to 9) and it opens maximised in Chrome on that screen | "Open YouTube and search lo-fi", "open the dashboard on screen 1" | safe |
| `open_drum_studio` | Opens Air Drums as a local file in Chrome or Edge, never the default browser. No arguments; the camera starts only from the page's own button | "Open drum studio" | safe |
| `pc_volume` | Changes the speaker volume | "Volume up", "set the volume to 30" | safe |
| `pc_media` | Play, pause, next or previous | "Pause the music", "next song" | safe |
| `pc_brightness` | Changes laptop screen brightness | "Brightness down" | safe |
| `pc_lock` | Locks the screen, closes nothing | "Lock the PC" | safe |
| `pc_power` | Sleeps or shuts down the PC | "Shut down the computer" | confirm |
| `tv_power` | Turns the Hisense TV on (Wake-on-LAN) or says whether it's on. Can't turn it off | "Turn on the TV", "is the TV on?" | safe |
| `tv_app` | Opens YouTube or Netflix on the TV, nothing else | "Open YouTube on the TV" | safe |
| `tv_volume` | Changes or mutes the TV's volume, if the TV allows it | "TV volume down", "mute the TV" | safe |
| `desk_press` | Presses one standing-desk button (up, down, M1 to M4) or stops it, by an exact spoken command only: Claude never gets this tool | "Desk up", "standing desk", "desk stop" | safe |
| `desk_wake_switch` | Lets ARVEX move the standing desk by itself when it wakes or goes to sleep (a preset tap, with a cooldown); only the switch is asked about, by an exact spoken command, and Claude never gets this tool | "Turn on desk up on wake" | confirm |
| `type_text` | Types a line into the window in front | "Type hello there" | confirm |
| `press_keys` | Presses one key combination in the window in front | "Press Ctrl S" | confirm |
| `clipboard_read` | Reads the plain text on the clipboard, only when you ask | "Summarise what I copied" | safe |
| `clipboard_write` | Copies your words or ARVEX's last reply, or clears the clipboard | "Copy that", "clear the clipboard" | safe |
| `clipboard_write_outside` | Copies text that came from a web page, email or file | "Copy that" (after reading a page) | confirm |
| `find_files` | Finds files in your allowed folders | "Find my CV" | safe |
| `reveal_file` | Opens the folder holding a file | "Show me where that is" | safe |
| `read_file` | Reads a text, PDF or Word file from an allowed folder | "Read the first file" | safe |
| `move_file` | Moves a file you found into an allowed folder. Never overwrites | "Move it to Documents, Invoices" | confirm |
| `copy_file` | Copies a file you found into an allowed folder. Never overwrites | "Copy the second one to the Desktop" | confirm |
| `rename_file` | Renames a file you found; it keeps its extension | "Rename it to tax 2026" | confirm |
| `make_folder` | Makes a new folder inside an allowed folder | "Make a folder called Receipts in Documents" | confirm |
| `delete_file` | Sends a file you found to the Recycle Bin, never deletes it for good | "Delete it" | strong |
| `run_command` | Runs a command in a folder, in the background | "Run git status in ARVEX" | depends on arguments: safe for an allow-listed command in your home folder, confirm for anything else, blocked for a dangerous one |

### Web

| Tool | What it does | Say | Tier |
| --- | --- | --- | --- |
| `web_search`, `web_fetch` (run by Claude, no ARVEX tool class) | Searches the web, or reads a page you name. Billed per search. Off with `ARVEX_WEB_SEARCH=false` | "What's the news today?", "Search the web for black holes" | safe (what you do next gets bumped) |
| `get_weather` | Current weather and today's high and low | "What's the weather in Colombo?" | safe |

### ARVEX's own browser

ARVEX fills forms in a Chrome window of its own, so your mouse, keyboard and front window stay as they were (#893). Only sites on the browser list open. After a page was read, every browser action needs one yes. Every button press asks first, except view-only buttons such as show more, next page or close, and a button found under another name is asked about again on its real name. Passwords, card details, codes and CAPTCHAs are never typed. "Stop the browser" stops it at once and leaves the window open.

| Tool | What it does | Say | Tier |
| --- | --- | --- | --- |
| `browser_open` | Opens a site from the browser list in ARVEX's own Chrome | "Open Upwork in your browser" | safe |
| `browser_read` | Reads the page's fields, buttons and text, with saved secrets hidden | "What does this form ask for?" | safe (what you do next gets bumped) |
| `browser_fill` | Fills fields by their labels, one batch per form, from what you said | "Fill this form: title Logo design, rate thirty dollars" | safe (a yes after a read) |
| `browser_select` | Picks an option from a drop-down list | "Pick Sri Lanka for the country" | safe (a yes after a read) |
| `browser_click` | Presses a button by its name | "Press save draft" | depends on arguments: confirm for every button (also asked again when the button actually found has another name), safe only for view-only buttons such as show more, next page or close |
| `browser_screenshot` | A picture of the page for Claude to look at | "What does the page look like?" | safe |
| `flow_clips` | Not a tool Claude can call: the spoken yes behind "make the clips" (#1109). ARVEX reads back the plan (clips, credits, credits left) and makes no clip, and spends no Flow credit, without it | "Make the clips for the storyboard", then "go ahead" | confirm |

### Messages and email

The email tools are not connected to a mail account yet, so ARVEX can't run them.

| Tool | What it does | Say | Tier |
| --- | --- | --- | --- |
| `message_me` | Sends a short Telegram message to your own phone | "Message me when you're done" | safe |
| `phone_action` | Asks your iPhone's Siri Shortcut to text, call, set a reminder, an alarm or a timer, open an app, get directions in Maps or turn Do Not Disturb on or off. Only from "Hey Siri, ARVEX"; a text or call is read back and sent only after your yes. Nothing runs on the PC. Needs `ARVEX_PHONE=on` | "Hey Siri, ARVEX, text Mum on my way" | safe |
| `send_to_contact` | The gate for texting, calling or emailing a person from your contacts. Not offered to Claude yet: it checks the send for the contacts feature | "Text Sam I'm on my way" | confirm |
| `email_unread` | Counts and summarises unread mail | "Any new email?" | safe |
| `email_read` | Reads one email | "Read the one from Sam" | safe |
| `email_send` | Sends one email | "Email Sam, I'll be ten minutes late" | depends on arguments: confirm for someone in your contacts, strong for any other address |
| `email_draft` | Saves an email as a draft without sending | "Draft an email to Sam" | confirm |

The email tools work once a mail account is connected ([VOICE_COMMANDS.md](VOICE_COMMANDS.md), Email).

### Camera and screen

| Tool | What it does | Say | Tier |
| --- | --- | --- | --- |
| `look_at_screen` | Takes one screenshot of one screen, then forgets it: the screen you name, else the one with the window you're using (never the face screen), else the main display | "What's on my screen?", "what's on screen 3?" | safe |
| `look_through_camera` | Takes one webcam photo, then forgets it. The camera is off until you turn it on | "What am I holding?" | safe |

### Claude Code

| Tool | What it does | Say | Tier |
| --- | --- | --- | --- |
| `claude_code_task` | Hands a coding task to Claude Code in one of your named projects, in the background. It reads the task back first and speaks a short summary when it ends. It never pushes or commits. A later task in the same project carries on the same conversation ("Carry on with Claude Code in arvex: ...") | "Ask Claude Code to fix the failing test in ARVEX" | confirm (strong once ARVEX read outside text this turn) |
| `claude_code_fresh` | Makes the next Claude Code task in a project start a new conversation. Only forgets an id ARVEX keeps in memory | "Start fresh with Claude Code in ARVEX" | safe |
| `create_office_ticket` | Creates a ticket on the office's Gitea server. Only the voice command uses it, to ask; Claude is never given it | "Create a ticket: captions flicker" | confirm |

### YouTube

| Tool | What it does | Say | Tier |
| --- | --- | --- | --- |
| `post_youtube_replies` | Posts the comment replies you kept, after reading each draft to you. Only the voice command uses it; Claude can't. Spam and rude comments are never answered | "Any new comments?", then "send those replies" | confirm |

### Timers, reminders and jobs

| Tool | What it does | Say | Tier |
| --- | --- | --- | --- |
| `set_timer` | Starts a countdown | "Set a timer for 10 minutes" | safe |
| `set_alarm` | Sets a wake-up alarm | "Wake me at 7" | safe |
| `timers_left` | Says how long is left | "How long is left?" | safe |
| `cancel_timer` | Cancels a timer or alarm | "Cancel the pasta timer" | safe |
| `add_reminder` | Adds a reminder that survives a restart | "Remind me to call the bank tomorrow at 10" | safe |
| `list_reminders` | Reads your reminders | "What are my reminders?" | safe |
| `cancel_reminder` | Cancels a reminder | "Cancel the bank reminder" | safe |
| `snooze_reminder` | Snoozes a reminder | "Snooze that for ten minutes" | safe |
| `lists` | Shopping, to-do and other named lists | "Add milk to the shopping list" | safe |

### ARVEX's own settings

| Tool | What it does | Say | Tier |
| --- | --- | --- | --- |
| `about_arvex` | Looks up its own settings, changelog, roadmap, docs and code | "What can you do?", "How does the wake word work?" | safe |
| `set_face` | Changes its face | "Change your face" | safe |
| `set_theme` | Changes its screen colours to a named theme, or back to normal | "Make your colours blue and purple" | safe |
| `set_voice` | Changes its speaking voice | "Use the next voice" | safe |
| `set_screens` | Chooses all screens or just one | "Use all my screens" | safe |
| `set_captions` | Shows or hides captions | "Turn captions on" | safe |
| `set_layout` | Switches the face between the desk and TV layouts for the session | "TV mode" | safe |
| `set_clock` | Keeps the clock on screen, or lets it fade with the HUD | "Pin the clock" | safe |
| `set_brain_source` | Turns the API, the Max plan or free models off (never the last brain for live chat). Turning one on needs your own spoken words | "Stop using the Max plan" | safe |
| `console` | Shows or hides the green console | "Show the console" | safe |
| `sleep` | Goes to sleep until the wake word | "Go to sleep" | safe |
| `interruptions` | Lets you talk over it, or not | "Turn interruptions off" | safe |
| `opening_music` | Changes or switches off the startup music | "Next opening music" | safe |
| `memory_page` | Opens or closes the memories page | "Show my memories" | safe |

## Turning an ability off

Two ways, and both apply to a tool wherever it comes from (built in or a skill).

**Switch one off for good.** Leave it out of `ARVEX_TOOLS_ENABLED` in `.env`. Unset means every tool, a comma list means only those, and an empty value means none. To keep ARVEX to weather, timers and memory only:

```
ARVEX_TOOLS_ENABLED=get_weather,set_timer,set_alarm,timers_left,cancel_timer,remember,forget_memory
```

Claude is no longer offered the others, so it can't call them. Restart ARVEX after changing `.env`.

**Make one ask first.** Copy `permissions.toml.example` to `permissions.toml` (git-ignored, next to `.env`) and raise its tier. To make "open Chrome" ask for a yes every time:

```toml
[tools]
open_app = "confirm"
```

Tiers are `safe`, `confirm`, `strong` and `blocked`; a tier lower than the built-in one is ignored. See [permissions.toml.example](../permissions.toml.example).

## Kill switch

Any of these stops everything at once:

- Say **"Arvex, stop"**, **"stop everything"** or **"emergency stop"**. A bare "stop" without "Arvex" only stops ARVEX talking.
- Press **Ctrl+Alt+Esc** (`ARVEX_STOP_HOTKEY`).
- Click the **Stop** button on the face, or in the iPhone app.

It cancels every running job (including a running command), then pauses all tools: no new tool call starts, and web search and page reading are not offered to Claude. ARVEX says "Stopped. Tools are paused until you say resume." Talking still works; it just can't act. The pause is never saved, so a restart begins with tools on.

**Resume.** Say **"resume"** or **"resume tools"** at the PC. A phone can stop the tools but cannot turn them back on ([IPHONE.md](IPHONE.md)).

More on stopping: [VOICE_COMMANDS.md](VOICE_COMMANDS.md#stopping-arvex). The short feature list is in the [README](../README.md#what-arvex-can-do).

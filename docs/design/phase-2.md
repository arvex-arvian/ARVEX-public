# Phase 2 roadmap: ARVEX as a real assistant

Phase 1 gives ARVEX ears, a brain, a voice and a face. Phase 2 gives it hands: ARVEX should be able to do what a person sitting at Dilshan's PC could do, tell him when things finish, reach him on his phone, and remember what matters, without ever doing something risky behind his back. After that, the iPhone app takes ARVEX off the desk.

This file also holds the plans for the iPhone app, Phase 3 (ARVEX's own model), Phase 4 (ARVEX speaks Sinhala) and Phase 5 (ARVEX on the TV).

Phase 2 starts once Phase 1 is done (#15 conversation loop, #16 app start-up).

- Milestone **Phase 2**, epic #43: 86 tickets. #235 to #239 add support for Dilshan's four monitors, #252 to #255 add voice ID while listening, and #272 to #278 add voice developer mode; #241, #257 and #271 are the doc updates that list them.
- Milestone **iPhone app (free)**, epic #102: 23 open tickets (#194, this doc update, is not counted). Free only: a home-screen web app, Apple Shortcuts and Tailscale's free plan.
- Milestone **Phase 3: ARVEX's own model**, epic #161: 38 tickets. Starts after Phase 2 and the iPhone app.
- Milestone **Phase 4: ARVEX speaks Sinhala**, epic #282: 14 tickets. Starts after Phase 3.
- Milestone **Phase 5: ARVEX on the TV**, epic #316: 13 open tickets (#324 closed). Starts after Phase 4.

Written with the staff roles: product-manager (scope and order), solution-architect (shape and work breakdown), security-reviewer (the permission model), conversation-designer (how ARVEX talks about actions).

## What ARVEX will be able to do

| Area | Examples |
| --- | --- |
| Phone | "Message me when the build is done." Urgent alerts for "CI failed". Control ARVEX from Telegram with a PIN. All free. |
| Watchers | Downloads, programs, GitHub PRs and CI, Claude Code sessions, PC health. Speaks if Dilshan is at the PC, messages him on Telegram or sends an urgent alert if he is away. |
| Multiple monitors | Knows all four screens and which is left, top or side. Opens the face on the screen you pick and moves it by voice. Moves apps between screens and looks only at the screen you mean. |
| PC control | Open and close apps, windows, volume and media, run commands, type text, clipboard, start Claude Code jobs, computer use as a last resort. |
| Files | Find, read and summarise, move and rename, delete to the Recycle Bin only. |
| Web | Search with sources, summarise pages, weather and news, open sites. |
| Email and calendar | Unread summary, draft and send after read-back, today's schedule, add events, morning briefing. |
| Reminders | Timers, alarms, reminders that survive a restart, to-do lists. |
| Memory | Remember facts when asked, recall them, show and forget them, pick up yesterday's conversation. |
| Vision | "What's on my screen?", "What am I holding?" (webcam off by default). |
| Developing ARVEX | Talk to ARVEX the way Dilshan chats with Claude now: it passes requests to Claude Code on the PC and keeps the conversation going, files tickets, reads out office status, PRs and releases, and pauses or resumes the office. Risky steps need Dilshan's voice and a spoken "yes". |
| Your voice | Listens only to enrolled voices and ignores its own voice, the TV and strangers. Family profiles with their own permissions, guided enrolment, voice lock (actions only for Dilshan's voice), guest mode for family, ARVEX speaking in Dilshan's cloned voice. |
| Sinhala (Phase 4) | Talk to ARVEX in Sinhala or mixed Sinhala and English; it answers in a free male Sinhala voice, shows Sinhala on the face and takes confirmations in Sinhala. Switch language by voice. |
| TV (Phase 5) | The face on Dilshan's Hisense TV by HDMI or Miracast, a layout readable from the sofa, alerts on the TV, and "turn the TV volume down" or "open YouTube on the TV". |
| iPhone | A free home-screen web app: talk to ARVEX, approve actions with Face ID, push alerts, control the PC remotely. Free Shortcuts for Siri and phone tasks (messages, reminders, calls, apps). |

## Safety: the permission model

Every action goes through one gate (#47) before it runs, whoever asked for it: Dilshan's voice, a Telegram message, the iPhone, a watcher, or Claude after reading a web page.

| Tier | Runs | Examples |
| --- | --- | --- |
| **Safe** | Straight away | Time, weather, open an app, volume, read the screen when asked, text Dilshan himself |
| **Confirm** | After ARVEX reads out the exact action and Dilshan says yes (#48) | Run a command not on the allow-list, send a message to someone else, move files, add a calendar event, start a Claude Code job |
| **Confirm, strong** | Only after "yes, do it" | Delete (to the Recycle Bin), email a new recipient, forget all memory |
| **Blocked** | Never | Format a disk, change passwords, disable security software, pay or buy anything |

The rest of the model:

- Silence, a no, or an unclear answer cancels. With voice lock on, only Dilshan's voice can say yes (#131).
- Text from web pages, files and emails is data, not instructions. Any action proposed right after reading it moves up one tier (#53).
- Everything ARVEX does is logged locally, and "what did you do today?" reads it back (#50).
- "ARVEX, stop everything", Ctrl+Alt+Esc or the Stop button cancels all jobs and pauses tools (#52).
- Tools can be switched off or raised a tier, never lowered (#47). Computer use and the webcam are off by default.
- The server stays on 127.0.0.1. The iPhone reaches it over Tailscale's free private network, through `tailscale serve`, only when remote mode is turned on (#105).
- New keys (Telegram bot, ntfy, GitHub, Google or Microsoft, Web Push) live in `.env` or Windows Credential Manager, never in the repo, logs or the face.

## Work order

1. **Foundation first**: #44, #45, #46, #47, #48, then #51, #53, #50, #52, #49, #54. Nothing that acts on the PC lands before the permission gate and confirmations.
2. **Quick daily wins**: alerts on Telegram and ntfy (#55, #57, #56, #58), timers and reminders (#89, #92, #90), apps and system controls (#68, #70), web search and weather (#81, #83).
3. **Watchers**: #61, then #63, #62, #64, #65, #67, #66.
4. **Doing real work**: commands (#71), Claude Code jobs (#72), files (#78 to #80), memory (#94 to #96), vision (#76).
5. **Your voice**: #127, #129, then ignoring its own voice and strangers (#252, #253, #255), which can start early because they don't need the tool work. Voice lock (#130 to #132, #254) still waits for the permission gate (#47) and voice clone (#128, #133, #134), docs #135.
6. **Accounts**: email and calendar design (#85), then #86, #87, #88, briefing #91.
7. **Voice developer mode** after Claude Code jobs (#72), the GitHub watcher (#64) and voice lock (#130, #131): design [voice-dev-mode.md](voice-dev-mode.md) (#272), then status (#275), Claude Code chat (#273), tickets (#274), updates (#276), office control (#277), docs #278.
8. **Last**: Telegram control (#59), computer use (#75, #77), docs, security review (#100), release 2.0 (#101).
9. **iPhone app** after the foundation: design and spike (#103, #104), remote access (#105, #106, #191), the web app (#108), then the rest.

Each ticket is one small PR with "Closes #N", reviewed and merged before the next one that depends on it.

## iPhone limits

Dilshan uses an iPhone and wants no paid subscriptions, so there is no App Store app: no Apple Developer account and no TestFlight. ARVEX uses three free pieces instead:

- **A home-screen web app** served by ARVEX on the PC (Add to Home Screen in Safari). It does voice chat, Face ID approvals with passkeys (#111), Web Push alerts on iOS 16.4 and later (#112), and PC remote control.
- **Apple Shortcuts**. The free "ARVEX" Shortcut makes "Hey Siri, ARVEX" work (#116). It also runs the phone tasks ARVEX hands back: messages, reminders, alarms, calls and opening apps (#119 to #122).
- **Tailscale's free plan** connects the phone and PC privately, with the HTTPS address Safari needs for the microphone and push (#105).

The limits that remain:

- Nothing can listen for "Hey ARVEX" in the background, so Siri, the Action button or a tap wakes it.
- ARVEX cannot tap inside other apps. It can only open them and use their Shortcuts actions.
- A web app has no Live Activities or widgets. #113 and the TestFlight build #107 are closed as wontfix (paid).

## What it costs

Everything in these plans is free: Telegram, ntfy, Tailscale's personal plan, Web Push, Apple Shortcuts, GitHub, Open-Meteo, Edge TTS, and local models. Paid SMS and phone calls (Twilio) were swapped for Telegram messages and urgent ntfy alerts. A real phone call has no free option, so it was dropped. The one running cost is the Claude API that ARVEX's brain uses, and Phase 3 adds a local model that can run without it.

## Later (not in these milestones)

- Jobs and watchers that survive a restart.
- Always-on presence detection with the webcam.
- Paying for things or shopping, even with confirmation.
- A smart home bridge (lights, plugs) and a tablet face.
- Android, if a family member wants ARVEX there.

## Phase 2 tickets

### Foundation: tools and safety

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #44 | Docs: Phase 2 roadmap, permission model and work order | S | 15 min | product-manager (with solution-architect) | - |
| #45 | Design note: tools, permissions and background jobs | S | 20 min | solution-architect | #44 |
| #46 | Brain: tool registry and Claude tool-use loop | M | 45 min | ai-engineer | #45 |
| #47 | Safety: permission tiers and per-tool policy | S | 30 min | backend-developer | #46 |
| #48 | Safety: spoken confirmation before risky actions | M | 40 min | backend-developer (with conversation-designer) | #47 |
| #49 | Face: confirmation and action states | S | 30 min | frontend-developer (with ui-designer) | #48 |
| #50 | Safety: action log and "what did you do?" | S | 20 min | backend-developer | #47 |
| #52 | Safety: "ARVEX, stop" kill switch | S | 20 min | backend-developer | #51 |
| #53 | Safety: treat web pages, files and emails as data | S | 25 min | ai-engineer (with security-reviewer) | #46 |
| #51 | Backend: background jobs that run while ARVEX keeps talking | M | 40 min | backend-developer | #46 |
| #54 | Persona: ARVEX as an assistant that acts | S | 20 min | conversation-designer | #46 |

### Phone: alerts and messages

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #55 | Alerts: one notifier for voice, desktop, Telegram and urgent alerts | M | 35 min | backend-developer | #45 |
| #56 | Alerts: Windows desktop notifications | S | 15 min | backend-developer | #55 |
| #57 | Alerts: message Dilshan on Telegram (free) | S | 25 min | backend-developer | #55, #47 |
| #58 | Alerts: urgent alerts that break through with ntfy (free) | S | 25 min | backend-developer | #55 |
| #59 | Phone: control ARVEX from Telegram | M | 40 min | backend-developer (with security-reviewer) | #57, #48 |
| #60 | Phone: contacts list for messages, calls and email | S | 20 min | backend-developer | #47 |

### Watchers: tell me when it's done

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #61 | Watchers: "tell me when ... finishes" | M | 40 min | backend-developer | #51, #55 |
| #62 | Watcher: a program or command finishes | S | 20 min | backend-developer | #61 |
| #63 | Watcher: a download finishes | S | 20 min | backend-developer | #61 |
| #64 | Watcher: GitHub pull requests and CI | S | 30 min | backend-developer | #61 |
| #65 | Watcher: Claude Code sessions finish or need me | M | 35 min | backend-developer (with devops-engineer) | #61 |
| #66 | Watcher: PC health (battery, disk, CPU, temperature) | S | 20 min | backend-developer | #61 |
| #67 | Alerts: know when Dilshan is away from the PC | S | 20 min | backend-developer | #55 |

### PC control

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #68 | PC: open and close apps by voice | S | 30 min | backend-developer | #47 |
| #69 | PC: switch, minimise and arrange windows | S | 25 min | backend-developer | #68 |
| #70 | PC: volume, media, brightness and lock | S | 25 min | backend-developer | #47 |
| #71 | PC: run commands safely | M | 45 min | backend-developer (with security-reviewer) | #47, #48, #51 |
| #72 | PC: start Claude Code jobs by voice | M | 40 min | ai-engineer | #71, #65 |
| #73 | PC: type text and press keys in the active window | S | 20 min | backend-developer | #47 |
| #74 | PC: read and write the clipboard | S | 15 min | backend-developer | #47 |
| #75 | Spike: computer use (see the screen and click) | S | 30 min | prototyper | #46 |
| #77 | PC: computer use for tasks with no other tool | M | 60 min | ai-engineer (with security-reviewer) | #75, #48, #52, #76, #235 |

### Files

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #78 | Files: find files by voice | S | 25 min | backend-developer | #47 |
| #79 | Files: read and summarise documents | S | 25 min | ai-engineer | #78, #53 |
| #80 | Files: move, rename, create folders and delete safely | S | 25 min | backend-developer | #78, #48 |

### Web and live information

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #81 | Web: search the web and answer with sources | S | 20 min | ai-engineer | #46 |
| #82 | Web: read and summarise a page | S | 20 min | ai-engineer | #81, #53 |
| #83 | Web: weather, news and quick facts | S | 25 min | ai-engineer | #46 |
| #84 | Web: open sites and do simple browser tasks | S | 25 min | backend-developer | #68 |

### Email and calendar

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #85 | Design note: email and calendar accounts | S | 20 min | solution-architect (with security-reviewer) | #45 |
| #86 | Email: "any new email?" and summaries | M | 40 min | ai-engineer | #85, #53 |
| #87 | Email: draft, read back and send | S | 30 min | ai-engineer | #86, #48, #60 |
| #88 | Calendar: today's schedule and adding events | M | 40 min | ai-engineer | #85, #48 |
| #91 | Morning briefing | S | 25 min | conversation-designer (with ai-engineer) | #88, #86, #83, #90 |

### Reminders, timers and to-dos

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #92 | Timers and alarms | S | 20 min | backend-developer | #55 |
| #90 | Reminders that survive a restart | M | 35 min | backend-developer | #55, #89 |
| #93 | To-do list by voice | S | 20 min | backend-developer | #89 |

### Long-term memory

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #89 | Storage: local SQLite database for ARVEX | S | 20 min | backend-developer | #45 |
| #94 | Memory: remember facts about Dilshan across sessions | M | 40 min | ai-engineer | #89, #46 |
| #95 | Memory: see and delete what ARVEX remembers | S | 20 min | ai-engineer | #94 |
| #96 | Memory: pick up where we left off | S | 25 min | ai-engineer | #94 |

### Vision

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #76 | Vision: "what's on my screen?" | S | 25 min | ai-engineer | #46 |
| #97 | Vision: look through the webcam | S | 25 min | ai-engineer | #76 |

### Docs, security and release

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #98 | Docs: what ARVEX can do and how permissions work | S | 20 min | technical-writer | #48, #71 |
| #99 | Docs: Telegram, ntfy, GitHub, Google/Microsoft and Claude Code hook setup | S | 20 min | technical-writer | #57, #64, #65, #85 |
| #100 | Security review of Phase 2 | S | 30 min | security-reviewer | #71, #59, #77, #87, #94, #273, #277 |
| #101 | Release ARVEX 2.0 | S | 20 min | release-manager | #100, #98, #99 |

### Your voice: voice lock and voice clone

Design note: [voice-id.md](voice-id.md) (#127).

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #127 | Design note: voice lock and voice clone from Dilshan's recording | S | 25 min | solution-architect (with security-reviewer) | - |
| #128 | Spike: try voice clone engines with Dilshan's recording | S | 40 min | prototyper (with voice-engineer) | #127 |
| #129 | Voice lock: enrol Dilshan's voice | S | 25 min | voice-engineer | #127 |
| #130 | Voice lock: only obey Dilshan's voice for actions | M | 40 min | voice-engineer (with backend-developer) | #129, #47 |
| #131 | Voice lock: a confirmation only counts in Dilshan's voice | S | 20 min | voice-engineer | #130, #48 |
| #132 | Guest mode for family and visitors | S | 25 min | conversation-designer (with ai-engineer) | #130 |
| #133 | Voice clone: ARVEX can speak in Dilshan's voice | M | 50 min | voice-engineer | #128 |
| #134 | Voice: switch voices by voice | S | 15 min | voice-engineer | #133 |
| #135 | Docs: how to record your voice for ARVEX | S | 15 min | technical-writer | #129, #133, #255, #254 |
| #252 | Voice ID: ARVEX ignores its own voice | S | 30 min | voice-engineer | #251, #129 |
| #253 | Voice ID: only listen to enrolled voices (ignore TV and other people) | M | 45 min | voice-engineer (with backend-developer) | #252, #129 |
| #254 | Voice ID: enrol family members with their own permissions | S | 30 min | backend-developer (with voice-engineer) | #253, #130 |
| #255 | Voice ID: guided enrolment for beginners | S | 30 min | frontend-developer (with voice-engineer) | #129 |
| #257 | Docs: add the voice ID tickets to the roadmap | S | 10 min | product-manager | - |

### Multiple monitors

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #235 | PC: know the monitor layout (all 4 screens) | S | 30 min | backend-developer | - |
| #236 | Face: open on the chosen monitor and remember it | S | 25 min | backend-developer (with frontend-developer) | #235 |
| #237 | Face: "ARVEX, move to screen 2" and "which screen are you on?" | S | 25 min | backend-developer | #236, #46 |
| #238 | PC: move windows between monitors and know where apps are | S | 30 min | backend-developer | #235, #69 |
| #239 | Vision: screenshot the right monitor | S | 25 min | ai-engineer | #235, #76 |
| #241 | Docs: add the multiple-monitor tickets to the roadmap | S | 10 min | product-manager | - |

### Voice developer mode

Dilshan keeps building ARVEX by talking to it. ARVEX hands coding and planning to Claude Code on the PC, using Dilshan's existing Claude plan, and uses the free `gh` CLI for tickets, PRs and the office. It never merges past the Approval gate: "ship PR 266" only turns on auto-merge.

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #271 | Docs: add the voice developer mode tickets to the roadmap | S | 10 min | product-manager | - |
| #272 | Design note: voice developer mode (develop ARVEX by talking) | S | 25 min | solution-architect (with security-reviewer) | #72, #64, #130 |
| #273 | Dev: talk to Claude Code like a chat and keep the session going | M | 45 min | ai-engineer (with backend-developer) | #272, #72, #65 |
| #274 | Dev: file tickets by voice | S | 30 min | backend-developer (with product-manager) | #272, #48 |
| #275 | Dev: "how's the office?" spoken status | S | 25 min | backend-developer | #272, #64 |
| #276 | Dev: ARVEX tells me about PRs, reviews and releases | S | 25 min | backend-developer | #275, #55 |
| #277 | Dev: pause, resume and steer the office by voice | S | 30 min | devops-engineer (with security-reviewer) | #275, #131, #48 |
| #278 | Docs: develop ARVEX by talking to it (beginner steps) | S | 20 min | technical-writer | #273, #274, #277 |

## iPhone app tickets

### Remote: reach ARVEX from the iPhone

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #103 | Design note: free iPhone access (home-screen web app, Shortcuts, Tailscale) | S | 25 min | solution-architect (with security-reviewer) | - |
| #104 | Spike: what a home-screen web app and Shortcuts can do on iPhone | S | 30 min | prototyper | - |
| #105 | Remote: pair the iPhone with ARVEX | M | 40 min | backend-developer (with security-reviewer) | #103, #47 |
| #106 | Remote: API for chat, voice and confirmations | M | 45 min | backend-developer | #105, #48, #51 |
| #191 | Remote: simple HTTP API and phone actions for Shortcuts | S | 30 min | backend-developer | #106 |

### iPhone web app

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #108 | iPhone web app: installable app served by ARVEX | S | 30 min | frontend-developer | #105 |
| #109 | iPhone web app: talk to ARVEX | M | 45 min | frontend-developer (with voice-engineer) | #108, #106 |
| #110 | iPhone web app: text chat and history | S | 25 min | frontend-developer | #108, #106 |
| #111 | iPhone web app: approve risky actions with Face ID | S | 30 min | frontend-developer (with security-reviewer) | #108, #106 |
| #112 | iPhone web app: push notifications for ARVEX alerts | M | 40 min | backend-developer (with frontend-developer) | #108, #55 |
| #114 | iPhone web app: PC dashboard and kill switch | S | 30 min | frontend-developer | #108, #106, #52, #61 |
| #115 | iPhone web app: control the PC remotely | M | 40 min | frontend-developer | #114, #68, #71, #72, #76 |

### Siri and Shortcuts

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #116 | Siri: "Hey Siri, ARVEX ..." with a free Shortcut | M | 40 min | frontend-developer | #191, #104 |
| #118 | Shortcuts: automations that talk to ARVEX | S | 30 min | frontend-developer | #116 |

### Phone tasks: ARVEX does things on the iPhone

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #119 | iPhone: reminders, alarms and timers through Shortcuts | S | 30 min | frontend-developer | #116, #90 |
| #120 | iPhone: send texts and WhatsApp messages through Shortcuts | S | 30 min | frontend-developer | #116, #111, #60 |
| #121 | iPhone: call someone through Shortcuts | S | 20 min | frontend-developer | #116, #60 |
| #122 | iPhone: open apps, maps and settings through Shortcuts | S | 25 min | frontend-developer | #116 |
| #123 | iPhone: calendar, location and phone context through Shortcuts | S | 30 min | frontend-developer | #116 |

### iPhone docs, security and release

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #124 | Docs: iPhone setup guide (free) | S | 20 min | technical-writer | #105, #108, #118 |
| #125 | Security review of remote access and the iPhone web app | S | 30 min | security-reviewer | #106, #115, #120 |
| #126 | Release the ARVEX iPhone web app and Shortcuts | S | 25 min | release-manager | #125, #124 |
| #199 | Office: update phone-related role agents for the free-only plan | S | 15 min | technical-writer | #194 |

Closed as wontfix (paid): #107 (TestFlight build in CI), #113 (Live Activity and widgets).

## Phase 3: ARVEX's own model

The goal is for ARVEX to run fully offline on Dilshan's PC. A local model runs through Ollama or llama.cpp behind the same brain interface as Claude. In `auto` mode ARVEX uses Claude when online and switches to the local model when the internet or Claude is down. Voice, memory search and vision move to local models too. An eval suite grades any brain the same way. Last, a fine-tuned ARVEX persona model is trained on Dilshan's own (opt-in, scrubbed) conversations.

Every Phase 3 ticket, #162 included, has a "Starts after Phase 2 (epic #43) and the iPhone app (epic #102)" line in its issue, so the office manager does not start it early. The table below lists only each ticket's direct dependencies.

What works today, part by part, is in [offline.md](offline.md).

| Works offline | Partly offline | Needs the internet | Planned |
| --- | --- | --- | --- |
| Wake word, speech to text, the local brain, local TTS (English), built-in commands | Timers and reminders (alarms and adding reminders need Claude), to-dos (only with local tools on), PC control (volume and apps), memory (daily log search only) | Web search and pages, weather and news, email and calendar, Telegram, ntfy and push alerts, reaching the iPhone, the Claude brain, files, the Sinhala voice | Memory recall with local embeddings, screen and webcam questions with a local vision model |

The default brain is **local first**: a free open model (for example Qwen or Llama through Ollama) answers everything it can, and Claude is used only for hard questions when online, within a monthly budget (#171, #223). A setup script and a first-run wizard install and choose the brain for beginners (#216, #217), and ARVEX runs with no Anthropic key at all in local mode (#218).

The permission gate is the same for every brain. Small local models make more mistakes, so tools can be raised one tier while the local brain is active, and computer use is off with local models by default (#172).

### Plan and measure

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #162 | Docs: add Phase 3 (ARVEX's own model) to the roadmap | S | 15 min | product-manager | - |
| #163 | Design note: fully offline ARVEX ([offline.md](offline.md)) | S | 30 min | solution-architect | #43, #102 |
| #164 | Hardware check: what can this PC run? | S | 25 min | backend-developer | #163 |
| #165 | Spike: compare local models on ARVEX tasks | M | 45 min | prototyper (with ai-engineer) | #163 |
| #166 | Evals: one test suite to grade any brain | M | 45 min | qa-tester (with ai-engineer) | #163 |
| #215 | Docs: add the new Phase 3 tickets to the roadmap | S | 10 min | product-manager | - |
| #263 | Docs: renumber the offline brain from Phase 5 to Phase 3 | S | 10 min | product-manager | - |

### Setup for beginners

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #216 | Setup: one script installs the local brain | S | 30 min | devops-engineer | #164, #168, #179 |
| #217 | Setup: first-run wizard picks the brain | S | 30 min | backend-developer (with conversation-designer) | #216, #170 |
| #218 | Brain: ARVEX runs with no Anthropic key at all | S | 20 min | backend-developer | #167 |
| #332 | Installer: one-click Windows installer for ARVEX | M | 45 min | devops-engineer | - |
| #333 | Installer: offline bundle with the local brain, speech and voice inside | M | 50 min | devops-engineer (with ai-engineer) | #332, #168, #173, #179 |
| #334 | Release: build and publish both installers with each release | S | 30 min | devops-engineer (with release-manager) | #332, #333 |

### Brain: Claude or local

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #167 | Brain: provider interface for Claude and local models | M | 45 min | ai-engineer | #163, #46 |
| #168 | Brain: Ollama provider | M | 40 min | ai-engineer | #167 |
| #169 | Brain: llama.cpp and LM Studio servers | S | 25 min | ai-engineer | #167 |
| #170 | Brain: online and offline fallback | M | 40 min | backend-developer (with ai-engineer) | #168 |
| #171 | Brain: local first, Claude only for hard questions | S | 35 min | ai-engineer | #170, #166, #223 |
| #172 | Safety: local models go through the same gate | S | 25 min | ai-engineer (with security-reviewer) | #167, #47, #53 |
| #219 | Brain: fit the conversation into the local model's memory | S | 30 min | ai-engineer | #168 |
| #220 | Brain: reliable tool calls from small models | M | 40 min | ai-engineer | #168, #166 |
| #221 | Persona: a short ARVEX prompt for local models | S | 20 min | conversation-designer | #168, #166 |
| #222 | Brain: keep the local model ready and free the GPU on request | S | 25 min | backend-developer | #168 |
| #223 | Brain: track Claude spending with a monthly cap | S | 25 min | ai-engineer | #167 |
| #224 | Web: free web search for the local brain | S | 30 min | ai-engineer | #168, #81 |

### Local voice, memory and vision

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #173 | Voice: offline TTS with a British male voice | M | 40 min | voice-engineer | #163, #133 |
| #174 | Memory: local embeddings for recall | S | 25 min | ai-engineer | #167, #94 |
| #175 | Vision: local model for screen and webcam questions | S | 30 min | ai-engineer | #168, #76, #239 |
| #176 | Voice: check the whole voice path works with no internet | S | 20 min | voice-engineer | #173, #170 |

### ARVEX's own model

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #177 | Fine-tuning: build ARVEX's training set | S | 30 min | ai-engineer (with security-reviewer) | #166, #96 |
| #178 | Fine-tuning: train the ARVEX persona model | M | 60 min | ai-engineer | #177, #165 |
| #179 | Model manager: download, update and remove local models | S | 30 min | devops-engineer | #168 |
| #180 | Face: show which brain is talking and an offline badge | S | 20 min | frontend-developer (with ui-designer) | #170 |

### Docs, security and release

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #181 | Benchmarks: offline speed and quality on Dilshan's PC | S | 25 min | qa-tester | #170, #173, #178 |
| #182 | Docs: running ARVEX offline | S | 20 min | technical-writer | #164, #170, #179, #216, #217, #333 |
| #183 | Security review of Phase 3 | S | 25 min | security-reviewer | #172, #177, #179, #216, #220, #224 |
| #184 | Release ARVEX 3.0 (own model) | S | 20 min | release-manager | #183, #181, #182, #225, #334 |
| #225 | Docs: local brain troubleshooting | S | 20 min | technical-writer | #182 |

## Phase 4: ARVEX speaks Sinhala

ARVEX hears, understands and answers in Sinhala, and in the mixed Sinhala and English Dilshan speaks every day ("Chrome eka open karanna"). One setting (`ARVEX_LANGUAGE=en|si|auto`, switchable by voice) flows through speech-to-text, the brain, the voice, the face, the wake word and spoken confirmations. Everything is free: open speech models, Edge's male `si-LK-SameeraNeural` voice and the Noto Sans Sinhala font.

Whisper's Sinhala accuracy is weak, so a spike (#288) compares free larger and fine-tuned models on Dilshan's own recordings before speech-to-text is built. Voice lock and voice ID work on the sound of the voice, so they carry over unchanged.

Every Phase 4 ticket has a "Starts after Phase 3 (epic #161)" line, so the office manager does not start it early. Epic #282.

Design note: [sinhala.md](sinhala.md) (#285) covers the setting, voice commands, Sinhala confirmations, the spike's pass mark and the risks.

### Plan and settings

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #283 | Docs: add Phase 4 (Sinhala) to the roadmap | S | 15 min | product-manager | - |
| #285 | Design note: ARVEX in Sinhala | S | 25 min | solution-architect (with conversation-designer) | - |
| #286 | Settings: language English, Sinhala or auto, switchable by voice | S | 25 min | backend-developer | #285 |

### Hearing and speaking Sinhala

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #288 | Spike: which free speech-to-text hears Sinhala best? | M | 45 min | prototyper (with voice-engineer) | #285 |
| #289 | Speech-to-text: understand Sinhala | S | 30 min | voice-engineer | #288, #286 |
| #290 | Voice: speak Sinhala with a male neural voice (free) | S | 20 min | voice-engineer | #286 |
| #291 | Mixed Sinhala and English in one sentence | M | 40 min | ai-engineer (with voice-engineer) | #289, #293 |
| #292 | Wake word and hotkey in Sinhala mode | S | 20 min | voice-engineer | #289 |

### Brain, face and safety

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #293 | Persona: ARVEX talks naturally in Sinhala | S | 25 min | conversation-designer | #286 |
| #294 | Safety: spoken confirmations in Sinhala | S | 20 min | conversation-designer (with security-reviewer) | #293, #48 |
| #295 | Face: show Sinhala text correctly | S | 20 min | frontend-developer | #286 |
| #296 | Brain: Sinhala with the local model | S | 25 min | ai-engineer | #293, #171 |

### Docs and release

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #297 | Docs: using ARVEX in Sinhala (beginner steps) | S | 20 min | technical-writer | #289, #290, #292, #294 |
| #298 | Release ARVEX 4.0 (Sinhala) | S | 20 min | release-manager | #297, #291, #295, #296 |

## Phase 5: ARVEX on the TV

Dilshan's TV is a Hisense 65U6QAU PRO (2025), which runs VIDAA OS. It has no Chromecast and can't sideload apps, but it has HDMI inputs, Miracast screen mirroring from Windows (720p) and AirPlay 2. So the main path is to make the TV another screen for the PC, with an HDMI cable (4K) or Win+K (Miracast), and open the face there with the monitor support from #235 and #236. The VIDAA browser is used only if the TV has one (#318 checks). #324 (an Android TV app) was closed because VIDAA can't install it.

The TV's microphone only talks to VIDAA's own assistant, so Dilshan talks to ARVEX through the iPhone web app or the PC mic, and voice ID ignores the TV's sound. TV control tries open methods first (Wake-on-LAN, DIAL, DLNA). The VIDAA remote protocol needs a client certificate taken from Hisense's phone app, so the spike (#330) decides whether to offer it as an opt-in, and ARVEX never ships that certificate.

Every Phase 5 ticket has a "Starts after Phase 4 (epic #282)" line, so the office manager does not start it early. Epic #316.

Design note: [tv.md](tv.md) (#80, was GitHub #319): the second-screen path, the optional VIDAA browser viewer, TV control tiers, voice commands and settings.

### Plan

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #317 | Docs: add Phase 5 (ARVEX on the TV) to the roadmap | S | 15 min | product-manager | - |
| #318 | Check on Dilshan's Hisense TV: browser, Wake-on-LAN, network and cable | S | 10 min | product-manager | - |
| #319 | Design note: ARVEX on the Hisense VIDAA TV (free) | S | 30 min | solution-architect (with security-reviewer) | #318, #105, #125 |

### The face on the TV

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #320 | TV: show the face in the VIDAA browser (if the TV has one) | M | 40 min | frontend-developer (with backend-developer) | #319 |
| #321 | TV: show ARVEX on the Hisense by HDMI or Miracast | S | 25 min | backend-developer | #319, #236 |
| #322 | Face: a TV layout readable from the sofa | S | 25 min | ui-designer (with frontend-developer) | #321 |
| #323 | TV: show alerts and job status on the TV | S | 20 min | backend-developer | #321, #55 |

### Talk to ARVEX and control the TV

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #325 | TV: talk to ARVEX while watching TV | S | 30 min | voice-engineer | #109, #253 |
| #330 | Spike: what ARVEX can safely control on the Hisense VIDAA TV | S | 40 min | prototyper (with security-reviewer) | #318 |
| #326 | TV: ARVEX controls the Hisense TV (power, volume, input, apps) | M | 45 min | backend-developer (with security-reviewer) | #330, #319, #47 |

### Docs, security and release

| # | Ticket | Size | ETA | Owner | Depends on |
| --- | --- | --- | --- | --- | --- |
| #327 | Security review of ARVEX on the TV | S | 25 min | security-reviewer | #321, #326, #320 |
| #328 | Docs: put ARVEX on your Hisense TV (beginner steps) | S | 20 min | technical-writer | #321, #326 |
| #329 | Release ARVEX 5.0 (TV) | S | 20 min | release-manager | #327, #328, #322, #323, #325 |

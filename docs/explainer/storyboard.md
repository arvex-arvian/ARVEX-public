# ARVEX explainer: storyboard (v1)

The script for the beginner video in issue #1494: how the office builds ARVEX, what happens when Dilshan says "ARVEX, do this" (with and without the internet), and a tour of ARVEX HQ.

- **Style:** waits for Dilshan's pick from [preview_v1.html](preview_v1.html) (A Blueprint, B Hologram or C Storybook).
- **Length:** 41 scenes of 5 to 8 seconds, 4 minutes in all.
- **Sound:** captions only for now. One caption per scene, at most 15 words.
- **Files:** every render gets a new name (`arvex-explainer_v1.mp4`, then `_v2`, ...). Nothing is overwritten.
- **Words:** no unexplained short forms. "Ticket" is a written request, "pull request" is a proposed change, "HQ" is ARVEX's headquarters page.
- **Facts from:** `docs/automation.md`, `docs/office-runbook.md`, `docs/ARCHITECTURE.md`, `docs/LOCAL_BRAIN.md`, `docs/VOICE_COMMANDS.md` and `dashboard/hq/`.

## Opening

| # | Sec | On screen | Caption |
| --- | --- | --- | --- |
| 0.1 | 6 | ARVEX's face lights up on a dark screen. Title: "How ARVEX works". | ARVEX is a voice assistant that lives on Dilshan's Windows PC. |
| 0.2 | 5 | Three cards slide in: "The office", "Talking to ARVEX", "The HQ page". | Three parts: who builds it, how it answers, and where to check on it. |

## Part 1: The office that builds ARVEX

The office is a team of AI helpers, each with one job. They pass work along by writing comments.

| # | Sec | On screen | Caption |
| --- | --- | --- | --- |
| 1.1 | 7 | A note card: "Make the face pulse with ARVEX's voice", dropped into a box. | It starts with a ticket: a short written request for something new. |
| 1.2 | 7 | A manager figure hands the card to a planner, who adds a checklist. | A planner writes down exactly what "done" means, as a checklist. |
| 1.3 | 7 | A developer at a desk builds the change, then wraps it as a parcel labelled "proposed change". | A developer builds it and sends a proposed change, called a pull request. |
| 1.4 | 7 | A row of small machines (test runners) light up green one by one. | Test machines run every automatic check on the new code. |
| 1.5 | 7 | Three reviewers look at the parcel: magnifier (code), padlock (safety), clipboard (testing). | Three reviewers check the code, its safety, and that it really works. |
| 1.6 | 5 | A red note goes back to the developer, who fixes it and sends it again. | If a reviewer finds a problem, the developer fixes it first. |
| 1.7 | 7 | An approver stamps "APPROVE" on the parcel. | The approver gives the final yes. Nothing goes in without it. |
| 1.8 | 7 | The Delivery Lead's merge line: approved parcels move one by one into the main box. | The Delivery Lead's merge line adds approved, green changes to ARVEX. |
| 1.9 | 7 | A gift box labelled with a version number, then an arrow to Dilshan's PC. | A release bundles the new changes into a version Dilshan can install. |

## Part 2: "ARVEX, do this"

Each scene shows a small "works offline" badge (a plug with a tick) or "needs the internet" badge (a cloud).

| # | Sec | On screen | Caption | Offline? |
| --- | --- | --- | --- | --- |
| 2.1 | 7 | The face asleep and dim. A microphone icon with a lock on the PC. | ARVEX waits quietly. Nothing leaves the PC until you say its name. | works offline |
| 2.2 | 7 | Dilshan says "ARVEX, what's on my shopping list?". A hotkey and a mouse click are shown too. | Say "ARVEX", press the hotkey, or click the face to start. | works offline |
| 2.3 | 5 | The face switches to listening; sound bars follow the voice. | The face shows it is listening until you stop talking. | works offline |
| 2.4 | 7 | Sound waves enter the PC and come out as typed words. | Your speech becomes text on the PC itself, with no internet. | works offline |
| 2.5 | 7 | A small signpost: "simple command" to a toolbox, "question" to a brain. | Simple commands, like timers, volume or opening apps, run straight away. | works offline |
| 2.6 | 7 | The question goes up to a cloud labelled Claude; the face shows thinking. | Other questions go to Claude, a smart AI on the internet. | needs the internet |
| 2.7 | 7 | The cloud is crossed out; a small brain on the PC answers instead. | No internet or no Claude? A free brain on the PC can answer. | works offline (once set up) |
| 2.8 | 7 | The reply text turns into a voice wave; the face speaks. | ARVEX speaks the answer, sentence by sentence, as it arrives. | works offline (backup voice) |
| 2.9 | 7 | Two voices: "Edge voice" with a cloud, "backup voice" on the PC. | The best voice needs the internet. A backup voice on the PC works without. | both |
| 2.10 | 5 | After the reply, the face listens again for a few seconds. | ARVEX keeps listening briefly, so you can ask a follow-up. | works offline |
| 2.11 | 7 | Checklist with ticks: wake word, speech to text, lists, face, voice, sleep. Crosses: weather, email, web search. | Offline still works: lists, face, voice, sleep. Weather and email need the internet. | summary |
| 2.12 | 5 | The four faces side by side: asleep, listening, thinking, speaking. | Four looks tell you what ARVEX is doing: idle, listening, thinking, speaking. | works offline |

Notes for the render, checked against `docs/LOCAL_BRAIN.md` and `docs/ARCHITECTURE.md`:
- The wake word check and speech to text (Whisper) run on the PC. Only the question text goes to Claude.
- The free brain on the PC is Ollama. It must be set up once (`scripts/setup-local-brain.bat`). Lists, face, voice and sleep work through it offline when Dilshan lets it use tools; built-in commands (timers, volume, apps) work offline either way.
- Weather can't be checked by either brain without the internet. Email, the screen, the camera and memory always stay with Claude.
- The backup voice is Kokoro, used when the Edge voice can't be reached.

## Part 3: A tour of ARVEX HQ

HQ (headquarters) is a web page where Dilshan checks on the office. One scene per tab, in the order the tabs appear.

| # | Sec | Tab | Caption |
| --- | --- | --- | --- |
| 3.1 | 5 | (whole page) | HQ is ARVEX's headquarters page: the office at a glance, on PC or phone. |
| 3.2 | 5 | INBOX | Inbox: the things only Dilshan can do, like approving a look. |
| 3.3 | 5 | MAP | Map: every team as a glowing group around ARVEX's face. |
| 3.4 | 5 | LIVE | Live: who is working right now, what is slow, and what just finished. |
| 3.5 | 5 | JOBS | Jobs: each running or waiting test job, with its latest log lines. |
| 3.6 | 5 | CHARTS | Charts: changes merged, tickets closed and jobs run, day by day. |
| 3.7 | 5 | USAGE | Usage: how much AI time and money the office has used. |
| 3.8 | 5 | EARN | Earn: the earning projects and how far each one has got. |
| 3.9 | 5 | VIDEOS | Videos: the weekly plan for the short video channels. |
| 3.10 | 5 | TEAM | Team: who is in the office, the test machines, and the schedules. |
| 3.11 | 5 | TICKETS | Tickets: the big goals, called milestones, and how close each one is. |
| 3.12 | 5 | WATCH | Watch: ARVEX's own health, speed and cost, and any problems. |
| 3.13 | 5 | TREE | Tree: each step of the newest short video, from idea to posted. |
| 3.14 | 5 | SUMMARY | Summary: each department's work, in one short overview. |
| 3.15 | 5 | CARDS | Cards: a turning ring of cards for earnings, videos, tickets and more. |
| 3.16 | 5 | GALLERY | Gallery: your own photos framed in a room you can walk through. |
| 3.17 | 5 | DRUMS | Drums: say "ARVEX, open drum studio" on the PC to play air drums. |

## Ending

| # | Sec | On screen | Caption |
| --- | --- | --- | --- |
| 4.1 | 5 | Back to the face, which smiles and dims. Text: "Ask ARVEX anything." | That's ARVEX: built by a team, running on your PC, ready when called. |

## What must never be on screen

No passwords, keys or codes, no real phone numbers or email addresses, no private computer or server names, and no real addresses. Office screens are drawn as diagrams, not screenshots.

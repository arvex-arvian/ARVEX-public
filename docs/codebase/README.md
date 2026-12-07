# ARVEX codebase report

**Snapshot:** `main` at commit `714a777` (21 Nov 2026, 12:40), right after split round 3 finished.
Every line count in these pages is for that commit, counted per text file with
`git grep -c '' 714a777`. Binary files are not counted.

## At a glance

- **No code file in `arvex/`, `web/`, `scripts/` or `dashboard/` is over 200 lines.** The last
  one, `arvex/assistant_parts/reply.py` (259), is now 119 after #1870.
- 75 split tickets over three rounds: 74 merged. #1630 is still open, but only as the parent
  of the seven `assistant.py` stages, which are all merged.
- What is still over 200 lines sits outside the product code: see [Over 200 lines](#over-200-lines).

| Area | What it is | Files | Lines | Pages |
| --- | --- | ---: | ---: | --- |
| `arvex/` | The Python backend: voice loop, brain, skills, server | 861 | 96,315 | below |
| `web/` | The holographic face, side screens and the iPhone app | 101 | 10,407 | [web](web.md) |
| `scripts/` | Setup, office automation and helper scripts | 207 | 22,436 | [scripts](scripts.md) |
| `dashboard/` | The office dashboard and HQ pages | 56 | 5,519 | [other](docs-and-other.md) |
| `tests/` | Python tests and JS test harnesses | 465 | 118,951 | [tests](tests.md) |
| `docs/` | Guides, design notes, office docs | 575 | 10,766 | [docs and other](docs-and-other.md) |

## Folder tree

```
arvex/                  Python backend (196 top-level modules + 19 packages)
  assistant.py          The Assistant: wake, listen, think, speak (118 lines)
  assistant_parts/      The Assistant's pieces, split out as mixins
  autopilot/            Scheduled daily jobs; anything outgoing waits for an OK
  brain/                Claude, the local backup brain and tool calls
  browser/              ARVEX's own Chrome windows and their safety rules
  calls/                Phone-call safety rules and the call script writer
  config/               Settings from environment variables and .env
  freelance/            Finds and scores gigs, drafts bids
  meetingport/          Virtual camera and mic for Google Meet
  notes/                Meeting notes: capture, transcribe, summarise
  notify/               Alerts: spoken, desktop, phone push and others
  providers/            One interface for every text-reply brain
  publish/              Checks a live page matches what was approved
  shop/                 The digital-product shop: products, listings, sales
  skills/               Voice commands and tools, one skill per file plus parts
  startup/              How `python -m arvex` starts and wires everything
  tools/                Tools Claude can call, each behind one policy gate
  vault/                Password vault and the one text redactor
  watch/                Watchers and office alerts
  youtube/              Shorts and long videos: script, voice, edit, upload
    characters/         The character channel's character files
web/                    The face page, cards, side screens, usage page
  phone/                The iPhone app (home-screen web app)
  sounds/               Opening music
  youtube/scenes/       HTML scenes recorded into long videos
dashboard/              The office dashboard and HQ pages
scripts/                Setup, running and office automation scripts
  gitea/                The local Gitea server: install, backup, `gh` stand-in
  office/               The office planner and queue rules
  office-pc/            Guards and loops that run on the office PC
tests/                  Python tests and JS harnesses (no mic, speakers or keys)
docs/                   Guides, design notes and office docs
prototypes/             Throwaway spikes, never imported by arvex/
dilshans-requests/      Reports and write-ups Dilshan asked for
```

Every folder under `docs/` and `tests/`, and the root files, are in
[docs and other](docs-and-other.md) and [tests](tests.md).

## Module pages

Every module in `arvex/` has its own line, with its line count and what it does:

- Top-level modules: [part 1](arvex-top-1.md) (`__init__` to `glitches`),
  [part 2](arvex-top-2.md) (`google_oauth` to `phonecontext`),
  [part 3](arvex-top-3.md) (`reply_length` to `workbrain`). 196 files, 23,197 lines.
- Packages: [part 1](arvex-packages-1.md) (`assistant_parts` to `config`),
  [part 2](arvex-packages-2.md) (`freelance` to `shop`),
  [part 3](arvex-packages-3.md) (`startup` to `watch`). 268 files, 27,633 lines.
- `arvex/skills/`: [part 1](arvex-skills-1.md), [part 2](arvex-skills-2.md),
  [part 3](arvex-skills-3.md), [part 4](arvex-skills-4.md). 294 files, 33,629 lines.
- `arvex/youtube/`: [part 1](arvex-youtube-1.md), [part 2](arvex-youtube-2.md). 103 files, 11,856 lines.
- `web/`: [web](web.md). `scripts/`: [scripts](scripts.md).

## Over 200 lines

Non-test code files above 200 lines, anywhere in the repo:

- `.github/actions/role/office_model.py` (222): picks the model for an office role run.
  It sits with the workflows, so changing it needs Dilshan's OK.
- `prototypes/binance-bot/bot.py` (333), `prototypes/air-drums/index.html` (219),
  `prototypes/air-control/gestures.py` (205): throwaway spikes, never imported by `arvex/`.

Workflow and action settings over 200 lines (YAML, not code): `office-review.yml` (535),
`office-conflicts.yml` (428), `role/action.yml` (423), `office-revise.yml` (414), `office.yml` (328),
`role-labels.yml` (249), `office-ideas.yml` (204).

Test files over 200 lines: 235 of 465 (230 Python tests and 5 JS harnesses), not listed one by one.

Biggest files right at the limit: `arvex/youtube/render.py` (200), `arvex/publish/runsheet.py` (199),
`scripts/office_alarm.py` (199), `scripts/office_board.py` (199) and `web/phone/index.html` (198).

Not code, so not counted here: docs, `CHANGELOG.md`, `.env.example`, the `.lock` files and
everything in `dilshans-requests/`.

## Split tickets

Round 1 (#1627-#1635), round 2 (#1708-#1715) and round 3 (58 tickets, ending with #1870),
with status and PR for each: [split tickets](splits.md).

## What's left

- Close #1630: all seven `assistant.py` stages are merged and `assistant.py` is 118 lines.
- Decide on `office_model.py` (222) and the seven long workflow files: they need a workflow
  change, which only Dilshan can approve.
- Decide whether the 200-line rule covers tests: 235 test files are over it, the biggest
  `test_office_manager.py` (1,293) and `test_gitea_gh.py` (1,120).
- Keep it this way: the size guard in CI (#1722) and the reviewer rules (#1723, #1724) are open
  and wait for the freeze to lift. Several files sit at 195-200 lines and will tip over first.
- Long docs (14 pages over 200, such as `docs/VOICE_COMMANDS.md`, built from fragments) and the
  generated `.lock` files are not code and are left as they are.

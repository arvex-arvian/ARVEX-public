# ARVEX

A Jarvis-style voice assistant for one person on a Windows PC, named after Arvian.

## Phase 1 plan

1. **Wake**: a local wake word, or a hotkey.
2. **Listen**: record until the user stops talking, then speech to text.
3. **Think**: Claude, with a short persona prompt and recent context.
4. **Speak**: Microsoft Edge neural TTS, British male voice (for example `en-GB-RyanNeural`).
5. **Face**: a full-screen browser page with a holographic particle face that shows four states: idle, listening, thinking, speaking.

The Python backend runs on Windows and sends state and audio-level events to the face over a local WebSocket.

## Layout

| Path | What it is |
| --- | --- |
| `arvex/` | Python backend: core loop and state machine, audio (wake word, STT, TTS), brain (Claude client, context, tools), local server |
| `arvex/skills/` | Voice commands and tools, one file each, found automatically. New features go here, not in `assistant.py` or `main.py` |
| `web/` | The holographic face (HTML, CSS, JavaScript) |
| `tests/` | Python tests. They never need a microphone, speakers or a real API key |
| `scripts/` | Helper scripts for setup and running on Windows |
| `docs/` | Setup guide, design notes (`docs/design/`), and the AI team docs |
| `prototypes/` | Throwaway spikes, never imported by `arvex/` |
| `dilshans-requests/` | Reports, charts and write-ups Dilshan asked for (daily reports, usage investigations). Add each new one here, dated, in the subfolder that fits. A daily report adds only its `.md`/`.html` files to `daily-reports/` and leaves the README alone |

## How we build

Read [docs/engineering-handbook.md](docs/engineering-handbook.md) before writing or reviewing code: how a senior engineer works here, code conventions, the definition of done, the reviewers' severity rubric and lessons from sent-back PRs.

A new feature or skill goes in new small files in its own folder, registered by one line: see [Adding a feature without clashes](docs/engineering-handbook.md#6-adding-a-feature-without-clashes).

## Checks

Run before saying a change is done:

```bash
ruff check .
python -m pytest
```

## Rules

- Dependencies: ranges go in `requirements*.txt`; exact versions with hashes live in the `.lock` files next to them, which `python scripts/lock_requirements.py` refreshes. Change both in the same PR.
- Secrets such as `ANTHROPIC_API_KEY` come from the environment or `.env`, which is git-ignored. List new ones in `.env.example` without values.
- The local server listens on `127.0.0.1` only. No audio leaves the PC before the wake word or hotkey.
- Never add `Co-Authored-By` lines to commits.
- **No money (#2303).** Dilshan pays only for his Claude and Gemini subscriptions. Never add or start an upgrade, a paid plan, pay-as-you-go use, an auto-renewing trial, a card or payment step, a paid API or a paid tool without his explicit yes first: stop and ask him. With his yes, the PR adds a row to `docs/money-approvals.md` (item, amount, when he said yes); `python scripts/money_guard.py` (run by `tests/test_money_guard.py`) fails a branch without one.
- When Dilshan gives a standing rule that changes how ARVEX itself behaves for him, add it to `docs/owner-rules.md` in a small PR. Office-only rules stay out, and private details go in `data/owner-rules.local.md` on the PC, never in the repo.

## AI team

Role agents live in `.claude/agents/`. See [docs/agents.md](docs/agents.md) for who does what, and [docs/automation.md](docs/automation.md) for the automated office on GitHub.

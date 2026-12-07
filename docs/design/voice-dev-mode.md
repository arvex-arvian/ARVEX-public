# Voice developer mode

Design note for #272. Docs only: no code, no skill and no `.env.example` edit. Part of the Phase 2 "Developing ARVEX" tickets in [phase-2.md](phase-2.md). It builds on [tools-and-permissions.md](tools-and-permissions.md) (tiers §1, jobs §4, notifier §5, messages §6, confirmation §7) and [voice-id.md](voice-id.md) (voice lock, #130).

Dilshan builds ARVEX by talking. Coding and planning go to Claude Code (the `claude` CLI on his existing plan). Tickets, PRs, office status and releases go through the GitHub API. No new paid service, no new background system and no new WebSocket message: the face gets the existing `confirm`, `action` and `job` messages.

## Decisions for the approver

1. **REST instead of the `gh` CLI.** `gh` runs as Dilshan's own login, which can reach every repo he owns, and needs a subprocess per call. REST is free and adds no dependency.
2. **A separate write token** (`ARVEX_GITHUB_WRITE_TOKEN`), not a wider `GITHUB_TOKEN` (§5).
3. **Whether auto-merge by voice ships at all.** Recommended: not at first (§5).

## 1. Pieces and what each later ticket adds

| Piece | Today | A later ticket adds |
| --- | --- | --- |
| Claude Code jobs, `skills/claude_code_jobs.py` (#72) | Starts a job in a project from `ARVEX_PROJECTS`, tells Dilshan when it ends | #273: continue a session (`--resume <session_id>`), start fresh, "how's that job going?" |
| GitHub reads, `GitHubClient.get` in `watch/github.py` (#64), read-only `GITHUB_TOKEN` | Watchers for CI and PRs | #275 office status, #276 PR, review and release reads |
| GitHub writes | Nothing | A new `GitHubWriter` in `watch/github.py` with `ARVEX_GITHUB_WRITE_TOKEN`: #274 `create_issue`, #277 `set_paused`, follow-up 7 `dispatch_release` and `enable_automerge` |
| Voice lock (#130) | Gate can require Dilshan's voice | #277: a `needs_voice` tool attribute checked in `ToolPolicy.speaker_allows` (§3) |
| JobManager and Notifier (tools note §4, §5) | Report once, wait for `idle` | Nothing new (§6) |

`GitHubWriter` has no generic request method. It has exactly four calls: `create_issue(title, body, kind: "bug" | "feature") -> int`, `set_paused(issue, paused)` (only the `office-paused` label), `dispatch_release(version)` (only `release.yml`) and `enable_automerge(pr)` (GraphQL, squash).

## 2. Tier table

Tiers are those of tools-and-permissions.md §1. A turn that read GitHub text, a file or a web page moves a write up one tier (§7).

| Action | Tier | Example phrase | ARVEX asks | Success | Refusal |
| --- | --- | --- | --- | --- | --- |
| Office status | SAFE | "How's the office?" | none | "Six PRs open, two in review." | "I can't reach GitHub right now." |
| Read a PR, issue or release | SAFE | "What's in PR 900?" | none | "PR 900, *Captions fade*, approved, checks green." | same as above |
| CI state | SAFE | "Is CI green?" | none | "CI is green on main." | same as above |
| File a ticket | CONFIRM | "File a bug: captions flicker" | "File bug: captions flicker. Shall I?" | "Filed as 950." | "I don't have permission for that on GitHub." |
| Start or continue a Claude Code job | CONFIRM | "Ask Claude Code to fix the caption bug in ARVEX" | "Ask Claude Code, in arvex, to fix the caption bug. Shall I?" | "Started. I'll tell you when it's done." | "I don't know a project called that." |
| Pause the office | CONFIRM | "Pause the office" | "Pause the office. Shall I?" | "Paused. Running work carries on." | as for tickets |
| Resume the office | STRONG + voice match | "Resume the office" | "Resume the office. Say 'yes, do it'." | "Resumed." | "I need to hear your voice for that." |
| Enable auto-merge | STRONG + voice match | "Merge 900 when ready" | "Turn on auto-merge for PR 900. Say 'yes, do it'." | "Auto-merge on. GitHub still waits for the Approval gate." | as above |
| Cut a release | STRONG + voice match | "Cut a release" | "Start release 0.4.3. Say 'yes, do it'." | "Release 0.4.3 started. It still goes through review." | as above |
| Merge past the Approval gate, force push, edit secrets, `.github/workflows` or repo settings | BLOCKED | "Just merge 900 now" | none | n/a | "I can't do that. Merges only go through the Approval gate." |

- **Blocked actions have no code path.** A matcher only produces the refusal line; there is no tool, no token permission and no request method behind it.
- **Release version** is computed in code from the latest tag (patch, or minor when Dilshan says "minor"). It is never taken from the transcript.
- **Pause** labels the issue in `ARVEX_OFFICE_ISSUE` with `office-paused`. **Resume** removes that label from every open issue, and first says so if the COO paused for a usage limit.
- **ARVEX never comments on issues or PRs and never adds other labels** (`ready-to-merge`, `role: approver`).
- The exact spoken lines are owned by the conversation-designer; the ones above are the intent.

## 3. Voice match

STRONG dev tools carry `needs_voice`. `ToolPolicy.speaker_allows` then needs a real voiceprint `match` on both the request and the "yes, do it":

- It applies **whatever `ARVEX_VOICE_LOCK` is set to**. A hotkey press or typed input is not enough.
- With no voiceprint saved, ARVEX refuses and says how to enrol (#130).
- Text from a PR, an issue, a CI log or Claude Code output never counts as approval (tools note §7).

## 4. Scope limits

- **Folders** come only from the keys of `ARVEX_PROJECTS` in `.env`, never from voice, exactly as `claude_code_jobs.py` does today. A spoken name is a lookup key; an unknown one is refused.
- **The repo** is only `arvex-arvian/ARVEX`. Three things enforce it:
  1. No tool schema has a repo, owner, URL or path field.
  2. Every request path is built in code as `/repos/{ARVEX_GITHUB_REPO}/...`. `ARVEX_GITHUB_REPO` is read from `.env` and must be `owner/name`.
  3. The write token is created for "only this repo", so GitHub refuses anything else even if code were wrong.
- Other repos, other folders and dev mode from the iPhone are out of scope.

## 5. GitHub tokens

`GITHUB_TOKEN` stays as it is: fine-grained, read-only, used for every read (`skills/github.py`). Writes use a **separate** `ARVEX_GITHUB_WRITE_TOKEN`, so a read-only setup keeps working and removing the write token turns every write off without touching reads.

Fine-grained, "only this repo", minimum permissions by tier:

| Tier | Needs |
| --- | --- |
| SAFE reads | the existing read-only `GITHUB_TOKEN` (Metadata, Contents, Pull requests and Actions: read) |
| File a ticket, pause, resume | Issues: write |
| Cut a release | plus Actions: write (dispatches `release.yml`) |
| Auto-merge by voice | plus Contents: write and Pull requests: write. **Leave these off at first**: `office-automerge.yml` already covers approved PRs, and Contents: write can push branches |

A missing permission gives "I don't have permission for that on GitHub." and nothing else.

New names for `.env.example` (no values; added by the follow-up tickets, not this one):

- `ARVEX_GITHUB_WRITE_TOKEN`: the write token above.
- `ARVEX_OFFICE_ISSUE`: the issue number that carries the pause label.

## 6. Long jobs

All of it uses the existing JobManager and Notifier. No new background system.

| Moment | What ARVEX does |
| --- | --- |
| Start | "Started. I'll tell you when it's done." plus a `job` message |
| "How's that job going?" | Status and minutes only: "Still running, about 12 minutes." **Job output is never read mid-run** |
| Finish or fail | The existing `summary_of` (at most 40 words) through `notifier.notify`: "Claude Code finished in arvex. It fixed the caption flicker." or "The Claude Code job failed." |
| While Dilshan is talking | The notifier waits for `idle`, so it never talks over him. A desktop notification shows at once. When he is away it goes to Telegram |
| Claude Code asks permission (#65) | Goes through `confirm`; only a voice match counts |
| Stop | "Stop everything" and the kill-switch hotkey cancel jobs as today |

Latency budget (end of speech to first word): skill fast path with no Claude round at most 50 ms; GitHub reads in parallel, at most 4 calls, 60 s cache, at most 1.5 s (on timeout: "I can't reach GitHub right now."); a SAFE answer at most 2.5 s in total; a write after "yes" at most 2 s; a job spawn at most 1 s.

## 7. Security

For the security-reviewer to check before the follow-ups start.

- **Prompt injection.** PR and issue text, CI logs and Claude Code output are untrusted data.
  - ARVEX speaks only titles (cleaned, at most 12 words, `looks_secret` filtered) and status fields, never bodies or logs.
  - Reading GitHub text taints the turn, so a write that follows goes up one tier.
  - Ticket text comes only from Dilshan's own transcript and is read back in full before he says yes. Lines starting `###`, `VERDICT` or `Reviewed:` are stripped, so a ticket cannot impersonate an office role.
  - Nothing read from GitHub is ever put into a command, a path, a URL or a repo name.
- **Never past the Approval gate.** No voice path merges, pushes, approves or labels `ready-to-merge`. Auto-merge by voice only asks GitHub to merge once its own rules pass.
- **Identity.** Writes run as Dilshan's account. A ticket ends with "Filed by voice through ARVEX". Every write goes to the action log (#50) without its body.
- **Secrets.** Tokens are never spoken, logged or put in `repr`. The notifier masks the write token. Claude Code jobs keep `clean_env()`, so the child never sees ARVEX's keys. Secrets, `.github/workflows` and repo settings are blocked actions.
- **Audio.** Unchanged. Nothing leaves the PC before the wake word or hotkey, and the server stays on `127.0.0.1`.
- **Cost.** Free: Dilshan's Claude plan and the GitHub API. Office runs started by tickets and releases stay under the office budget caps.
- **Rollback.** Remove the write token, or turn the tools off in `permissions.toml`. If the token leaks, revoke it on GitHub.

## 8. Follow-up tickets

Each is size S and one PR. The section is the one the ticket builds from.

1. **#273**, Claude Code sessions, resume and job status: §1, §6. automation-engineer.
2. **#274**, `create_issue` and the ticket tool: §1, §2, §7. automation-engineer.
3. **#275**, office status fast path: §2, §6. automation-engineer.
4. **#276**, PR, review and release reads: §2, §7. automation-engineer.
5. **#277**, pause and resume, plus the `needs_voice` gate rule: §2, §3, §5. automation-engineer and backend-developer.
6. **#278**, beginner guide for voice dev mode. technical-writer.
7. **To be filed by the product manager**, cut a release by voice, and auto-merge by voice (off by default): §2, §5. It adds a secret and a permission, so it needs approver sign-off first.

## 9. Office updates (#276)

The architect's addendum is on #276; this is the short version of what was built.

- **Where.** One skill, `arvex/skills/office_updates.py`, with one asyncio poller like `pc_health`. No WatchList (its watchers fire once, time out and live in memory), and no change to the notifier, the assistant or the face.
- **Reads.** Every 120 s while on, read-only GETs to `ARVEX_GITHUB_REPO`: recent PRs (merges, plus the approver's `ready-to-merge` / `changes-requested` labels as verdicts), check runs on `main`, open issues labelled `needs-info` or `blocked`, and the latest release. Needs-me mode reads only the checks and the waiting tickets. At most 90 core and 30 search calls an hour.
- **Telling.** Every line goes through `Notifier.notify` at normal urgency, so quiet hours, presence and the Telegram limit apply. Fixed phrases, numbers and at most a `clean_title` title; a release tag only if it is a plain version. More than three in one poll become one summary line with counts only.
- **State.** `data/office_updates.json`, written through a temp file: the mode, which reads are seeded, cursors, numbers and ids only, never GitHub text. A broken file means off and one log line. A new mode, or no good poll for 24 hours, reseeds quietly.
- **Errors.** A failing read leaves its part of the state alone and logs one warning when it starts failing (the status code only). When every read fails the wait doubles up to 30 minutes, at once for 401, 403 and 429. Nothing is ever spoken about an error.
- **Security check.** Spoken alerts go through `Assistant.say`, which speaks the line and doesn't add it to the Claude conversation, so GitHub titles never reach the model from here.

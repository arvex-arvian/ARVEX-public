# Allow pop-ups from office threads (#1342)

Why office threads raise Claude Code Allow pop-ups on Dilshan's phone, and the few narrow rules that stop the routine ones. Owner: reliability-engineer.

**Nothing here is applied by the office.** No PR edits `.claude/settings.json` or any user settings (same as #1331). Dilshan reads the rules below and pastes the ones he wants into his own `~/.claude/settings.json`. Rollback: delete the pasted lines.

## Known pop-ups

From cases recorded on tickets only; no thread transcripts were read.

| Command shape | Thread | Why it prompts | Source |
| --- | --- | --- | --- |
| `cd <scratch> && cp <notes> ... && git commit ... && pytest`, or the same as separate calls | niche-scan (daily scratch checkout) | `cp` writes, `git commit` and `pytest` run code, and `cd` with `git` into another folder always prompts | #1342 |
| `git checkout ...`, `cp ...`, `cat ...` in a scratchpad folder | a scratchpad thread | `git checkout` and `cp` change files; `cat` outside the working folder is a read outside it | #1342 |
| A setup script, a Gitea restart (PowerShell) | office setup | Running a script or restarting a service is never read-only | #1331 |
| Long one-line chains with `&&`, or a heredoc (`<<`) | any builder | "Quoted text in this command can't be checked" | #1377, refused by `scripts/command_guard.py` once the hook runs |
| `gh pr list`, `gh issue view` and other `gh` reads | product-manager, solution-architect, builders | Network calls are never read-only | #1342 (PM and architect comments) |
| Two read-only commands joined by `;` | builders | A compound with a `gh` or other non-read-only part prompts as a whole | seen while building #1342 |

`git status`, `git branch -r`, `git log`, `git diff`, `ls`, `cat`, `grep` and `cd` inside the working folder are already in Claude Code's built-in read-only set, so they need no rule. They prompt only when joined to something that does, or when they read outside the working folder.

## Proposed rules (3, at most 5)

Paste into the `permissions` block of your user settings. Each was checked against the Claude Code permissions docs (code.claude.com/docs/en/permissions, Dec 2026): a Bash rule with no `*` matches one exact command, a compound command needs every part allowed, `ask` beats `allow`, and file writes are matched only by `Edit(path)` rules (a `Write(path)` rule is accepted but never matches, so none is used here).

```json
"allow": [
  "Bash(python scripts/scratch_checkout.py)",
  "Edit(.scratch/niche-scan-inbox/*.md)"
],
"ask": [
  "Edit(**/scripts/scratch_checkout.py)"
]
```

| Rule | What it allows | Why it is narrow |
| --- | --- | --- |
| `allow: Bash(python scripts/scratch_checkout.py)` | The niche-scan scratch checkout below: a worktree reset at `origin/main`, copying the notes, one local commit, `pytest` | Exact match, no `*`. Any argument, other script, `cd ... &&` in front, or a different `python` path doesn't match and still prompts. The script itself takes no arguments (exit 2) |
| `allow: Edit(.scratch/niche-scan-inbox/*.md)` | The Write or Edit tool on a note in the inbox folder, relative to the folder Claude runs in (the repo) | One named, git-ignored scratch folder, `.md` only, one level (no `**`). Bash writes are not covered |
| `ask: Edit(**/scripts/scratch_checkout.py)` | Nothing: it adds a prompt to any Write or Edit of the script | See the risk below. An `ask` rule beats an `allow`, so no later rule skips it |

None of them allows network, `git push`, deleting files, writing outside `.scratch/niche-scan-inbox/`, or touching `.env`, keys or the microphone. The script's own writes go to `.scratch/` only (the worktree and `niche-scan-inbox/done/`), and it refuses any scratch path that resolves outside `<repo>/.scratch` (a link or junction).

**Not proposed:** `Bash(git status)` and `Bash(git branch -r)` (already read-only built-ins), anything for `gh` (network: these keep prompting, by design), and setup scripts or Gitea restarts (#1331 holds those).

**Risks Dilshan should know.**
- The `Bash` rule approves a file name, not what the file does. A thread that changes `scripts/scratch_checkout.py` could make the allowed command run anything. Hence the `ask` rule on editing it, it runs from the main checkout, and every change to it goes through PR review.
- `pytest` runs the repo's tests without a prompt. That is `origin/main`, already reviewed and run by CI, and the tests run offline.
- The local commit runs your local git hooks (they are not in the repo).
- Windows matching is untested (#1331 found the same): paths are normalised to `/c/...` form before matching, and the command must be typed exactly as above with the venv's `python` on PATH.

## Safe patterns for threads

- **Niche-scan daily step.** Write the new note with the Write tool to `.scratch/niche-scan-inbox/YYYY-MM-DD-HHMM.md`, then run exactly `python scripts/scratch_checkout.py` from the repo root, as its own call. Exit 0: done (the note is in a local commit on `scratch/niche-scan` and moved to `niche-scan-inbox/done/`). Exit 1: a step failed, the message names it, the inbox is kept, so run it again later. Exit 2: a folder is missing or refused, so tell Dilshan. Pushing the branch or opening a PR stays a separate, prompted step.
- **One command per call** (handbook rule 9): no `&&`, no heredoc, no `cd` in front of `git`.
- **Read with the tools.** Read, Grep and Glob never prompt inside the working folder; `cat` and `cp` on a scratchpad outside it do.

## Check after applying

Dilshan: after pasting, one day of normal runs with no pop-up for the niche-scan step. If one still comes, note the exact command on #1342.

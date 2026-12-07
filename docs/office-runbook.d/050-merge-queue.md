## Merge queue (#1476)

`scripts/merge_queue.py` is the office's **only** merger. A plain script (no Claude) that a scheduled task runs every 5 minutes. The decisions are in `arvex/watch/merge_queue.py`. **Owner: the Delivery Lead (#1477).** The old merge helper (`auto-merge2` in `C:\gitea\office-tools`) and `merge_watch` stay stopped, and stay on disk for rollback.

**What one tick does.** It takes one `ready-to-merge` PR based on `main` (no `merge-conflict`, not a draft, a branch in this repo): `priority: high` first, then medium, then the rest, oldest first. Only one PR is in flight, so PRs that edit the same files go one after another.
1. **Catch up.** In its own clone it merges `main` into the branch and pushes the merge commit with a plain `git push`. It never force-pushes. `.gitattributes` keeps both sides of `.env.example` and the docs, so most clashes end here. A push that is rejected means someone pushed meanwhile: it tries again next tick.
2. **Clash.** When git can't merge alone, the queue adds `merge-conflict`, starts `office-conflicts.yml` at once (not at :25/:55), and moves on to the next PR in the same tick. If starting the fixer fails after the label went on, the next tick starts it.
3. **CI.** It waits for the newest `ci.yml` run on the new head. Red, no run after 20 min, or still queued or running after 2 h: skipped until that head's `ci.yml` is green (a re-run is enough) or the head changes. Each skip is one log line saying why.
4. **Approval.** A catch-up commit is a new head, so the gate goes `pending`. With CI green, the queue runs `approver_shortcut.carry_forward` (only `main` merged in since the APPROVE, and the PR's own diff byte for byte the same). It posts the carried `### approver` comment and starts `approval-gate.yml`. Not carryable: skipped until the head changes, and left for the review desk. Gate failed, or still not green after 15 min: skipped until the gate is green on that head.
5. **Merge.** Just before merging it reads the PR's labels and head again, and checks that `main` hasn't moved. Then it squash-merges with `head_commit_id`, so Gitea refuses a head that moved. A green PR merges in the same tick, and the same tick starts the next one.

Nothing happens while the office is paused, while the pause can't be read, or while `ARVEX_MERGE_QUEUE=off` is set (the kill switch).

**Files** (all in `data/`, git-ignored): `merge_queue.json` (the PR in flight, the skipped heads and a fixer start still owed; deleting it is safe), `merge_queue.lock` (one copy at a time; counts as stale after 30 min), `merge_queue_beat.json` (rewritten at the top of every tick) and `merge_queue.log` (one line a tick: PR numbers, states and short shas, never titles or tokens; it keeps its newer half when it grows past its cap).

**Pre-flight (a person, before the first live run):**
1. The old merge helper and `merge_watch` are stopped, and their scheduled tasks are disabled. Two mergers at once is the main risk.
2. `office-automerge.yml` merges nothing: the `OFFICE_AUTOMERGE` variable is not `true`. This is a repository variable, so a person changes it.
3. A Gitea token for `arvex-bot` (an `OFFICE_BOTS` account with write rights) is in `.env` as `ARVEX_MERGE_QUEUE_TOKEN`. Never reuse the voice token. The gate trusts the carried approver comment only from that account; posted under any other account, the gate ignores it and the queue just waits.
4. Dilshan or the approver has confirmed that a local script may post carried approvals (the same rule CI applies in `office-conflicts.yml`).
5. The clone: `git clone <gitea url>/arvex/ARVEX.git C:\gitea\office-tools\merge-queue\repo`, outside `C:\workspace`, so the dev copy is never touched. Set `user.name`/`user.email` to the bot, give it push credentials (git's credential manager) for `arvex-bot`, and leave `core.autocrlf` as the repo's `.gitattributes` expects. Use the same Windows account that runs the task.
6. `.venv\Scripts\python.exe scripts\merge_queue.py --dry-run` prints what it would do and changes nothing (no push, label, comment, merge or file).

**Install, start, stop:**
- Install: `powershell -ExecutionPolicy Bypass -File scripts\install-merge-queue.ps1` (add `-RunWhenLoggedOff` to keep it running after sign-out). It starts at once and then every 5 minutes. A tick has 4 minutes, and a second copy is never started while one runs.
- Watch it: set `ARVEX_MERGE_HEARTBEAT=<ARVEX>\data\merge_queue_beat.json` and `ARVEX_MERGE_LOG=<ARVEX>\data\merge_queue.log`. The office alarm's `helper_down` (no tick for 15 min) and `helper_quiet` then watch the queue, with no new code. Those pushes still say "merge helper".
- Stop at once: `ARVEX_MERGE_QUEUE=off` in `.env` (read every tick), or `schtasks /End /TN "ARVEX merge queue"` then `schtasks /Change /TN "ARVEX merge queue" /DISABLE`.
- Rollback: stop it as above, start `merge_watch` and the helper again by hand, and point the two variables back at `C:\gitea\log\auto-merge2.log` and `C:\gitea\office-tools\live_plan.json`.

**Questions to answer before trusting it (#1478):**
- *Gitea down?* Every read and write raises, and the tick ends with `merge_queue.json` unchanged. The merge is one server-side call guarded by `head_commit_id`, so nothing is half merged. A catch-up that was pushed but not yet merged is safe: the next tick finds a pending or green head and carries on. The log says "Gitea or git can't be used ... state kept".
- *10x load (120 approved PRs)?* It still merges one at a time, about one PR per `ci.yml` run, since each PR needs CI on its caught-up head. That is the limit of "always up to date with main". The clash pile push is what tells you it can't keep up. It reads at most 500 open PRs a tick.
- *Who notices?* The alarm's `helper_down` when ticks stop, and `clash_pile` / `clash_stuck` when clashes build up, both pushed to Dilshan's phone. The Delivery Lead reads `data/merge_queue.log` for skips (red CI, not carryable, gate pending), and those PRs need a person or the review desk.


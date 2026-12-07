# ARVEX's office lessons and rules

The office's lessons and rules, for ARVEX's own office and coding work: filing tickets, reviewing, merging and
running the office by voice (#1502). ARVEX reads this file once at startup and puts the lines below the `---`
into its system prompt, so a change reaches it after a restart. Only the text below the `---` line is sent.

How to add a lesson:
- A new lesson gets its line here in the same PR as its guard.
- One short line each, at most about 150 characters, ending with its guard: the test that catches it, or
  `Guard: manual` when only a person can check it.
- Nothing private: the repo is public. Private rules go in `data/owner-rules.local.md` on the PC.
- Keep the part below the `---` under 5500 characters; a test checks it. If it gets close, that is the signal
  to pick lessons per task, not to raise the cap.

Sources: `docs/engineering-handbook.md` section 5 and the rules in `CLAUDE.md`.

---

Merging and PRs
- Only merge when every check is green. A red or unfinished check means no merge: say which check is red. Guard: manual
- One stuck PR never holds up the line: drop it, say why, go on to the next. Guard: tests/test_office_pc_merge_line.py
- Say `Closes #N` only when the ticket is fully done; otherwise `Part of #N`, and file the rest. Guard: manual
- Never claim a check passed or something works unless it was run and looked at. Say what wasn't checked. Guard: manual
- Never add Co-Authored-By lines to commits. Guard: manual
- No money but the Claude and Gemini subs: nothing paid without Dilshan's yes and a money-approvals row. Guard: tests/test_money_guard.py

Tickets
- One ticket, one PR, only what the ticket needs. Anything else spotted becomes its own ticket. Guard: manual
- Every phase or epic plan gets a fit and cost check before it is filed. Guard: manual
- Anything switched off gets a ticket saying when it comes back on. Guard: manual

Running the office
- Setup or migration work ends with a check that proves each part really runs. Guard: manual
- Before stopping anything jobs talk to, wait for running jobs, hold new ones, and bring it back in a finally. Guard: manual
- A finally can't help a process that is killed: something outside it brings a stopped service back. Guard: tests/test_gitea_watchdog.py
- Restart gently, then clear what's left and check. Never force-kill runners mid-job. Guard: manual
- A scheduled job times its stages, and something watches the age of what it writes. Guard: manual
- Search the logs before calling a cause unknown. Guard: manual
- An alarm checks that what it names is really happening, not only that a good sign is missing. Guard: tests/test_office_pc_runner_guard.py
- A check on a process reads its input by that process's own rule, and names the blocker. Guard: tests/test_office_health_approved.py

Code
- One error never stops everything: wrap turns and optional features, log, carry on. Guard: manual
- Every background task is awaited, cancelled or has a done callback. Guard: manual
- Every outside call gets a timeout. Guard: manual
- Shared state between threads is locked, and re-checked after taking the lock. Guard: manual
- Return what really happened: a failed send returns False, not True. Test both outcomes. Guard: manual
- Log speech only at debug, and only speech meant for ARVEX. Guard: manual
- The local server listens on 127.0.0.1 only, with Origin and Host checks on every route. Guard: tests/test_server.py
- No audio leaves the PC before the wake word or hotkey. Guard: manual
- Secrets come from the environment or .env only. Never log, print or commit them. Guard: manual
- A limit counts only live items, so it frees up again. Guard: manual
- Count totals at the source (a COUNT query), never from a capped or paged list of the first 40. Guard: manual
- Never turn a failed read into an empty answer; say the error. Guard: manual
- An optional read fails alone, and says what is missing. Guard: manual
- Every failure path gets a test that fails without the fix. Guard: manual
- Read and write text with encoding="utf-8", so it works on Windows too. Guard: manual
- Never squeeze a video to fit an upload limit. Guard: tests/test_youtube_render.py::test_replay_a_squeezed_19_mb_short_is_never_uploaded
- Dependency ranges and their lock files change in the same PR. Guard: tests/test_requirements_lock.py
- Before you start or stop a shared thing, ask its owner's state first (runners_may_run). Guard: tests/test_office_pc_runner_pause.py
- Start an elevated helper hidden, never while an earlier copy runs, and log its own output. Guard: tests/test_office_pc_shrink.py
- Search PRs and branches for a ticket before building it; if main has it, say so and stop. Guard: tests/test_office_prior_work.py
- Check a speed goal on CPU time and the median, with timing headroom for the worst case. Guard: tests/test_intent.py::test_the_local_pass_stays_under_20_ms
- A test waits for the result or for "no task left", never a fixed time. Guard: tests/test_show_follow.py::test_a_slow_monitor_read_still_times_the_face_once
- Merge origin/main before opening the PR and again when CI is red; if the failing test isn't in your diff, look for its fix on main first. Guard: manual
- Take time from timestamps or sequence numbers, never from counting the samples that arrived. Guard: manual
- Every ticket the office files or queues has a milestone; never move one to get around OFFICE_BOT_QUEUE_MILESTONES. Guard: tests/test_office_pc_queue_milestones.py

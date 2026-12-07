### Office pipeline failed 3 runs in a row (2026-10-28)

- **Looked like**: the health check reported "Office pipeline failed its last 3 runs" (runs 3470, 3473, 3503, 3528) for four checks, ticket #1019.
- **Cause** (from the commit history; the run logs were not readable from the fix run, so the failing step is not confirmed): the Gitea move (#123) broke the developer workflow's owner check, and jobs that check out code could not read a private repo. Both were fixed on 2026-10-29: #1020 in `office.yml` (owner check follows the bot-queue rule) and #1034 in the office jobs that check out code (`contents: read`).
- **Fix now**: open the newest `Office pipeline` runs. If they are green, close the health ticket. If one is red, read its failing step and fix that step.
- **Prevention**: a change to who may start a run, or to what a job may read, needs a run on the real host before it merges. Not verified: the runs after 2026-10-29. Check the next 3 `Office pipeline` runs.


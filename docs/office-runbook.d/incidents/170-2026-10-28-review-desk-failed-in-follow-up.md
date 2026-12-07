### Review desk run failed in its follow-up job (2026-10-28)

- **Looked like**: "Office review PR" failed 3 runs in a row (runs 3329, 3340, 3341) and PRs such as #883 waited 25 h for a verdict (#1009).
- **Cause** (probable; the run logs were not readable from the build run, so no log line is quoted): the `follow-up` job of `office-review-pr.yml` had `permissions: { actions: write }` only. On the private Gitea repo its checkout of the `gh` stand-in then had no `contents` access, and the job failed after the desk had finished. #1034 gave it `contents: read` on 29 Oct.
- **Fix now**: start `office-review-pr.yml` with the PR number; if the run still fails, read the failing step's log and add it here.
- **Prevention** (#1034): `test_every_job_that_checks_out_on_gitea_can_read_the_repo` fails when a job that checks out the repo lacks `contents:` access. Check: the next 3 runs of Office review PR are green and the health check no longer lists it.


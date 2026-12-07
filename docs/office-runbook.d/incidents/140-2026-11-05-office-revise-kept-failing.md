### Office revise kept failing (2026-11-05)

- **Looked like**: the health check flagged "Office revise failed its last 3 runs" (runs 3305, 3307, 3318, #1005). Sent-back PRs waited for their fix round.
- **Cause**: the `fix` job's `before` step and the `recheck` job's `head` step ended with `exit 1` when the PR got a new push after it was picked. That is a normal race, but it turned the whole run red. (The run logs weren't readable when this was fixed, so this is the cause the workflow itself points to; if the next runs still fail, the log names the step.)
- **Fix now**: dispatch `office-revise.yml` and read the failed step's log.
- **Prevention** (#1005): a moved PR is skipped with a notice and the job ends green. No `### revise` marker goes up, so no try is used up, and the role, push check and approver steps wait for the go. A real error in those steps still fails the run.
- **Check**: the next scheduled `Office revise` runs are green, or red only with a cause in the log.


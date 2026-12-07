### Review desks not restarted after a usage stop (2026-10-27)

- **Looked like**: the Claude usage stop cleared and other office roles ran again, but PRs whose review desk had failed during the stop waited for a new desk until the 2-hour window passed (#914).
- **Cause**: `reviews_to_start` treated every desk run in the window as busy, failed ones too.
- **Fix now**: start `office-review-pr.yml` with the PR number.
- **Prevention** (#914): a desk run that failed before the newest successful Claude run no longer counts as busy, so the next health check (15 min) starts a fresh desk. Running, successful, cancelled and later-failed desks stay busy, and an unknown success time keeps every desk busy.


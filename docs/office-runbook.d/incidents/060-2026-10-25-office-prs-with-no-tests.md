### Office PRs with no tests (2026-10-25)

- **Looked like**: office PRs had no "test (...)" checks at all.
- **Cause**: GitHub holds `pull_request` runs on PRs the bot opens or pushes at "action_required" until a person approves them.
- **Fix now**: dispatch `office-ci.yml`, which starts `ci.yml` on each office branch without tests. A branch cut before #416 needs `main` merged in first.
- **Prevention**: `office-ci.yml` runs after every office and review run and every 30 minutes; the health check restarts it when it's late.


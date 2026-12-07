### PRs piling up in clash with main (2026-11-09)

- **Looked like**: 12 of 50 open PRs clashed with main, most of them on the same shared files (`.env.example`, `arvex/brain.py`, `docs/CONFIGURATION.md`, `README.md`).
- **Cause**: approved PRs merged in bursts after the merge watcher came back. The conflict fixer only runs at :25/:55, and it waited behind review jobs in the 6-slot office: 80 fixer runs were cancelled in 6 hours, each by a newer push to main.
- **Fix now**: check `data/merge_queue.log` for the PR at the front and why the others were skipped. For each `merge-conflict` PR, check that `office-conflicts.yml` has run since the label went on.
- **Prevention**: the merge queue (#1476, section above) merges one up-to-date PR at a time and starts the fixer at once on a clash. The self-check pushes `clash_pile` and `clash_stuck`.


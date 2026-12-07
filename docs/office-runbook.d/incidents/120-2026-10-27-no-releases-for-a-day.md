### No releases for a day (2026-10-27)

- **Looked like**: many features merged on 27 Oct, but the newest release stayed v0.0.8 (26 Oct, made by hand). Dilshan noticed, not the office.
- **Cause**: #601 moved the release manager and technical writer to Haiku. The release manager ran out of turns on 4 of 5 tries, and one writer run ended "done" without a PR. Each failure made `office-release.yml` wait 6 hours, so "3 failures in a row within 6 hours" never showed. Then a writer opened Release 0.0.9 (#950) and crashed before the review desk ran, and that unreviewed PR blocked every later release. Nothing checked that releases went out.
- **Fix now**: bring the release PR up to date with `main`, then start `office-review-pr.yml` with its number. If no release PR is open, start `office-release.yml`.
- **Prevention** (#991): every role runs on Opus now; `release.yml` finds the release PR by its branch (opening it from the changelog if the writer didn't), so a crashed writer still gets a review; the health check flags "Release overdue".


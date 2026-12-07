## Adding an incident

Add a new file in `docs/office-runbook.d/incidents/`, named `<NNN>-<YYYY-MM-DD>-<slug>.md` with a number after the last one there, and copy the shape above: a heading with the date, then **Looked like**, **Cause**, **Fix now** and **Prevention** (with the ticket or PR that added it). Keep each line short, and end the file with one blank line. If the prevention is still a ticket, link it, and update the line when it merges. Then run `python scripts/build_runbook.py` and commit the new file with the rebuilt `docs/office-runbook.md`. This page is built from `docs/office-runbook.d/`, so never edit it by hand.

**Every issue Dilshan raises gets an incident file the same day (#2374).** Once is his job; after that it is the office's. Besides the four lines above, it has three more:

- **Root cause**: the one cause found, or "unconfirmed" and what could not be read.
- **Guard**: the name of the test, alert or rule that now catches it (a test file name, a guard name or a rule in a doc).
- **Repeat of**: `none`, or the number `<NNN>` of the earlier incident when the same issue came back. A repeat also has **Guard missed**: why the earlier incident's guard did not catch it this time.

The 10am and 5pm short report (`038` above) lists every repeat dated in its window with the earlier incident's guard and the "Guard missed" reason, cut to 12 words.

# office-runbook.d: the office runbook, one file per section and incident

`docs/office-runbook.md` is **built** from the files here, so PRs that add to the runbook don't clash (#1635).

- A section is `NNN-<topic>.md`; an incident is `incidents/NNN-<YYYY-MM-DD>-<slug>.md`. Both join in file name order (the number sets it), with the incidents right after `090-incidents.md`.
- Add a new file (a process row goes in `070-office-processes.md`), run `python scripts/build_runbook.py`, and commit it with the rebuilt page. Keep each file under 200 lines, LF line ends, ending with a newline.
- Never edit `docs/office-runbook.md` by hand: `tests/test_build_runbook.py` fails when it differs from these files, and `--check` exits 1.

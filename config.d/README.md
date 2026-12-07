# config.d: settings, one fragment per feature

`.env.example` and `docs/CONFIGURATION.md` are **built** from the files here, so PRs that add
settings don't clash on those two shared files.

- `NNN-<feature>.env`: lines for `.env.example` (comments and `NAME=` lines, blank line at the end).
- `NNN-<feature>.md`: a part of `docs/CONFIGURATION.md` (table rows, a section, or both).
- Fragments are joined as they are, in file name order. The three-digit number only sets the order.
- Every fragment ends with a newline and uses LF line ends.

## Adding a setting

1. Put its lines in a fragment for your feature: a new `config.d/<NNN>-<feature>.env` and `.md`, or the
   existing fragment of the same feature. Pick a number that places it where you want it. A new `.md`
   fragment must start at a section heading, or add table rows to a fragment that already holds the table.
2. Run `python scripts/build_config.py`.
3. Commit the fragments **and** the two rebuilt files. Never edit `.env.example` or
   `docs/CONFIGURATION.md` by hand: `tests/test_build_config.py` fails when they differ from the fragments.

Secrets such as `ANTHROPIC_API_KEY` stay blank in the `.env` fragments.

`python scripts/build_config.py --check` exits 1 when a built file is out of date.

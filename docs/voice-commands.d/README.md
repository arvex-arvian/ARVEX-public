# voice-commands.d: the voice command list, one small file per command

`docs/VOICE_COMMANDS.md` is **built** from the files here, so PRs that add voice commands don't clash
on that one shared page (#1628).

- `_intro.md`: the title and the line before the first section.
- One folder per `##` section, named in kebab-case (`memory-faces-voice-and-jobs/`).
- In each folder: `_head.md` (the `##` heading, its prose and the table header), one
  `<command>.md` per command (its table row, or the few rows of that one command), one file per `###`
  part, and `_tail.md` for closing prose.
- `_order.txt` (top level for sections, one per folder for its files) sets the order. A file or folder
  that isn't listed comes after the listed ones, alphabetically: a new row file at the end of the
  section's table, anything else at the end of the section. So a new command needs no shared edit.
- Files are joined as they are. A row file holds only `|` rows, no blank lines, so the table stays
  whole. Every file ends with a newline and uses LF line ends. Keep each one under about 40 lines.

## Adding a voice command

1. Add `docs/voice-commands.d/<section>/<command>.md` with its table row (or a new section folder
   with a `_head.md`).
2. Run `python scripts/build_voice_commands.py`.
3. Commit the new file **and** the rebuilt `docs/VOICE_COMMANDS.md`. Never edit that page by hand:
   `tests/test_build_voice_commands.py` fails when it differs from the files here.

`python scripts/build_voice_commands.py --check` exits 1 when the page is out of date.

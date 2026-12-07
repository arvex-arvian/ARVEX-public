# Changelog fragments

Each PR adds one file here, `changelog.d/<ticket>.md`, instead of editing `CHANGELOG.md` or the
"What ARVEX can do" list in `README.md`. That way two PRs never change the same line, so they never
clash. At release time `python scripts/changelog_fragments.py --build` moves every fragment into
`CHANGELOG.md` (under `[Unreleased]`) and `README.md`, then deletes the fragments.

A fragment has up to two parts:

```markdown
## Added
- **Directions by Siri.** Say **"Hey Siri, ARVEX, navigate home"** and Maps opens with the route.

## README
- **Your PC:** the whole bullet as it should read after this PR.
```

- The changelog part is `## Added`, `## Changed` or `## Fixed`, with the lines written for Dilshan,
  as in `CHANGELOG.md`.
- The `## README` part is optional: one bullet for "What ARVEX can do". It replaces the bullet with
  the same bold label, or is added at the end of the list. Write the whole bullet as it should read.
- The README list is in collapsible groups (#1028). For a **new** bullet, put `category: <group>` on the
  line above it (for example `category: Office`, the name in the group's `<summary>`), and it goes at
  the end of that group. With no `category:` line, or a group that doesn't exist, it goes at the end of
  the last group and `--check` prints a warning naming the groups, so fix the line before merging.
  Moving bullets between groups in README.md itself is fine; changing a bullet's words there is not.
- If two open PRs change the same README bullet, the build stops and the release merges the two
  bullets by hand.

CI checks every PR (`--check`): a PR that edits `CHANGELOG.md` or the "What ARVEX can do" bullets
directly fails. Release branches (`release/*`) may edit them, and branches started before this rule (#941) are only warned. `--preview` shows what the build will add.

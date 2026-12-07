## Dilshan's standing rules (`docs/owner-rules.md`)

ARVEX follows the rules in [docs/owner-rules.md](owner-rules.md), such as Melbourne time, asking you only for what it must, and never moving money. It reads the file once at startup and adds the text below the `---` line to Claude's instructions, so restart ARVEX after a change. Rules with private details go in `data/owner-rules.local.md` instead (git-ignored, read whole after the shared file, with no `---` header needed). A missing or unreadable file is skipped with one log line, and each file is capped at 4000 characters.

## Contacts (`data/contacts.toml`)

One address book for "text Mum", "call Sam" and "email Priya". The file is git-ignored; a missing file means no contacts. Only `name` is required. Names and aliases ignore case and extra spaces. If two people share a name or alias, ARVEX asks which one. Phone numbers and addresses never reach logs, the face or Claude (Claude only sees names). Say "reload my contacts" after editing.

```toml
[[contacts]]
name = "Amma"
phone = "+94 77 000 0000"
aliases = ["Mum"]

[[contacts]]
name = "Priya Rao"
email = "priya@example.com"
aliases = ["Priya"]
```


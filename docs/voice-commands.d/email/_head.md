## Email

**Not connected yet.** The email tools exist in code, but no mail account is wired into ARVEX, so none of these phrases work yet. The notes below describe the plan.

Email is read-only until the account can send (#87 builds the send tools against a fake; the real Gmail or
Outlook send adapter and its sign-in come later). Nothing is polled in the background; mail is fetched only when you ask. The first
time mail is read in a session ARVEX says its text goes to Claude. The mail provider and sign-in come
in a later ticket (see `docs/design/email-calendar.md`), so these work once an account is connected.

| Say | What happens |
| --- | --- |

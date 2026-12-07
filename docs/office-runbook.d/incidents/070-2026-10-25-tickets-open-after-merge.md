### Tickets left open after their PR merged (2026-10-25)

- **Looked like**: tickets stayed open and `in-review` after their PR merged.
- **Cause**: merges made with the office's own token don't close the "Closes #N" issue.
- **Fix now**: close the ticket by hand.
- **Prevention**: the manager closes any open ticket a merged PR names (#187).


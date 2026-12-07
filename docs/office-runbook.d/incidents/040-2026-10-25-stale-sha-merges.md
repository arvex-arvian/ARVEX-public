### Stale-sha merges (2026-10-25)

- **Looked like**: a PR merged while its next review fix was still being pushed (#284, whose fixes had to go in #303), or auto-merge was turned on from an APPROVE on an older commit (#247).
- **Cause**: the auto-merge trusted any approved sha.
- **Fix now**: after pushing a fix to an approved PR, turn auto-merge off and ask the approver again.
- **Prevention**: the gate only counts a verdict whose `Reviewed:` line names the current head.


### Developer runs that opened no PR (2026-10-25)

- **Looked like**: a branch `office/issue-N` was pushed, but no PR existed, and the ticket sat `in-review`.
- **Cause**: `gh pr create` was refused inside the developer's run.
- **Fix now**: open the PR from the branch.
- **Prevention**: a pipeline step opens the PR or fails the run (#197); the manager notes `in-review` tickets with no open PR.


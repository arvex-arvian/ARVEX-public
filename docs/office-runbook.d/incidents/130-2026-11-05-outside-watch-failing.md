### Outside watch failing every hour on Gitea (2026-11-05)

- **Looked like**: "Office outside watch keeps failing" (#1010), 3 runs in a row, every 15 minutes of health checks.
- **Cause**: the scan step asks for `repos/{repo}/pulls/comments`, a GitHub-only list. Gitea has no such route and answers an error, so `gh` exited non-zero and the whole scan crashed before it wrote anything. Stars and forks had the same weakness. The run logs were not readable from the build session, so this is the cause found by reading the script against the Gitea `gh` stand-in; check the next scheduled run.
- **Fix now**: run the workflow by hand with `dry_run` on and read the scan step's output.
- **Prevention** (#1010): `scripts/outside_activity.py` reads review comments, stars and forks as optional sources: if the server can't answer, it says so and goes on with issues and comments. A quiet hour still ends green and posts nothing.


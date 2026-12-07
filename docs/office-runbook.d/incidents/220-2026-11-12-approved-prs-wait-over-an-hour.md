### Approved PRs wait over an hour to merge (2026-11-12)

- **Looked like**: the health page's `digest:approved` went red at 12:25am Melbourne: #1548 and #1546 were approved at about 11:20pm and still open (#1555). They merged the next day, once the merge queue (#1476) was in.
- **Cause**: the health check counted every check on an approved PR, not only what the mergers need. Both PRs show "Approval gate" green with the gate job's own `Approval gate / gate (pull_request_target)` context red and `Role on label / role` pending forever. So the PR pile said "approved, but other checks failed" and started nothing, and a check that never finishes said nothing at all.
- **Fix now**: read the PR's "PR pile" line. It names the blocker: CI failed, CI still pending, CI not run (`office-ci.yml` starts by itself), no `ready-to-merge` label, or "not merged" (`office-automerge.yml` starts by itself; its log says why it didn't merge).
- **Prevention**: the health check reads an approved PR the way the merge queue and the auto-merge do: gate status, CI, `ready-to-merge`, no conflict (`scripts/office_health_ready.py`, #1555).


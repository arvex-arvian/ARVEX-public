### Approved PRs that never merged (2026-10-25)

- **Looked like**: PRs with an approver APPROVE sat "blocked" for hours (#433, #434, #436).
- **Cause**: no "Approval gate" status on the head, because nothing re-ran the gate after the verdict. A separate case: when the gate failed first, GitHub turned auto-merge off, and a PR that is already "clean" can't get `--auto` again (#305, #331).
- **Fix now**: dispatch `approval-gate.yml`, then `office-automerge.yml`.
- **Prevention**: the auto-merge merges a clean PR directly when the gate passed on its head (#337). The health check restarts the gate and the auto-merge on its own (#448).


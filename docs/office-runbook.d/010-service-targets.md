## Service targets

The office is healthy when all of these hold. A miss is an incident: fix it, then make sure it can't come back.

| Target | Healthy | Where to see it |
| --- | --- | --- |
| Open PRs | 6 or fewer waiting on a developer, 12 or fewer in all (the merge-first caps) | health check "PR pile" line |
| Oldest open PR | under 24 hours | "PR pile" line |
| Approved PR merged | within 30 minutes of the approver's APPROVE | "PR pile": "approved and green ... not merged" |
| A head without an approver verdict | under 45 minutes | "PR pile": "no approver verdict" |
| Changes requested, nothing pushed | under 1 hour | "PR pile": "changes requested, no new push" |
| Office run failures | under 10% over 6 hours; never 3 in a row for one workflow | health check "Failing" lines, `gh run list` |
| Timers | every scheduled workflow ran within 2 times its interval | health check "Timer late" lines |
| Idle slots | none for over 30 minutes while ready tickets wait, outside quiet hours and under budget, whatever rule holds them (a cap counts as idle) | health check "Idle" lines, COO "Busy vs idle" table |
| Plan usage | over 50% of the spend on building; under 25% of the 5-hour budget used while ready tickets wait is a miss | COO "Spend by role" tables, health check "Plan usage unused" line |
| Releases | one a week: due Monday 10am Melbourne, or at the first clean nightly run after it, and released within 9 hours of becoming due (quiet hours hold a Monday release until 5pm). A red nightly, or a week with no merges, means no release and no alarm (#2298, which replaces the `release-feature` rule of #1402). Nobody starts a small release by hand: the manual Release workflow is for Dilshan or an urgent fix | health check "Release overdue" line, the Releases page |
| Tickets | every bug or feature Dilshan mentions is a ticket within the day | the board; search open issues for it |
| Stuck tickets | none `in-progress` for a day without an open PR, none `in-review` whose PR was closed | the manager's notes, `gh issue list --label in-progress` |
| Duplicates | none open for longer than one triage run | the delivery lead's triage summary |
| Priority | at most 5 `priority: high` at a time | `gh issue list --label "priority: high"` |


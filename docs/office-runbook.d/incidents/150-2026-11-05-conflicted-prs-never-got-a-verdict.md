### Conflicted PRs never got a verdict (2026-11-05)

- **Looked like**: "PRs waiting for an approver verdict" for 3 checks in a row: #968, #893, #883, #881, #845 waited 4 to 23 hours, three of them with a merge conflict (#998).
- **Cause**: `pr_state` in `scripts/office_health.py` started the review desk only for PRs without a conflict ("the conflict fixer goes first"). The conflict fixer tries once per head and main commit, so a PR it can't merge (a real conflict, a workflow change, six tries used) got no new head, and nothing ever reviewed it. Quiet hours and the budget also hold every desk start, which stretches the wait for the PRs without a conflict (not confirmed from run logs).
- **Fix now**: start `office-review-pr.yml` with the PR number (the desk counts a conflict as a blocker and sends it back), or close the PR if main already has the change.
- **Prevention** (#998): a PR with no verdict for over 45 minutes gets the review desk whether or not it conflicts. A conflict-fixer merge that lands is still reviewed on its new head. Tested in `tests/test_office_health.py`.


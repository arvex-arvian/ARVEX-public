### Workflow changes the office can't push (2026-10-25)

- **Looked like**: a conflict fix or a ticket that touches `.github/workflows` fails to push.
- **Cause**: the workflow token may not push workflow files.
- **Fix now**: a Claude session does that ticket or merge by hand.
- **Prevention**: the manager never starts tickets that touch workflows on its own (the risky-words check in `scripts/office/eligibility.py`).


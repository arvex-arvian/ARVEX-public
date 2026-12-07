### Scheduled workflows never ran (2026-10-25)

- **Looked like**: the manager went hours without running; the office only moved when someone dispatched it. Schedule runs showed "skipped".
- **Cause**: the repo variable `OFFICE_AUTOPILOT` is `"true\r"` (a trailing carriage return), so every `vars.OFFICE_AUTOPILOT == 'true'` was false. The delivery lead's triage stayed broken longest (#467).
- **Fix now**: dispatch `office-manager.yml`. Look for `== 'true'` on the variable.
- **Prevention**: workflows use `startsWith(vars.OFFICE_AUTOPILOT, 'true')` (#432, #467), and `tests/test_workflows.py` fails on an exact comparison. The health check restarts late timers (#468).


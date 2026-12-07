"""The Notifier's caps, hourly budgets, urgent repeat timing and send_to() results."""

from __future__ import annotations

MAX_TEXT = 500
MAX_HELD = 20
TELEGRAM_PER_HOUR = 10
MESSAGE_PER_HOUR = 10  # "message me" over ntfy: its own budget, so it never uses up the urgent alerts
URGENT_PER_HOUR = 3
# Named budgets for alerts that must not use up (or be dropped by) the shared phone limits, per channel:
# the autopilot's final-OK nudges repeat every 5 minutes, 12 an hour, until Dilshan answers. Away from the PC a
# budgeted alert goes to ntfy first (Dilshan's choice), then Web Push, then Telegram (normal alerts use Web Push,
# then Telegram). Normal office alerts (#1022) use one so they reach ntfy too, at most 6 an hour.
# "shorts": the "Short ready, pick A, B or C" push (#1052).
BUDGET_PER_HOUR = {"oks": 15, "office": 6, "shorts": 6, "voice": 2}
RELEASE_CHECK_SECONDS = 30.0
URGENT_REPEAT_SECONDS = 120.0  # an unacknowledged urgent alert comes back this often ...
URGENT_MAX_SENDS = 5  # ... until it has been sent this many times in all
ACK_LOOKBACK_SECONDS = 5  # the ack poll starts a little before the alert, for clock drift

# What send_to() returns
SENT, DRY_RUN, HELD, LIMITED, NOT_CONFIGURED, FAILED, EMPTY = (
    "sent", "dry_run", "held", "limited", "not_configured", "failed", "empty")

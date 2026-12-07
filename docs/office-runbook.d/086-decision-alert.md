## Decision alert: "call me when you need me" (#2335)

`scripts/office-pc/decision_alert.py` pushes a decision to Dilshan's phone through ntfy (via `office_push.py`, so the tap opens the office thread and the push is in `ntfy-sent.log`). **Owner: the integrations-engineer.** Callers (office roles, ARVEX) come in follow-up tickets.

```
python decision_alert.py --question "Merge #123 now?" --option "Yes" --option "Wait" [--urgent]
python decision_alert.py --flush
```

- **What arrives.** Title "Decision needed" ("Decision needed (urgent)" with `--urgent`). Line 1 is the question (one line, cut at 120 characters), then the options numbered, one per line (up to 6).
- **The free "call".** `--urgent` sends ntfy priority 5 (max), the loudest a push gets: on Android it uses its own sound and can break through Do Not Disturb; on iPhone it is a Time Sensitive notification. Without `--urgent`: priority 4 (high). To make max priority ring like a call:
  - iPhone: Settings > Notifications > ntfy: allow notifications, sounds and **Time Sensitive Notifications**; in each Focus, allow ntfy (or Time Sensitive) through.
  - Android: ntfy app > the topic > notification settings: give "Max priority" a loud, long sound and allow it to override Do Not Disturb.
- **Cost: $0.** ntfy.sh's free plan carries the pushes; nothing else is used.
- **Quiet hours.** The 15-minute reminder rule's night: 11pm to 7am on the PC's clock, as `ask_reminder.py` and `test_checklist.py`. (`OFFICE_QUIET_HOURS`, the office's daytime work pause, and its `office-quiet-off` override don't apply: decisions are for while Dilshan is awake.) At night a normal alert is held (log line "decision alert held: quiet hours") and goes out on the first run from 7am; an `--urgent` one goes out at priority 3, with no loud ring, so the phone never rings at night. At most 20 alerts are held; one held over a day is dropped ("decision alert dropped: held over a day"). To send held alerts at 7am without waiting for the next alert, schedule `pythonw decision_alert.py --flush` every 15 minutes ("ARVEX decision alert", next to `office_push.py` and `state_file.py` in `C:\gitea\office-tools`).
- **No spam.** The same question (same text) is pushed at most once per 15 minutes, and reminded once ("Reminder: ..."), so 2 pushes at most per question. All decision alerts together: at most 6 an hour and 20 a day. State: `C:\gitea\log\decision-alert-state.json`; log: `C:\gitea\log\decision-alert.log`. A failed push is logged ("ntfy failed") and not counted, so the next call tries again. One run at a time (`decision-alert.lock`; a run waits up to 150 s, a lock over 10 minutes old is broken), so the `--flush` task and a caller never push the same alert twice.
- **When it breaks.** Network or ntfy down: the push is logged as "ntfy failed" and not counted; the next call or `--flush` tries again. 10x the load: still at most 6 pushes an hour and 20 a day, 2 per question, 20 held. Who notices when it stops: if the `--flush` task stops, the next decision alert still sends the held ones (every run flushes first), so they are only late; nothing else watches the task, and "decision alert held" lines with no "sent" after 7am in `decision-alert.log` show it.
- **Privacy.** The topic and the thread link are never printed or logged.
- **Turn it off.** Drop `--urgent` (normal high priority), mute the topic or lower its sound in the ntfy app, or stop the callers / the scheduled task.
- **Paid options: wait for Dilshan's yes** (money rule, #2303). ntfy's phone-call feature (needs a paid ntfy plan) and Twilio or any paid number are not used or set up. <!-- money-guard: not a cost -->


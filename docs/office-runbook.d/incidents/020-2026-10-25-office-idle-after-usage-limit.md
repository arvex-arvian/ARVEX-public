### Office idle after a usage limit (2026-10-25)

- **Looked like**: from 14:53 to 16:33 UTC nothing ran. Every Claude run had failed on the usage limit, and nothing started the manager again.
- **Cause**: the office moved only on event chains; when every run failed, the chain stopped, and the cron didn't fire (see above).
- **Fix now**: dispatch `office-manager.yml`; it probes with one ticket after `OFFICE_PAUSE_HOURS`.
- **Prevention**: the manager runs every 15 minutes and lifts the COO's pause on its own; the breaker probes with one ticket.


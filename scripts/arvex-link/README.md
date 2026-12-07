# ARVEX link (#2000)

DILSHAN opens and closes ARVEX on PRIVATE, also when ARVEX is closed on PRIVATE. Standard library only.

- **PRIVATE**: the hidden login task "ARVEX link" runs `pythonw arvex_link.py serve`. It listens on PRIVATE's tailnet
  address (UDP 21411) and knows four words: open, close, status and renew. Every packet is signed with
  `ARVEX_SHOW_KEY` from ARVEX's `.env`, at most 10 s old, used once, and only from DILSHAN's address. It never runs a
  command from a packet and never moves the desk or the lights. `arvex_black.py` blacks the screens at the click
  while ARVEX loads.
- **DILSHAN**: `start-arvex.bat` runs `python arvex_link.py open --wait 60` before ARVEX starts there, then starts
  `pythonw arvex_link.py keepalive` in the background; `close-arvex.bat` runs `python arvex_link.py close`.
- **A crash or an update on DILSHAN**: `keepalive` renews a 5-minute lease every minute while DILSHAN's ARVEX runs,
  and sends close once when it stops. If DILSHAN goes away without that close, PRIVATE closes its ARVEX by itself
  when the lease runs out. A PRIVATE opened without a keepalive keeps the old behaviour (open until "close").
  `keepalive` first waits up to 2 minutes for DILSHAN's ARVEX to start; five failed checks in a row count as stopped.
  A failed send (Tailscale reconnecting, waking from sleep) is logged and tried again a minute later. On PRIVATE, a
  lease close that fails (a slow WMI) is logged and tried again a minute later too.
- **After a lease close** PRIVATE stays closed: later renewals don't reopen it. Open it again with `open`.

Files: `arvex_link.py` (commands, server, lease), `arvex_link_keepalive.py` (DILSHAN's keepalive),
`arvex_link_wire.py` (settings, signed packets, the client's ask, the log), `arvex_link_pc.py` (opening and closing ARVEX on this PC), `arvex_black.py`. The log,
`arvex_link.log`, sits next to them and stays on that PC. Tests: `tests/test_arvex_link.py`.

Deploying an update to PRIVATE's running helper restarts the "ARVEX link" task: tell Dilshan first.

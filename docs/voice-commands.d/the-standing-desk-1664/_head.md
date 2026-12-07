
## The standing desk (#1664)

ARVEX moves the standing desk through the desk bridge on this PC. It needs `ARVEX_DESK_URL` (see [CONFIGURATION.md](CONFIGURATION.md)); without it every desk command says "The desk isn't set up yet." and nothing is sent. A command must say "desk" and one clear action in a short sentence with no other words, so "what's a good desk height?", "find me a standing desk" and "don't lower the desk" go to Claude and move nothing. No Claude call; each press goes through the permission gate as `desk_press` and shows up in "what did you do today?". Claude can't move the desk, a guest voice can't, an ask from the phone can't (it can still stop it), and when ARVEX isn't sure what it heard, it asks before anything moves.

| Say | What happens |
| --- | --- |

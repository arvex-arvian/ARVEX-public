## The TV (#86)

ARVEX controls the Hisense TV with open methods only: Wake-on-LAN, DIAL and UPnP volume. It needs `ARVEX_TV_HOST` and `ARVEX_TV_MAC` (see [CONFIGURATION.md](CONFIGURATION.md)); without them every TV command says "I don't know where your TV is yet." and nothing is sent. Every command must say "TV", "telly" or "television", so "volume down" still means the PC. No Claude call; each command goes through the same permission gate as the tools and shows up in "what did you do today?".

| Say | What happens |
| --- | --- |

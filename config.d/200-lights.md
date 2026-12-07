
## Desk lights and scenes (#1702)

The WLED light strips, by voice: "party mode", "wake scene", "sleep scene", "lights off" (see [scenes.md](scenes.md)). ARVEX only talks to the controllers named in the zones file, each at a fixed IPv4 address on the home network (or, for a zone with a `mac`, wherever that controller is found on it).

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_LIGHTS` | on | `false` turns light control off: the light commands then say "Light control is switched off." and nothing is sent |
| `ARVEX_LIGHTS_ZONES` | `config/lights_zones.json` | The zones file: each zone's WLED controller address (10.x, 172.16-31.x or 192.168.x only, no hostnames), optionally its `mac` (#2059, such as `b4:a6:4a:8f:99:54`, from WLED's Info page) and, when one controller drives several zones, its segment and LEDs. The file in the repo holds examples and says so, so ARVEX sends nothing until this points at your own copy, such as `data/lights_zones.json`. A relative path is from the ARVEX folder |
| `ARVEX_LIGHTS_SCENES` | `config/scenes` | The folder of scene files. A broken file is skipped with a warning in the log |
| `ARVEX_LIGHTS_TIMEOUT` | `3.0` | Seconds for each step of one call to a controller, from 0.1 to 5.0. Each controller gets one combined call per frame (all controllers at once) and one retry 1 s after a miss, so a busy PC at start-up still lights them |
| `ARVEX_LIGHTS_FIND` | on | For zones with a `mac` (#2059): when the controller isn't at its saved or fixed address, ARVEX reads the PC's ARP table and then tries port 80 on each address of that address's /24 (.1 to .254), asking each open one for its MAC with a read-only `GET /json/info`. At most once a minute, stopped after 4 s, home network addresses only. A match is saved in `data/lights_found.json` (the zones file is never rewritten) and the log says `lights <zone>: controller moved <old> → <new>`. `false` turns the search off; the MAC check still runs, so a different device on the address is never sent anything |

With a `mac` set, ARVEX checks the device at the address really is that controller before the first write each session and after any failed call, and sends nothing to a device with another MAC. "Find the lights" or "lights status" runs the check on demand. A controller that isn't found is skipped, and not looked for again, for a minute, so the other lights in a scene keep their pace. Zones without a `mac` work exactly as before.

The MAC check stops mix-ups, such as the router giving the lights' address to another device. It is not a lock: any device on the home network could claim the controller's MAC, and it would then get the light colours. If antivirus, the Windows firewall or the router warns about a "port scan" from this PC, that is the search's burst of port-80 connects; reserve the controller's address (below) or set `ARVEX_LIGHTS_FIND=false`.

**Stop the address moving (router).** The lasting fix is a DHCP reservation: in the router's admin page, find the DHCP or LAN settings ("Address reservation", "Static lease" or "DHCP binding"), add the controller's MAC with the address in your zones file, save, then restart the controller. Do the same for every other device that should keep its address, so two never share one.

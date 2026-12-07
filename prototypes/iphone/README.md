# iPhone spike (#104)

Throwaway page and server to find out what a home-screen web app and Shortcuts can do on the iPhone. Results are in [FINDINGS.md](FINDINGS.md). Nothing in `arvex/` imports this folder.

## Run it on the PC

```
python prototypes/iphone/server.py
```

It listens on `127.0.0.1:8767` only and uses no third-party packages. It serves `index.html`, `manifest.json`, `sw.js` and `GET /api/ping` (returns `{"say": "hello"}`).

## Give the phone HTTPS

Safari needs HTTPS for the microphone, the service worker, push and passkeys. With Tailscale installed on the PC and the phone, run on the PC:

```
tailscale serve --bg 8767
```

Open the `https://<pc-name>.<tailnet>.ts.net` address that command prints, on the phone. Never use `tailscale funnel`: it opens the page to the internet. Stop sharing with `tailscale serve reset`. This command is not committed as config.

## Safety

- The mic recording stays in the page's memory as a blob URL. It is never uploaded, written to disk or sent to Claude.
- The passkey never leaves the phone and no server checks it.
- No keys, tokens or device names are in these files.

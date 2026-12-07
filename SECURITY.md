# Security policy

ARVEX is a personal voice assistant that runs on one Windows PC. Its servers listen on
`127.0.0.1` only, and the iPhone app reaches it through Tailscale with a paired device token.

## Reporting a problem

Please report security problems privately, not in a public issue:

1. Open the repository's **Security** tab.
2. Click **Report a vulnerability** and describe the problem and how to reproduce it.

You'll get a reply within 7 days. Please give a reasonable time to fix it before telling anyone else.

## In scope

- The Python backend in `arvex/` and its local servers (face and iPhone)
- The face and iPhone web pages in `web/`
- The GitHub Actions workflows in `.github/`
- Any secret, token or personal data found in the repository or its history

## Out of scope

- Problems that need someone already signed in to the PC
- Third-party services (Anthropic, Microsoft Edge voices, Tailscale, Telegram); report those to their owners

## Supported versions

Only the latest release and `main` get fixes.

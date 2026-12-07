# Develop ARVEX by talking to it

You can run ARVEX's own development without opening a browser: ask how the office is doing, file a bug or a feature, pause the office, and choose what it builds next. The AI office then builds, reviews and merges the work on our own code server (Gitea, on this PC).

## 1. Set up (once)

1. Open Gitea in your browser: http://127.0.0.1:3000.
2. Sign in, click your picture (top right), then **Settings > Applications**.
3. Under **Generate New Token**, type a name such as `arvex-voice` and allow **issue: read and write**. Click **Generate Token** and copy it.
4. Open the `.env` file in the ARVEX folder and add one line, pasting the token after the `=`:

```
ARVEX_GITEA_TOKEN=
```

5. Restart ARVEX once so it reads the token.

Keep the token private: it only ever goes in `.env`, which is never shared. `ARVEX_GITEA_URL` and `ARVEX_GITEA_REPO` already point at this PC's server, so you don't need to set them.

## 2. Ask how things are going

| Say | ARVEX answers |
| --- | --- |
| "how's the office?" | "One in progress, two in review. Checks are green." |
| "what got merged today?" | "Three things: faster wake word, captions fade, and 1 more." Add "with numbers" to hear the PR numbers |
| "anything waiting on me?" | The tickets that need your answer (labelled needs-info or blocked) |
| "what's new?" | Coming soon (#775): a short summary of recent changes |
| "where are we up to?" | Coming soon (#777): what the office is working on and what's next |
| "what happened to ticket 64?" | Coming soon (#780): that ticket's status. Until then, look it up in Gitea's **Issues** tab |

These only read; they never change anything.

## 3. File a bug or a feature

This part arrives with ticket #274 (filing on Gitea by voice), which is in review. Until it merges, ARVEX recognises these phrases but can't file the ticket yet; file it in Gitea's **Issues** tab instead.

Say what's wrong or what you want, in your own words:

- "There's a bug in the captions, they flicker when I talk."
- "New feature: a dark mode for the face."
- "Put a ticket for that." (a bug, if you don't say which)

ARVEX reads the ticket back and waits for your **"yes"** before it files anything. Say "no, change it to ..." to fix the wording first.

The office then picks the ticket up: a builder writes the change, reviewers check it, and it merges once the approver says yes and the tests pass. Follow it in Gitea's **Issues** tab ("what happened to ticket N?" is coming soon, #780).

## 4. Pause and steer the office

| Say | What happens |
| --- | --- |
| "pause the office" | Nothing new starts; work already running finishes |
| "resume the office" | The office carries on |
| "is the office paused?" | "The office is running: 3 tickets being built and 5 PRs open." |
| "build ticket 64 next" | That ticket goes to the front of the queue |

Pausing, resuming and choosing the next ticket only work in **your** voice, so a visitor or the TV can't change them. (They need voice lock and your voiceprint: "learn my voice", see "Learn my voice" in [VOICE_COMMANDS.md](VOICE_COMMANDS.md). The hotkey always counts as you.)

## 5. See it on a screen

- In Gitea: http://127.0.0.1:3000/arvex/ARVEX, with the **Issues** and **Pull requests** tabs.

## If something goes wrong

| What ARVEX says | What to do |
| --- | --- |
| "I can't reach the office yet. Put a Gitea token in ARVEX_GITEA_TOKEN..." | Do step 1, then restart ARVEX |
| "The office's server turned my token down." | The token is wrong or expired: make a new one (step 1) |
| "I can't reach the office's server right now." | Check Gitea is running: open http://127.0.0.1:3000 |
| "I can't find the Office ops issue..." | The office hasn't made its Office ops issue yet; it appears after the office's first daily run |

All the phrases are listed in [VOICE_COMMANDS.md](VOICE_COMMANDS.md), under "Developer mode" and "Watchers".

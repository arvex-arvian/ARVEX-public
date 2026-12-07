# ARVEX by voice on Android: the HTTP Shortcuts setup (#2149)

Android has no free Siri Shortcuts, so the voice part uses **HTTP Shortcuts** (free and open source, on Google Play and
F-Droid). One shortcut on your home screen asks what you want (say it with the keyboard's microphone), sends the words
to ARVEX on your PC over Tailscale, speaks the answer, and opens a phone job in the phone's own app. A setup guide for
people (`docs/ANDROID.md`) comes in ticket 4 of [the Android plan](../../docs/design/android.md); this page is the
recipe.

## No secret in any file

Your ARVEX address and your phone's token are typed **on the phone**, into the shortcuts themselves. Nothing in this
folder holds them, and no exported shortcut file is shared: you build it once from these steps. Never share your own
shortcut or a screenshot of its variables. If the token leaks, say "ARVEX, forget my phones" at the PC and pair again.

Wherever a URL below says `https://...ts.net`, type your own address **straight into the URL**, not as a variable. A
link or another app can start a shortcut with its own variable values, and an address in a variable could then send
your token to someone else's server.

## Pair the phone first

The phone web app keeps its own token to itself, so this shortcut pairs on its own, once:

1. In HTTP Shortcuts, **Variables** › **+** › **Text input** `pair_code`, title "Pairing code".
2. New shortcut **Pair ARVEX**: method **POST**, URL `https://...ts.net/api/pair` (your address, no `/` before
   `/api`), body **JSON** `{"code": "{pair_code}", "name": "Android phone"}`. Run it after saying "ARVEX, pair my
   phone" at the PC and typing the code. The answer shows a `token`.
3. **Variables** › **+** › **Static variable** `arvex_token`: paste that token. Mark it **Hidden** if your version
   offers it. Then delete the Pair ARVEX shortcut.

## The ARVEX shortcut

1. **Variables** › **+** › **Text input** `arvex_question`, title "Ask ARVEX". When it pops up, tap the keyboard's
   microphone and speak; the keyboard types what you said. Turn **Remember value** off, so each ask starts empty.
2. New shortcut **ARVEX**, method **POST**, URL `https://...ts.net/api/ask` (your address typed in, as above).
3. **Request headers**: `Authorization` = `Bearer {arvex_token}` (with the space after Bearer).
4. **Request body**: type **Custom text**, content type `application/json`, body `{"text": {arvex_question}}`. Use the
   variable's **JSON-encode** option (the `{}` button › the variable › "Encode as JSON string") so quotes in what you
   said can't break the request.
5. **Response handling**: success output **None** and failure output **None** (the script speaks instead).
6. **Scripting** › **Run on success** and **Run on failure**: paste all of [arvex-response.js](arvex-response.js) into
   both. It speaks the reply (also "busy", "too slow" or "resume at the PC"), says "pair again" or "check Encode as
   JSON string" when the PC refused the request, or a Tailscale hint when the PC didn't answer, and opens Messages,
   Phone, Maps or the app for a phone job.
7. **Advanced** › timeout **30 seconds**.
8. Add it to the home screen (long-press the shortcut › **Place on home screen**). For "Hey Google, open ARVEX",
   name the home-screen shortcut **ARVEX**.

## What happens

- **A question** ("what's on today"): ARVEX answers out loud.
- **A text or a call**: ARVEX reads it back ("Text Mum: "On my way". Send it?") and holds it for 60 seconds. Run the
  shortcut again and say "yes". A text opens Messages with the words and a note naming who it is for: pick them in
  the To field, because the PC doesn't send their number. A call opens Phone with the number, or a note if the PC has
  none. **You press send or call; nothing is sent for you.**
- **Directions or an app**: Maps or the app opens straight away. If one answer holds two of these, only the first
  opens and a note names the other.
- **A timer, an alarm, a reminder, Do Not Disturb or an event**: a note says to do it on the phone; Android doesn't let
  a shortcut set those without extra apps.

## Check it on a real phone

Not checked on a phone yet. Before this is done:

- The script uses HTTP Shortcuts' `response`, `speak`, `openUrl` and `showToast`. Check them in the app's
  **Scripting** help and note the app version here: ______.
- "Encode as JSON string" must add the quotes around what you said. If every ask fails with "Send JSON", it doesn't:
  make the body `{"text": "{arvex_question}"}` and fix step 4 above.
- A link or another app must not run **ARVEX** without the "Ask ARVEX" prompt.
- With Tailscale off you hear the Tailscale hint.

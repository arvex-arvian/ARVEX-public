# The ARVEX Siri Shortcut

`arvex.json` is the recipe for the **ARVEX** Shortcut ("Hey Siri, ARVEX"): every action in order, the request it sends to your PC and what it does with each kind of phone action. A test (`tests/test_shortcut_recipe.py`) checks it against ARVEX's `/api/ask`, so the recipe and the PC can't drift apart. Setup for people is in [docs/IPHONE.md](../docs/IPHONE.md).

**Install link:** TODO(Dilshan): not made yet. Build the Shortcut once from the steps below, set up the two Import Questions, then share it from the Shortcuts app with **Copy iCloud Link**, and put the link here and in `docs/IPHONE.md`.

## No secret in the link

The shared link holds **no token and no PC address**. Both are **Import Questions**: the Shortcuts app asks for them when someone adds the Shortcut, and keeps the answers only on that phone. Before you press Copy iCloud Link, check that the two **Text** actions at the top are empty and marked as Import Questions (Shortcut settings › **Import Questions** › **Add Question** for each).

Once installed, your own copy does hold your token. Never share that copy, and never show or send a screenshot of it. If it leaks, say "ARVEX, forget my phones" at the PC and pair again.

This file is written by hand. Never fill it from `data/phones.json` or from a phone that is set up.

## The steps

1. **Text**: empty, the Import Question "Your ARVEX address" (the `https://...ts.net` one, no `/` at the end). Then **Set Variable** `address`.
2. **Text**: empty, the Import Question "Your phone token". Then **Set Variable** `token`.
3. **Dictate Text**: stop listening after pause, language English.
4. **Get Contents of URL**: `address` followed by `/api/ask`. **Show More**: **Method** `POST`; **Headers** `Authorization` = `Bearer ` (with the space) followed by `token`; **Request Body** `JSON` with one Text field `text` = Dictated Text. Set the timeout to 30 seconds if your iOS offers it.
5. **Get Dictionary Value**: `reply` in Contents of URL.
6. **If** Dictionary Value **has any value**: **Speak Text** Dictionary Value. **Otherwise**: **Speak Text** "ARVEX didn't answer. Check that Tailscale is on and this phone is paired.", then **Stop This Shortcut**.
7. **Get Dictionary Value**: `actions` in Contents of URL.
8. **Repeat with Each** item in the actions. Inside: **Get Dictionary Value** `kind` of Repeat Item, then one **If** for each kind:
   - `message`: **If** `via` is `whatsapp`: WhatsApp's **Send Message via WhatsApp** with `text` to `to` (needs the
     WhatsApp app; iOS asks to allow it the first time). **Otherwise**: **Send Message** `text` to `to`. Turn **Show
     When Run** off. (#18)
   - `call`: **Get Dictionary Value** `number`; if it **has any value** use it, otherwise use `to`. Then **If** `via` is `facetime`: **FaceTime** it. **Otherwise**: **Call** it. (`number` comes from `data/contacts.toml` on the PC; with no contacts file there is no `number`, and iOS finds `to` in your Contacts.)
   - `reminder`: **Add New Reminder** `text`, due `when`.
   - `alarm`: **Create Alarm** at `when`.
   - `open_app`: **Open App** `app`. (iOS lets a Shortcut open an app, never tap or type inside it.)
   - `directions`: **Show Directions** in Maps to `to`. **Get Dictionary Value** `mode`; if it **has any value**, set the mode to it (`driving`, `walking` or `transit`), otherwise leave Maps' default. (`to` is the place as you said it, such as "home"; Maps finds it from your Favourites and contact card.)
   - `event`: **Add New Event** to your calendar with title `title`, starting `start` (a local date and time such as `2026-11-06T13:00`). **Get Dictionary Value** `end`; if it **has any value** use it as the end, otherwise leave Calendar's one-hour default. **Get Dictionary Value** `all_day`; if it is `yes`, turn **All-Day Event** on. Turn **Show When Run** off. (ARVEX reads the event back first and sends this action only after your "yes", like a text.)
   - `focus`: **If** `state` is `on`: **Set Focus** Do Not Disturb **On**, **Until Turned Off**. **Otherwise**: **Set Focus** Do Not Disturb **Off**.
   - `timer`: **Start Timer** for `duration` **seconds** (always whole seconds in digits, such as `480` for 8 minutes, from 1 second to 24 hours). Leave `label` unused: the Clock app's timer has no name. (Cancelling or listing phone timers isn't possible from a Shortcut.)

## Errors

ARVEX answers with `{"reply": ..., "actions": [...]}`. When it can't do the job (busy, 409; too slow, 504; "resume tools" from the phone, 403) the reply says so in one sentence and `actions` is empty, so the Shortcut speaks it and does nothing else. A phone that isn't paired (401), an empty dictation (400) or no connection gets no `reply`: step 6 then speaks its own line and stops before any action.

A text, a call or a calendar event never comes back on the first ask. ARVEX reads it back ("Text Mum: "On my way". Send it?", "Lunch with Sam, tomorrow at 1 pm, for an hour. Add it?") and holds it for 60 seconds; run the Shortcut again and say "yes" to get the `message`, `call` or `event` action. Anything else, or waiting longer, cancels it.

## The ARVEX context Shortcut

A second, separate Shortcut (#123) that sends **today's calendar and the city you are in** to `/api/context`, so "ARVEX, what's on today?" and "where am I?" work without a Google or Microsoft account. Nothing is sent until you build it and run it. Build it by hand (it is not in `arvex.json`), name it **ARVEX context**, and use the same address and token as the ARVEX Shortcut. Like that one, never share your installed copy: it holds your token.

1) **Text**: your ARVEX address (the `https://...ts.net` one, no `/` at the end). Then **Set Variable** `address`.
2) **Text**: your phone token. Then **Set Variable** `token`.
3) **Find Calendar Events** where **Start Date** is **today**, sorted by **Start Date**, oldest first, limit **30**.
4) **Repeat with Each** item in Calendar Events. Inside: **Dictionary** with `title` (Text) = Repeat Item's **Title**, `start` (Text) = Repeat Item's **Start Date** through **Format Date** › **ISO 8601** (with time), `end` (Text) = the same for **End Date**, and `all_day` (Boolean) = Repeat Item's **Is All Day**. Then **Add to Variable** `events`.
5) **Get Current Location**, then **Get Details of Locations**: **City**. Then **Set Variable** `city`. Only the city's name is sent; the coordinates stay on the phone.
6) **Get Contents of URL**: `address` followed by `/api/context`. **Method** `POST`; **Headers** `Authorization` = `Bearer ` (with the space) followed by `token`; **Request Body** `JSON` with `city` (Text) = `city` and `events` (Array) = `events`.

Run it whenever you like, or add a **Personal Automation** (for example **Time of Day**, 7:00, **Run Immediately**) so it runs each morning. Each send replaces the last one.

**What the PC keeps:** the city name and each event's title, start, end and all-day flag, in memory only. Everything else is thrown away unread, and a city with digits in it (a postcode or a street) is dropped. It is gone at midnight, when ARVEX restarts, or when you say "forget my phone calendar". Titles and the city are never written to the log. Claude only ever sees the city and how many events are left (so "what's the weather?" knows where you are), never the titles.

**Times** are turned into the PC's own time zone. If the PC and the phone are set to different time zones, ARVEX reads the events in the PC's time.

**Limits:** the city up to 60 characters, up to 30 events, titles up to 120 characters, one send every 5 seconds. ARVEX answers `{"ok": true, "events": N}` (how many of today's events it kept); a wrong token gets 401, a body over the limits 400, and sending too often 429.

## Two more Shortcuts and two automations (#16)

Both use what the PC already has (`GET /api/check` and `POST /api/ask`), with the same two Import Questions as the ARVEX Shortcut: your address and your phone token. **Never share your own copy of either one, and never send a screenshot of it**: once set up, it holds your token. If it leaks, say "ARVEX, forget my phones" at the PC and pair again.

### ARVEX status (`arvex-status.json`)

- **Input:** nothing. Tap it, or say "Hey Siri, ARVEX status".
- **Sends:** `GET {address}/api/check` with `Authorization: Bearer {token}`. No Claude call.
- **You hear:** "ARVEX is paused." when tools are paused, otherwise "ARVEX is idle." (or listening, thinking, speaking, sleeping). No answer: "ARVEX didn't answer. Check that Tailscale is on and this phone is paired."

### Run ARVEX PC action (`arvex-pc-action.json`)

- **Input:** a phrase picked from a short menu (edit it to your own): "change your face", "open Spotify", "good morning", "pin the clock". Another Shortcut or an automation can pass the phrase in instead.
- **Sends:** `POST {address}/api/ask` with `{"text": <the phrase>}`, exactly as if you had said it, so every yes and every allow-list still applies.
- **You hear:** ARVEX's reply. It never acts on the phone: `actions` are ignored, so no texts, calls or alarms come from this one.

### Automations (Shortcuts › Automation › New Automation)

- **Arrive home → "Run ARVEX PC action" with the text "good morning"** (or any phrase of yours). Trigger: Arrive, your Home location. You hear ARVEX's answer, and the face wakes if ARVEX was asleep. Turn off **Ask Before Running**. (Why not "wake up": while ARVEX is asleep, "wake up" from the phone wakes the face but starts a listening turn with no reply, so after 20 seconds you would only hear "ARVEX is busy at the PC. Try again." Any other phrase wakes it and answers.)
- **Alarm is stopped → run "Run ARVEX PC action" with the fixed text "good morning"**. Trigger: Alarm, Is Stopped (your wake-up alarm). You hear the morning briefing. Turn off **Ask Before Running**.

ARVEX stays silent at the PC for these, but the reply shows there as subtitles. So the briefing's calendar and reminders can be read by anyone in the room with the PC.

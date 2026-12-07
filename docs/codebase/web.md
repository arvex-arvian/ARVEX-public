# web/: the face, the side screens and the iPhone app

Line counts at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

**Totals:** 101 files, 10,407 lines of text. 5 files are binary (1 icon, 2 phone icons, 2 sounds). No file is over 200 lines (the biggest is `phone/index.html` at 198).

| Folder | What it is | Files | Lines |
| --- | --- | --- | --- |
| `web/` | The holographic face on the PC, its cards and overlays, the side screens and the usage page | 62 | 6,989 |
| `web/phone/` | The iPhone app: the same face full screen, with pairing, the Dashboard, Quick actions and previews | 33 | 3,065 |
| `web/sounds/` | The opening music played while the startup sand runs | 2 | binary |
| `web/youtube/scenes/` | HTML scenes recorded into the long YouTube videos | 4 | 353 |

## web/: the face controller (`app*.js`)

- `app.js` (185): the face controller. Talks to the Python backend over the WebSocket and plays ARVEX's voice.
- `app-audio.js` (112): the voice clip queue, the level meter and the click that turns sound on.
- `app-demo.js` (66): preview the face without a backend (`?demo`, `?state=`, `?confirm=`, `?card=`).
- `app-face.js` (82): the face design switch and the `face` wrapper; also sets up the layout.
- `app-fps.js` (58): the frame-rate counter and report (`?fps` or the P key).
- `app-keys.js` (109): keyboard shortcuts, the type-to-ARVEX box and clicks on the face.
- `app-memory.js` (124): the memory page and its daily log tab.
- `app-messages.js` (133): handles each message from the backend (except `state`).
- `app-sand.js` (55): the face waiting for the startup sand to cross all screens.
- `app-state.js` (100): the status line, the "Go ahead" caption and the `state` message.
- `app-timers.js` (193): timers, alarms and the stopwatch.

## web/: the face designs (`face*.js`, `head.js`, `particles-gl.js`)

The "contour" design (the default humanoid view), split out of `face.js` in #1715:

- `face.js` (179): the contour face itself and its frame loop.
- `face-tokens.js` (78): its design tokens and small helpers.
- `face-shape.js` (96): the silhouette: head, face relief, neck and shoulders.
- `face-lines.js` (90): face, neck and chest lines, worked out once.
- `face-contours.js` (99): the topographic lines and the haze around them.
- `face-figure.js` (111): the frame, drawn in order, and its neon outline.
- `face-glow.js` (130): the core glow, neck lightning, chest node, bloom and status label.
- `face-land.js` (68): the particle mountains and the particle colours.
- `face-land-draw.js` (164): draws the mountains and the swirl-in each frame.
- `face-motion.js` (108): moving parts: sparks, ripples and the neck lightning.
- `face-spray.js` (110): the window trail, spark spray and rings.
- `face-pace.js` (86): quality steps, frame pacing and the frame loop's fixed tables.

The other designs and shared pieces:

- `face-jarvis.js` (166): the "jarvis" design, a stylised low-poly HUD head.
- `face-jarvis-draw.js` (106): the jarvis design's eyes, mouth, rings and shoulders.
- `face-lifelike.js` (136): the "lifelike" design, a realistic head and shoulders of glowing particles.
- `face-lifelike-draw.js` (95): the lifelike design's particles, lighting and bloom.
- `face-hologram.js` (191): the "hologram" design, a smooth shaded 3D head and shoulders.
- `head.js` (96): the sculpted human head shared by the 3D designs.
- `particles-gl.js` (143): draws thousands of face particles on the graphics chip in one WebGL call.

## web/: cards and panels over the face

- `confirm-card.js` (174): the "shall I go ahead?" confirmation card, shared by every design.
- `confirm-card.css` (151): the confirmation card's styles.
- `confirm-strip.js` (66): the action strip that follows running actions and jobs.
- `list-card.js` (153): the card beside the head that shows a list ARVEX just read out.
- `list-card.css` (183): the list card's styles.
- `list-card-bars.js` (64): the bar version of the list card (reply speed).
- `call-card.js` (185): who ARVEX is calling, why, the call's stage and how it ended.
- `call-card.css` (114): the call card's styles.
- `enrol.js` (183): the step-by-step "learn my voice" card.
- `enrol.css` (112): the voice enrolment card's styles.
- `enrol-model.js` (151): the plain view model behind the voice enrolment card.
- `gate-panel.js` (154): the last voices ARVEX ignored, for tuning the voice match.
- `gate-panel.css` (114): the voice panel's styles.
- `notes-sign.js` (57): the "Taking notes" sign on the face and the side screens.
- `notes-sign.css` (79): the notes sign's styles.
- `trail.js` (136): the particle trail when ARVEX moves a window to another screen.

## web/: page, layout and styles

- `index.html` (168): the face page on the PC.
- `layout.js` (69): switches between the "desk" and "tv" layouts.
- `layout.css` (152): the two layouts' styles ("tv" is big enough to read from the sofa).
- `style.css` (188): the face's base styles and text sizes.
- `style-overlays.css` (173): keys, toast, sound button, captions, the memory page and the capture flash.
- `style-sleep.css` (49): sleep, the held face and the frame-rate counter.
- `style-timers.css` (112): the timers and alarms dock.
- `icon.svg` (1): the page icon.
- `icon.ico` (binary): the Windows icon.

## web/: side screens and startup

- `screen.html` (46): a screen beside the face: black until the startup sand reaches it, then a landscape.
- `screen.js` (123): the side screen's sand arrival and landscape.
- `screen.css` (86): the side screen's styles.
- `stream.js` (182): the startup sand, one stream that sweeps across all the screens.

## web/: usage page

- `usage.html` (20): the private page showing Claude usage per brain source.
- `usage.js` (47): fills the page for today, this week and this month.
- `usage.css` (28): the usage page's styles.

## web/phone/: the iPhone app

Page and shell:

- `index.html` (198): the phone app's page (the web/ face page has the same name).
- `phone.css` (172): the phone layout: the face full screen, a small bar and a message box.
- `manifest.webmanifest` (15): makes the page installable on the home screen.
- `sw.js` (74): service worker that keeps the app's files so it still opens when ARVEX is closed.
- `icon-180.png` (binary): the small home-screen icon.
- `icon-192.png` (binary): the home-screen icon Chrome on Android uses.
- `icon-512.png` (binary): the large home-screen icon.
- `icon-maskable-192.png`, `icon-maskable-512.png` (binary): Android's round-cropped icons, the logo inside the
  middle 80% (#2147).

The phone page, split out of `phone.js` in #1860:

- `phone.js` (30): the last few glue lines of the page.
- `phone-core.js` (88): the PC's face on the phone and the shared state of the page.
- `phone-link.js` (173): the WebSocket to ARVEX, starting ARVEX from the phone and checking the link.
- `phone-pair.js` (47): pairing with a code and keeping the device token.
- `phone-messages.js` (93): what each message from ARVEX does on the phone.
- `phone-mic.js` (178): listening on the phone, hands-free or after Talk.
- `phone-clip.js` (72): turns heard sentences into a WAV clip and sends it to ARVEX.
- `phone-sound.js` (153): ARVEX's voice on the phone: the Sound chip and the clip queue.
- `phone-sand.js` (135): the startup sand into the face, with the opening music.
- `phone-alerts.js` (75): the service worker sign-up and Web Push alerts.
- `phone-panels.js` (83): the message box, Stop, and the glue for the panels.
- `events.js` (43): phone-side events for ARVEX's log (clips, socket drops).

Panels:

- `dashboard.js` (158): the Dashboard: what the PC is doing now, and one big Stop.
- `approve.js` (174): the confirm card and Face ID approval.
- `quick.js` (164): Quick actions: open an app, run a command, start a job.
- `quick-views.js` (118): Quick actions' pickers and screenshot view.
- `quick-lines.js` (24): Quick actions' fixed values and lines.
- `phone-quick.css` (56): Quick actions' styles.
- `preview.js` (187): the preview of a Short, opened from its "Short ready" push.
- `preview-view.js` (70): the preview's text sections (script, captions, credits, AI label).
- `preview-media.js` (111): the preview's storyboard stills and video.
- `preview-lines.js` (32): the preview's fixed values and lines.
- `phone-preview.css` (49): the preview's styles.

When ARVEX is off:

- `starting.js` (115): asks the PC's always-on starter to start ARVEX and shows progress.
- `stopped.html` (22): the "ARVEX is stopped" page served by the starter.
- `stopped.js` (145): the stopped page's Start button and progress.
- `stopped.css` (11): the stopped page's styles.

## web/sounds/

- `opening-abyss.mp3` (binary): one opening music choice.
- `opening-collapse.mp3` (binary): the other opening music choice.

## web/youtube/scenes/

- `title.html` (81): a long video's title scene.
- `steps.html` (98): the steps scene.
- `tool.html` (89): the tool scene.
- `outro.html` (85): the outro scene.

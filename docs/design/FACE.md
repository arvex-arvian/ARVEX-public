# The holographic face

The face is a single canvas (`web/face.js`) drawn with plain 2D canvas and additive blending, with its thousands of particles drawn on the graphics chip (`web/particles-gl.js`, WebGL). It needs no libraries.

## How the figure is drawn

The look matches a frame of the reference video Dilshan shared (the "humanoid view"). It is a flat, front-on figure, not a 3D head. It has no drawn eyes, nose or mouth, because the reference has none.

The proportions were measured from that frame. The head is about half the screen height, and its outline is a table of measured half widths (`HEAD` in `web/face.js`). Rendered at the same size and laid over the reference, the outline follows it closely from the crown to the shoulders.

All drawing is in **head units**: 1 unit is the height of the head, and (0, 0) is the middle of the head.

- **Silhouette**: one outline runs from the crown down each side. The head has a round crown, small ears, cheeks that stay wide past the middle and a broad rounded chin. A short neck flares into sloping shoulders that leave the bottom of the screen. It is stroked five times, from a wide soft glow to a hot cyan line, and the inside is filled dark so the rings and mountains sit behind the figure.
- **Contour lines**: thin lines fill the face like a topographic map. They follow the crown at the top and the chin at the bottom, ripple most around the core, and the waves drift sideways. One gradient colours them, wider than tall, so they are orange around the core and blue elsewhere.
- **Neck and chest**: dotted lines, like streams of particles. A few rows sag across the neck under the chin. Lines flow down from the neck along the shoulders, and nested arches sit over each side of the chest.
- **Core**: a wide, flat orange glow low in the middle of the face, with a hot yellow band. It breathes on its own and swells with ARVEX's voice.
- **Veins**: gold lightning. Two bolts on each side run down the neck in a V and join into one stem above a sparkling blue **node** on the chest. They re-strike about ten times a second.
- **Spray**: a plume of particles rises from the crown to the top of the screen, and particles shed off the sides of the head and the shoulders.
- **Rings**: thin dotted rings behind the head that slowly turn. **Ripples** run outward every few seconds at rest, and on each voice peak while listening (the user's mic) or speaking (ARVEX's voice).
- **Mountains**: bright blue particle ranges rise on both sides at shoulder height, brightest along their ridges, with gold lightning in their lower slopes. They drift slowly outward.
- **Status label**: a small `STATUS: LISTENING` label up and to the right of the head, as in the reference. It is the only text on screen at rest.
- **Swirl-in**: on load, particles stream out of a point of light and land on the outline while it traces itself from the crown down, and then the lines fill in from the top. `face.replayIntro()` plays it again.
- **Bloom and haze**: the finished frame is shrunk and laid back over itself, soft and enlarged, for the neon glow, and a faint blue haze lights the screen around the figure.

## The rest of the screen

The title, clock, status line and key hints are hidden at rest, because the reference shows only the figure. They show for 4 seconds on load, fade in when the mouse moves or a key is pressed, and fade out 4 seconds later. While ARVEX is offline they stay up, so the "Reconnecting" line and the Offline pill are visible. Spoken lines (subtitles), the type box, errors and the captions still show as before. Screen readers still hear the status line.

## States

| State | Colour | Motion | Driven by |
| --- | --- | --- | --- |
| idle | dim blue | slow waves, a ripple every few seconds, a dim core | time |
| listening | bright blue | rings and spray at full strength, waves and ripples follow the voice | mic level from the backend |
| thinking | amber | lines flow fast, rings spin faster | time |
| speaking | blue | the core swells and the lines ripple with the voice, ripples on voice peaks | loudness of ARVEX's voice (Web Audio analyser) |

All state values ease over a few hundred milliseconds, so state changes never flash.

## Captions

Two big centred lines from the reference reel, drawn as HTML over the canvas (`#caption` in `web/index.html`, styled in `web/style.css`, driven by `web/app.js`):

- **"Opening humanoid view"** types itself in during the swirl-in on load, then fades out.
- **"Go ahead"** appears each time ARVEX starts listening. It fades out as soon as the mic level shows the user is talking, after 3.5 seconds, or when the state changes.

"Go ahead" shows once per listening turn, so a repeated listening message does not bring it back. The timings and the talking level are in `CAPTION` at the top of the captions block in `web/app.js`.

With `prefers-reduced-motion` the opening line appears without typing. The captions are hidden from screen readers, because the status line already announces each state.

## TV layout

For reading the face from the sofa, about 3 m from a 65" TV (#83). `ARVEX_FACE_LAYOUT=tv` starts in it, "TV mode" or **D** switches it until restart, and `?layout=tv` or `?layout=desk` in the face's address wins over the setting there (an unknown value is ignored; a switch by voice or **D** still wins). `web/layout.js` sets `body[data-layout]`; every size is a token, desk values next to the rules that use them and the TV values in one block in `web/layout.css`, in `vh` and `vmin` so 1080p and 4K look alike.

- Spoken lines are 4.4vh (ARVEX) and 3.5vh (Dilshan): never under 1/30 of the screen height, at most about 40 characters a line, on a soft dark backing. The status line, captions, timers, errors, the Offline pill and the call, confirm and list cards are about twice their desk size, and wrap instead of cutting text off. The state word stays up; the key hints don't show.
- The figure stays centred. A **state halo** round the head tells the states apart without reading: dim and breathing for idle, ice cyan and pulled in for listening (plus the mic level), an amber arc sweeping round once every 1.2 s for thinking, deep blue and pumping with the voice for speaking. Only `opacity` and `transform` animate. On contour, idle is dimmer and listening and speaking stronger (`TOKENS.tv` in `web/face.js`).
- Switching fades the text in over 250 ms; text never animates its size. With `prefers-reduced-motion` there is no sweep and no scaling: thinking steps its ring's opacity every 1.6 s instead.

## Tuning tokens

Everything visual is in `TOKENS` at the top of `web/face.js`. The silhouette's proportions are the constants under `the silhouette` just below it.

| Token | Meaning |
| --- | --- |
| `background` | Background RGB |
| `bloom` | Strength of the neon glow over everything. A slow PC turns it off as the last quality step; set 0 to turn it off always |
| `headSize` | Head height as a fraction of screen height (narrow screens shrink it so the shoulders fit) |
| `centerY` | Where the middle of the head sits, as a fraction of screen height |
| `transition` | How fast state values ease |
| `intro` | Seconds for the swirl-in on load |
| `emitter` | Where the swirl-in starts, in head units |
| `lineGap` | Spacing of the contour lines in the face |
| `core` | Where the orange core sits and how far it reaches |
| `coreColor`, `coreHot` | The core's orange and its hot centre |
| `vein` | Colour of the gold veins |
| `rings` | Number of rings behind the head, the first ring's radius and the gap between them |
| `spray` | Number of particles in the plume and around the outline |
| `TIMER` (in `web/app.js`) | The timer dock: how many rings show (3), the last-minute colour change (60 s), when an alarm chip becomes a ring (600 s), and the "done" breaths. Colours and size are `--timer-*` in `web/style.css` |
| `STOPWATCH` (in `web/app.js`) | The stopwatch in the timer dock (#708): the dot's lap (60 s), how long the final time holds after "stop" (2.5 s) and its fade (400 ms), and when the number switches to the smaller `h:mm:ss` size (1 hour). Colours, dot size and timings are `--stopwatch-*` in `web/style.css` |
| `landscape` | Point count, blue and gold colours, brightness and drift speed of the mountains |
| `ripples` | Ripple lifetime, how often one ripples out at rest, how many can show at once, the voice level that sends one (`peak`) and the shortest gap between them |
| `states.<name>.color` | Outline and line colour |
| `states.<name>.bright` | Overall brightness |
| `states.<name>.wave` | How much the contour lines ripple |
| `states.<name>.flow` | How fast the lines, spray and rings move |
| `states.<name>.core` | Brightness of the orange core |
| `states.<name>.rings`, `spray`, `veins`, `land` | Strength of the rings, spray, veins and mountains |

CSS colours for the HUD live in `:root` in `web/style.css`.

## Previewing

With ARVEX (or just the server) running, open:

- `http://127.0.0.1:8765/?demo` cycles all four states every 5 seconds with fake mic and voice levels.
- `http://127.0.0.1:8765/?state=thinking` holds one state.
- Add `&theme=blue-green` (or `blue-purple`, `burgundy-gold`, `white-rose`) and `&face=` to either, to preview a proposed screen-look theme on any design (#1239). V cycles the designs and keeps the theme. The voice command comes in a later PR.

## Accessibility and performance

- `prefers-reduced-motion` slows all motion to about a third, skips the swirl-in, re-strikes the veins only every 1.5 seconds, turns off the mountain twinkle, and keeps only the ripples that answer the voice.
- The contour lines are drawn as one path per group, coloured by one gradient, so the canvas strokes only a handful of times per frame.
- The bloom works on a quarter-size and an eighth-size copy of the frame. Set `bloom` to 0 to turn it off.
- **Particles on the graphics chip.** The mountain, spray, node and swirl particles (about 13,000) are collected each frame and drawn by WebGL in one call (`web/particles-gl.js`), then laid over the canvas right after the figure's black fill, so the drawing order and the look don't change. Each square gets exact edge coverage, like the canvas's own `fillRect`, so moving particles don't shimmer. Mountain particles behind the figure are dimmed as the black fill would have dimmed them. Without WebGL (or with `?gpu=0`, for comparing) the same particles are drawn with the 2D canvas. In a headless browser this cut the drawing work per frame from about 15 ms to 5 ms; a frozen frame drawn both ways differs by under 1 out of 255 on average ([before and after](face-gpu-before-after.jpg), before on top).
- **Work done once.** Each face line's points, ripple strength and the face's relief under it (for nine mouth openings, blended between) are worked out when the face starts, not every frame.
- **Quality steps.** The face aims for 60 fps on any screen (a 120 Hz screen at 70 fps counts as smooth). Once a second it checks its frame rate (`paceStep` in `web/face.js`). Two seconds in a row under 50 fps step the quality down one step: 85% canvas resolution, then 70%, then half the particles, and only then the bloom. Eight smooth seconds step it back up. If a step up turns slow again within 12 seconds, it stays a step lower from then on, so it doesn't keep flipping. Frames in a hidden window don't count, and the side screens keep their own low frame rate.
- **Frame-rate counter.** Start ARVEX with `--debug` (or press **P** on the face) to see the frame rate, the slowest frame, the quality step and whether the graphics chip is drawing, in the bottom left corner. With `--debug`, ARVEX's log also gets the numbers once a minute. If the face was already open when ARVEX started, `--debug` can't reach it: press **P** there instead.
- The mountain ridges are looked up from a precomputed table rather than computed for each particle every frame.
- Lines and the outline stop at the bottom of the screen, so nothing is drawn off screen.
- Device pixel ratio is capped at 2.

# Air Drums (drum version of the "Invisible Violin" reel)

Reel: https://www.instagram.com/reel/DdEowvMSAPV/ by @creativelyange, 27s, 9 Sep 2026. A webcam hand-tracking instrument demo (vibe-coded toy, not a product). Reel notes live on PRIVATE at C:\Users\User\Downloads\reel-DdEowvMSAPV\notes.md.

Our original version: `index.html`, one file, no build step.
- The kit is drawn in canvas like a real one (shells, chrome rims and lugs, snare wires, sheen on the cymbals, stands, tom mount, floor-tom legs, kick pedal), lit from the top-left. Hit areas are the drawn top surfaces.
- 7 on-screen pads (hi-hat, crash, snare, 3 toms, kick) over a mirrored webcam feed.
- Each hand holds a wooden stick that follows the finger (tip = index fingertip, angle along the knuckle line, lightly smoothed); the tip is the hit point; a fast downward flick inside a pad = hit, speed sets volume.
- Sound (`sound.js`, #1278): licence-free samples from `samples/` when they are there (see `samples/SAMPLES.md`), else a synthesised kit. Volume and brightness follow hit speed; the snare's wires buzz; the hi-hat is open until the pedal closes it (hold **Q**), and closing it chokes the ring. The AudioContext is set for low delay and every sound starts at once.
- Fallback: click pads or keys A S D F G H J.
- Record and loop (`looper.js`, #1275): **R** records your hits (which drum, how hard, when; nothing from the camera), **L** loops them under your playing, **C** clears.
- "ARVEX, open drum studio" opens `index.html` as a file in Chrome, or Edge (never the default browser, never from ARVEX's server); the camera starts only from the page's Start button. Opened as a file, the page can't read `samples/`, so the synthesised kit plays.
- Hit effects, all bigger for harder hits: drum and kick shake, white hit flash, a coloured ripple ring per hit, damped cymbal swing, and a short fading trail behind each stick. Reduced motion turns off shake and swing and softens flash and rings.
- Hand tracking: MediaPipe tasks-vision 0.10.14 from jsdelivr (needs internet and camera permission).

Not yet tested with a real camera. Ideas for v2: kick by foot-less gesture (fist drop), recording and loop, ARVEX HQ tab, short demo video for Shorts/Reels.

# Holo Explorer (prototype, #1229)

A throwaway spike based on a reel Dilshan liked, an AR "holographic CAD viewer": a glowing 3D object over the mirrored webcam, controlled by hand.

- Open `index.html` over HTTPS (live copy: `https://dilshan.example-tailnet.ts.net/hq/holo-explorer.html`). Choose **Start with camera** or **Mouse mode**.
- Hands: pinch and hold = spawn; fist = move; point and flick = spin; two fists pulled apart = explode; clap = assemble.
- Mouse: S = spawn, drag = move, shift-drag = spin, E = explode, C = assemble.
- Loads three.js and MediaPipe Hands from CDNs. Hand tracking runs in the browser, and no camera frames leave the PC.

Prototype only. Nothing in `arvex/` imports it.

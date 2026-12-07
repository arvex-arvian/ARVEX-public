# X-ray mirror (#1931)

Idea from a reel Dilshan sent (22 Nov): the webcam tracks the face and hands, and a skull and hand bones follow them
on screen. **Our own build, prototype stage.** Nothing here has used a camera yet.

- `xray.js`: the geometry, pure functions: `handBones(points)` turns MediaPipe's 21 hand points into the bones of each
  finger (metacarpal and phalanges, the thumb with its three), and `skullBox(face)` places, sizes and tilts a skull
  from four face landmarks (outer eye corners, forehead, chin), so it turns and grows with the head.
- `xray-draw.js` (#2190): `drawScene(ctx, {hands, face}, w, h)` draws the bones and skull as a glowing X-ray,
  mirrored left-right, and says what it drew. `test-points.js` is a made-up hand and face, so `index.html` shows
  the overlay with no camera (its "Start camera" button is there but not wired yet).
- Next: wire the "Start camera" button (the camera starts only from it; frames stay in the browser) to MediaPipe
  Hand and Face Landmarker, and draw over a dimmed mirror image instead of the dark background.
  Then "ARVEX, scan me" opens it, like "open drum studio" (#1275).
- Anatomy models: BodyParts3D (CC BY-SA 2.1 JP) can come later for a 3D look, with the attribution here and on
  screen. Until then the drawings are our own simple shapes, so there's nothing to attribute.

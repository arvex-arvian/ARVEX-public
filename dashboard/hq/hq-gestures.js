"use strict";
/* ARVEX HQ: hand gestures for the CARDS and MAP tabs (#1218, Dilshan's pick: option A in mockups/hq-hand-gestures-preview.html).
 *
 *   hand swiped left or right = the ring moves one card (MAP: the next group)
 *   all five fingertips pinched together = select the front card (pinch again with a card open = close it)
 *   the pinch bursting open into a wide hand = expand the selected card into its detail panel
 *
 * Pure rules, no page: hq-hand.js feeds it one frame of MediaPipe hand landmarks at a time, and
 * tests/hand_harness.js runs it in node. Landmarks are 21 points {x, y} in 0..1 camera coordinates
 * (x is NOT mirrored here; a hand moving to the user's right lowers the camera x).
 *
 * #1223 (Dilshan's test on 3 Nov: swipe did nothing, cards opened without an open palm). Checked against real
 * MediaPipe landmarks from his gesture video (tests/fixtures/hand_img0994.json):
 *   - a swiping hand is motion-blurred, so its shape flickers; a swipe now needs only straight fingers (no fist),
 *     a smaller move (about half a hand width) and survives a dropped frame.
 *   - "open" used to be true for a relaxed hand and even during the pinch. Open now means fingers straight AND
 *     spread AND the thumb well away from the index finger, and expand needs a BURST: the open hand must come
 *     within 0.4 s of the fingertips being together, on two frames in a row. Slowly relaxing after a pinch keeps
 *     the card selected without opening it.
 *
 * #1225 (his iPhone retest, 3 Nov, 78 s screen recording; landmarks re-tracked from the camera preview in
 * tests/fixtures/hand_retest_1225.json):
 *   - he swipes by flicking the hand from the wrist; the fingertips sweep a lot while the palm hardly moves, and the
 *     hand is so close to the phone that the wrist is off screen. A swipe now follows the FINGERTIPS, fast
 *     (0.12 of the frame width in 0.22 s), with no "straight fingers" check (that check needs the wrist).
 *   - pinches up close measured a little looser (0.32-0.38), so closing a card failed for 15 s. The pinch threshold
 *     is now 0.42 with the thumb within 0.4 hand sizes of the index tip, on 2 frames in a row (so one blurred
 *     frame mid-wave isn't a pinch).
 *   - landmarks come in 0..1 of width and height; a portrait phone camera squashed every distance up and down.
 *     feed() now takes the camera's height/width and measures in width units.
 */
(function () {
  const TIPS = [4, 8, 12, 16, 20], PIPS = [6, 10, 14, 18], SWEEP = [8, 12, 16];
  const G = {
    BUNCH_ON: 0.42, BUNCH_OFF: 0.52,  // five-finger pinch: fingertips' spread around their centre, in hand sizes
    GAP_ON: 0.4, GAP_OFF: 0.7,       // ...and the thumb tip this close to the index tip (stops a flat hand with fingers together counting)
    TIGHT_BUNCH: 0.5, TIGHT_GAP: 0.6,  // "fingertips still nearly together" (both): where a burst starts; a fist is not
    OPEN_BUNCH: 0.85, OPEN_GAP: 1.0, OPEN_EXT: 1.15, // a wide open hand: tips spread, thumb out, fingers straight
    PINCH_FRAMES: 2,                  // a pinch must show on this many frames in a row (one blurred frame isn't a pinch)
    BURST_MS: 400, OPEN_FRAMES: 2,    // the open hand must follow fingertips-together this fast, held this many frames
    SWIPE_MS: 220, SWIPE_DX: 0.12,    // a swipe: the fingertips sweep this much of the frame width this fast
    SWIPE_SLOPE: 1.0,                 // ...and at least as much sideways as up or down
    SWIPE_GAP: 0.45,                  // ...with the thumb away from the fingers (not a pinch or a fist)
    GAP_MS: 200,                      // a dropped frame shorter than this doesn't break a swipe
    SETTLE_MS: 150,                   // no swipes until the hand has been tracked this long (a hand coming in jumps)
    PINCH_QUIET_MS: 400,              // no swipes this soon after the fingertips were together (the hand moves when it opens)
    COOLDOWN_MS: 400,                 // one card per swipe
    RETURN_MS: 700,                   // the hand swinging back after a swipe doesn't count as a swipe the other way
    PICK_MS: 4000,                    // a selected card lets go after this long
  };
  const d = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
  const mean = ps => ({ x: ps.reduce((s, p) => s + p.x, 0) / ps.length, y: ps.reduce((s, p) => s + p.y, 0) / ps.length });

  // aspect = camera height / width (0.75 for a 640x480 laptop camera, 1.33 for a portrait phone). Every distance is
  // measured in widths of the frame, so up-and-down and sideways count the same.
  function shape(raw, aspect = 0.75) {
    const p = raw.map(q => ({ x: q.x, y: q.y * aspect }));
    const size = d(p[0], p[9]) || 1e-6, palm = mean([p[0], p[5], p[9], p[13], p[17]]);
    const tips = TIPS.map(i => p[i]), mid = mean(tips);
    const bunch = Math.max(...tips.map(t => d(t, mid))) / size;
    const gap = d(p[4], p[8]) / size;
    const ext = PIPS.reduce((s, j, k) => s + d(p[TIPS[k + 1]], p[0]) / (d(p[j], p[0]) || 1e-6), 0) / 4; // >1 straight, <1 curled
    const open = ext > G.OPEN_EXT && bunch > G.OPEN_BUNCH && gap > G.OPEN_GAP;
    const tight = bunch < G.TIGHT_BUNCH && gap < G.TIGHT_GAP;
    return { size, palm, sweep: mean(SWEEP.map(i => p[i])), bunch, gap, ext, open, tight };
  }

  // One tracker per camera session. feed(landmarks | null, ms, panelOpen, aspect) returns a list of actions (often empty):
  // {act: "step", dir: 1 | -1}  {act: "select"}  {act: "unselect"}  {act: "expand"}  {act: "close"}
  // dir follows a finger drag: the hand moving to the user's right is dir 1 (the same as dragging the ring right).
  function tracker() {
    let hist = [], bunched = false, pinchRun = 0, picked = null, coolUntil = 0, last = null, tightAt = -1e9, openRun = 0, seen = -1e9, since = null;  // since: when this sighting of the hand began
    const letGo = (t, out) => { if (picked !== null && t - picked > G.PICK_MS) { picked = null; out.push({ act: "unselect" }) } return out };
    return function feed(p, t, panelOpen, aspect) {
      if (!p) {                                       // a short dropout keeps the swipe history; a long one starts over
        if (t - seen > G.GAP_MS) { hist = []; bunched = false; openRun = 0; pinchRun = 0; since = null }
        return letGo(t, []);
      }
      seen = t; if (since === null) since = t;
      const s = shape(p, aspect);
      const wasBunched = bunched;
      const closeNow = s.bunch < G.BUNCH_ON && s.gap < G.GAP_ON;
      pinchRun = closeNow ? pinchRun + 1 : 0;
      bunched = bunched ? (s.bunch < G.BUNCH_OFF && s.gap < G.GAP_OFF) : pinchRun >= G.PINCH_FRAMES;
      if (s.tight || bunched) tightAt = t;
      openRun = s.open ? openRun + 1 : 0;
      if (bunched && !wasBunched) {                   // a new five-finger pinch
        hist = [];
        if (panelOpen) return [{ act: "close" }];
        picked = t; return [{ act: "select" }];
      }
      if (bunched && picked !== null) picked = t;     // holding the pinch keeps the card selected
      if (bunched || panelOpen) { hist = []; return [] }
      if (picked !== null && openRun >= G.OPEN_FRAMES && t - tightAt <= G.BURST_MS) {   // the pinch burst open
        picked = null; hist = []; coolUntil = t + G.COOLDOWN_MS; return [{ act: "expand" }];
      }
      const out = letGo(t, []);
      if (s.gap < G.SWIPE_GAP || t - tightAt < G.PINCH_QUIET_MS || t - since < G.SETTLE_MS) { hist = []; return out }
      hist.push([t, s.sweep.x, s.sweep.y]);
      while (hist.length && t - hist[0][0] > G.SWIPE_MS) hist.shift();
      if (t < coolUntil || hist.length < 2) return out;
      const a = hist[0], dx = s.sweep.x - a[1], dy = s.sweep.y - a[2];
      if (Math.abs(dx) < G.SWIPE_DX || Math.abs(dy) > Math.abs(dx) * G.SWIPE_SLOPE) return out;
      const dir = dx < 0 ? 1 : -1;                    // camera x falls as the hand moves to the user's right
      if (last && last.dir !== dir && t - last.t < G.RETURN_MS) { hist = []; return out }
      hist = []; coolUntil = t + G.COOLDOWN_MS; last = { dir, t };
      if (picked !== null) { picked = null; out.push({ act: "unselect" }) }
      out.push({ act: "step", dir });
      return out;
    };
  }
  globalThis.HQ_GESTURES = { G, shape, tracker };
})();

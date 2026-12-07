# ARVEX Air Control spike (#1207)

Dilshan picked **A + C** on 2 Nov 2026 from `design-preview.html` (the approved look; open it in a browser).
Idea source: an Instagram reel of an Apple Watch "air mouse" app that moves the cursor with the wrist and
flicks a window from the monitor down to the laptop. ARVEX does it with the webcam instead, and by voice.

This folder is a throwaway spike. Nothing in `arvex/` imports it.

## Try it (Windows)

Double-click `run-air-control.bat`. The first run makes a private `.venv` here and downloads the 7 MB hand
model. A small preview window shows what the camera sees.

| Gesture | Does |
| --- | --- |
| Point with the index finger | Moves the mouse (the box in the preview = the whole desktop) |
| Quick pinch, thumb + index | Left click |
| Pinch thumb + middle finger | Right click |
| Pinch and hold (0.35 s) | Grabs the window under the cursor; move to drag it |
| Flick while holding, then let go | Throws the window to the screen you flicked towards (down = laptop) |
| Hide your hand / SPACE / Q | Stops control / pauses / quits |

## Files

- `gestures.py`: pure logic (mapping, smoothing, pinch, grab, flick, which screen a flick points at). Tested.
- `win32.py`: cursor, clicks, screens, window under the cursor and moving it, through ctypes.
- `air_mouse.py`: camera loop with MediaPipe's hand landmarker.
- `phone-demo.html`: the same gestures in a phone browser (finger as trackpad, or the phone camera when served over HTTPS, e.g. HQ on Tailscale).
- `test_gestures.py`: `python -m pytest prototypes/air-control/test_gestures.py` (7 tests).

## Findings so far

- The MediaPipe hand landmarker (tasks API, checked with mediapipe 1.2.0) found the hand in 215 of the 468
  frames of the reel itself, which is mostly blurred, off-frame shots. A hand held up to a webcam is easier.
- **C (voice) is mostly built already.** `arvex/skills/windows.py` (#238) handles "move Chrome to screen 2" and
  "put this on the next screen". It does not yet know screen nicknames like "the laptop", and the face does not
  show the particle fly-over from the preview.

## Build tickets after the spike

1. Air Control skill: port `gestures.py` into `arvex/`, "turn air control on/off" by voice, off by default,
   uses the existing camera switch (#97), never runs while the camera is off.
2. Throw windows: reuse `winman` and `monitors` for the flick, so it respects ARVEX's own face screens.
3. Face cursor: the glowing ARVEX dot and pinch ring on screen while Air Control is on.
4. Voice: screen nicknames ("move this to the laptop") in the windows skill, using `ARVEX_MONITOR_NAMES`.
5. Face: particle trail when a window is moved by voice or flick.

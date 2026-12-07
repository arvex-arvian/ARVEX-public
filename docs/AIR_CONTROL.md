# Air Control

Move the mouse with your hand in front of the webcam (#1209). It is off at every start and never runs while
the camera is off.

## One-time setup

ARVEX never downloads anything for Air Control. You do these steps once, by hand:

1. In the ARVEX folder: `.venv\Scripts\pip install -r requirements-air-control.txt` (mediapipe and headless
   OpenCV; optional, not core dependencies).
2. Download Google's MediaPipe hand landmarker model, `hand_landmarker.task` (float16, about 7.5 MB), from the
   official MediaPipe models bucket linked on
   [ai.google.dev: Hand landmark detection](https://ai.google.dev/edge/mediapipe/solutions/vision/hand_landmarker#models),
   and save it as `data\models\hand_landmarker.task` (or set `ARVEX_AIR_CONTROL_MODEL`). `*.task` files and
   `data/` are git-ignored.
3. Check the file before you use it: `Get-FileHash data\models\hand_landmarker.task -Algorithm SHA256` in
   PowerShell, and compare it with the pinned value below. If it differs, delete the file and download it again.

   Pinned SHA-256: **not pinned yet** (#1209 follow-up: hash a copy from Google's bucket once and write it here).

Licences: MediaPipe is Apache-2.0
([google-ai-edge/mediapipe LICENSE](https://github.com/google-ai-edge/mediapipe/blob/master/LICENSE)), and so is
OpenCV 4.5 and newer ([opencv/opencv LICENSE](https://github.com/opencv/opencv/blob/4.x/LICENSE)). The model's
terms are on Google's model card, linked from the hand landmarker page above.

ARVEX loads MediaPipe and the model from this PC only, so Air Control starts with the network blocked. Without
the setup, "turn air control on" says "Air control needs a one-time setup, see the docs." and nothing else
happens. The main `pytest` run does not need mediapipe or OpenCV.

## Using it

1. Say "turn the camera on" (or set `ARVEX_WEBCAM=true`), then "ARVEX, turn air control on".
2. ARVEX opens the camera and says "Sir, I need to control the mouse for air control, please stay away for
   about 5 seconds." Only after that line has been spoken does it take the mouse; then the cursor follows your
   index finger and the glowing ARVEX cursor rides along with it.
3. Quick thumb+index pinch = left click (on release). Thumb+middle pinch = right click. Holding a pinch never
   repeats and a long hold never clicks.
4. A fist held for half a second pauses. No hand for a second stops the cursor (it carries on when the hand
   comes back). A pause by fist or voice ends only with "resume air control".

It stops within a second, releases the webcam, removes the glowing cursor and says "OK sir, continue." for:
"turn air control off", the stop hotkey / "emergency stop", "turn the camera off", a locked screen, ARVEX
quitting, or Windows refusing the mouse (for example over an app running as administrator). Clicks are sent as
one down+up pair, so a mouse button is never left held down.

While it runs, `look_through_camera` answers "The camera is busy with air control." If Meetingport already holds
the webcam, Air Control can't open it and says so. Frames stay in memory: never saved, logged or sent anywhere.
Claude has no tool to turn Air Control on.

## Wall touch

A wall, a projected picture or a spare screen works like a touchscreen, inside Air Control (#1946). It is off
until you set `ARVEX_WALL_TOUCH=true`, and it never turns the camera on itself: Air Control must already be on.

1. **Calibrate once:** "calibrate the wall" (or "set up the wall"). ARVEX asks for a yes, then the face shows a
   target in each corner in turn (top left, top right, bottom right, bottom left): pinch on that corner of the
   surface. Corners that don't make a proper shape start again from the top left. After the fourth, touch is on.
2. **Use it:** a quick pinch on the surface clicks there; the cursor follows your finger while you pinch. It lands
   on the screen the face is on. A fist still pauses. Dragging moves the cursor only, no button is held.
3. **Later, even after a restart:** "turn wall touch on" (or "wall touch on", "start wall touch") uses the saved
   calibration straight away, with no corner targets. With nothing saved it says to calibrate first; if the
   calibration was made for a screen that isn't connected now (or the layout changed), it says to calibrate again.
4. "wall touch off" goes back to the normal air mouse. "is wall touch on?" answers on, calibrating, off, or not
   set up yet.

A good calibration is saved in `data\wall_touch.json`: only the four corner spots in the camera picture and the
screen's edges, never frames or hand points. A failed or abandoned calibration leaves the old file alone. Delete
the file to forget it.

## Settings

`ARVEX_AIR_CONTROL`, `ARVEX_AIR_CONTROL_MODEL` and `ARVEX_WALL_TOUCH` in [CONFIGURATION.md](CONFIGURATION.md).
The camera is `ARVEX_WEBCAM_INDEX`.

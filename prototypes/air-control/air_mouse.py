"""ARVEX Air Control spike (#1207): move the mouse with your hand in front of the webcam.

Point with your index finger to move. Quick pinch (thumb + index) = click. Thumb + middle finger = right click.
Pinch and hold = grab the window under the cursor; move to drag it; flick and let go to throw it to the screen
you flicked towards.

Keys in the small preview window: SPACE pause/resume, Q or ESC quit. Showing no hand also stops all control.
Run: run-air-control.bat (sets up a venv the first time).
"""

from __future__ import annotations

import sys
import time
import urllib.request
from pathlib import Path

import cv2
import mediapipe as mp
import win32
from gestures import Gestures, Rect, Smoother, desktop_of, monitor_at, place_on, throw_target, to_screen
from mediapipe.tasks import python as mp_tasks
from mediapipe.tasks.python import vision

HERE = Path(__file__).resolve().parent
MODEL = HERE / "hand_landmarker.task"
MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/"
             "hand_landmarker.task")
CYAN = (255, 224, 67)  # BGR of ARVEX's hologram cyan
AMBER = (71, 179, 255)
THROW_STEPS = 10  # frames of the jump animation


def ensure_model() -> Path:
    if not MODEL.exists():
        print("Downloading the hand model (7 MB, once)...")
        urllib.request.urlretrieve(MODEL_URL, MODEL)
    return MODEL


def open_camera(index: int = 0) -> cv2.VideoCapture:
    cam = cv2.VideoCapture(index, cv2.CAP_DSHOW)
    cam.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cam.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    cam.set(cv2.CAP_PROP_FPS, 30)
    if not cam.isOpened():
        sys.exit("No webcam found. Is another app (Teams, Meet) using it?")
    return cam


def glide(hwnd: int, start: Rect, end: Rect) -> None:
    """The 'jump' from the reel: a quick eased slide to the new screen."""
    for i in range(1, THROW_STEPS + 1):
        t = i / THROW_STEPS
        t = 1 - (1 - t) ** 3
        def mix(a: int, b: int, t: float = t) -> int:
            return round(a + (b - a) * t)

        r = Rect(mix(start.left, end.left), mix(start.top, end.top), mix(start.right, end.right),
                 mix(start.bottom, end.bottom))
        win32.move_window(hwnd, r)
        time.sleep(0.012)


def main() -> int:
    screens = win32.monitors()
    desk = desktop_of(screens)
    print(f"Screens: {len(screens)}  desktop {desk.width}x{desk.height}")
    options = vision.HandLandmarkerOptions(
        base_options=mp_tasks.BaseOptions(model_asset_path=str(ensure_model())),
        running_mode=vision.RunningMode.VIDEO, num_hands=1,
        min_hand_detection_confidence=0.6, min_hand_presence_confidence=0.6, min_tracking_confidence=0.5)
    cam = open_camera()
    smooth = Smoother()
    gest = Gestures(screen_width=desk.width)
    paused = False
    held: tuple[int, Rect, float, float] | None = None  # window, its rect at grab, cursor offset x, y
    status = "point to move"
    t0 = time.monotonic()

    with vision.HandLandmarker.create_from_options(options) as tracker:
        while True:
            ok, frame = cam.read()
            if not ok:
                continue
            now = time.monotonic()
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            result = tracker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb),
                                              int((now - t0) * 1000))
            points = [(p.x, p.y) for p in result.hand_landmarks[0]] if result.hand_landmarks else None
            view = cv2.flip(frame, 1)
            h, w = view.shape[:2]

            if paused or points is None:
                smooth.reset()
                for e in gest.update(None, (0, 0), now):
                    if e.kind == "drop":
                        held = None
                status = "PAUSED (space)" if paused else "show your hand"
            else:
                cursor = smooth(to_screen(*points[8], desk))
                win32.move_cursor(*cursor)
                for e in gest.update(points, cursor, now):
                    if e.kind == "click":
                        win32.click()
                        status = "click"
                    elif e.kind == "right_click":
                        win32.click(right=True)
                        status = "right click"
                    elif e.kind == "grab":
                        hwnd = win32.window_at(*e.at)
                        if hwnd:
                            r = win32.window_rect(hwnd)
                            held = (hwnd, r, e.at[0] - r.left, e.at[1] - r.top)
                            win32.bring_front(hwnd)
                            status = "grabbed - move, or flick to throw"
                    elif e.kind == "drag" and held:
                        hwnd, r, ox, oy = held
                        left, top = round(e.at[0] - ox), round(e.at[1] - oy)
                        win32.move_window(hwnd, Rect(left, top, left + r.width, top + r.height))
                    elif e.kind == "throw" and held:
                        hwnd, r0, _, _ = held
                        now_r = win32.window_rect(hwnd)
                        here = monitor_at(screens, *now_r.centre) or monitor_at(screens, *r0.centre) or screens[0]
                        target = throw_target(screens, here, e.direction)
                        if target:
                            glide(hwnd, now_r, place_on(r0, monitor_at(screens, *r0.centre) or here, target))
                            status = "thrown to the next screen"
                        else:
                            status = "no screen that way"
                        held = None
                    elif e.kind == "drop":
                        held = None
                        status = "dropped"
                # draw the hand on the preview
                for x, y in points:
                    cv2.circle(view, (int((1 - x) * w), int(y * h)), 3, CYAN, -1)
                tip = (int((1 - points[8][0]) * w), int(points[8][1] * h))
                cv2.circle(view, tip, 14 if gest.pinched else 9, AMBER if gest.grabbing else CYAN, 2)

            x0, y0, x1, y1 = 0.15, 0.10, 0.85, 0.75  # the active box (gestures.ACTIVE_BOX), mirrored
            cv2.rectangle(view, (int((1 - x1) * w), int(y0 * h)), (int((1 - x0) * w), int(y1 * h)), (80, 60, 30), 1)
            cv2.putText(view, f"ARVEX Air Control  |  {status}", (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.55, CYAN, 1)
            cv2.putText(view, "space pause   q quit", (10, h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1)
            cv2.imshow("ARVEX Air Control", cv2.resize(view, (480, 360)))
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord(" "):
                paused = not paused

    cam.release()
    cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

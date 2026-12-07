"""Meetingport (#1473): a virtual camera Google Meet can pick, showing Dilshan's webcam or ARVEX's face.

- `webcam.py`: the real webcam as a live stream (ffmpeg, newest frame only).
- `face.py`: look B, the particle face, drawn with numpy for a 16:9 camera frame.
- `vcam.py`: the OBS virtual camera through pyvirtualcam (optional, loaded on first use).
- `pump.py`: the thread that sends the webcam or the face to the virtual camera, 30 times a second.
- `mic.py`: mutes the browser's microphone while ARVEX covers him, and puts it back exactly as it was.

The voice commands and the hotkey are `arvex/skills/meetingport.py`. Video frames live in memory only: they are
never logged, saved or sent off the PC, and never reach Claude.
"""

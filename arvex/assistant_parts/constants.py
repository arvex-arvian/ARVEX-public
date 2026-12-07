"""Constants the assistant and its split-out parts share. `arvex/assistant.py` re-exports them.

Each is defined only here. Patching `arvex.assistant.X` still changes what `Assistant` reads; code in
`arvex/assistant_parts/` reads the value here, so a test of that code patches `arvex.assistant_parts.<module>.X`.
The moved code (`capture.py`, `mic.py`, `wake.py`, `routing.py`, `controls.py`, `speech_out.py`) reads `arvex.assistant`
names through `helpers._assistant()` at run time, so patching `arvex.assistant.X` reaches it.
"""

from __future__ import annotations

# Mic modes
OFF, WAKE, LISTEN, BARGE = "off", "wake", "listen", "barge"  # barge: only listening for the user cutting in
TALK = "talk"  # interruptions off: only "Arvex, ..." stops ARVEX while it talks (#655)

TRANSCRIBE_TIMEOUT = 30.0  # seconds to wait for speech to text
CONFIRM_SPEAK_TIMEOUT = 60.0  # the longest a confirmation line may take to be synthesised and played
MIN_SESSION_CLIP = 0.5  # seconds: a shorter sound in a guided session counts as silence

"""Computer-use spike. Usage: python run.py <notepad|calc|darkmode> [--save-shots]

Run only with the owner at the PC. Esc stops it (exit code 2).
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import threading
import time

from loop import MAX_SECONDS, MAX_STEPS, MAX_USD, Limits, run_task

FORBID = " Do not touch files, accounts, payments, browsers or network settings."
TASKS = {
    "notepad": "Open Notepad from the Start menu, type the line 'Hello from ARVEX', then close Notepad and "
    "choose Don't Save." + FORBID,
    "calc": "Open Calculator from the Start menu, compute 2+2, check the result shows 4, then close it." + FORBID,
    "darkmode": "Open Settings, go to Personalization > Colors, set the mode to Dark, confirm it, then set it "
    "back to Light and close Settings." + FORBID,
}


def _load_env() -> None:
    p = pathlib.Path(".env")
    if p.exists():
        for line in p.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "ANTHROPIC_API_KEY" and v.strip():
                os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


def _esc_listener(stop: threading.Event):
    from pynput import keyboard

    def on_press(key):
        if key == keyboard.Key.esc:
            stop.set()

    lst = keyboard.Listener(on_press=on_press)
    lst.start()
    return lst


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1 or args[0] not in TASKS:
        print(__doc__)
        return 1
    _load_env()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("Set ANTHROPIC_API_KEY in the environment or .env")
        return 1
    task = args[0]
    print(f"Task: {TASKS[task]}\nLimits: {MAX_STEPS} steps, {MAX_SECONDS:.0f} s, USD {MAX_USD}. Esc stops.")
    print("Screenshots go to the Anthropic API: close mail, chat and banking windows first.")
    if input("Type y to start: ").strip().lower() != "y":
        return 1
    for n in (3, 2, 1):
        print(n)
        time.sleep(1)

    import anthropic
    from screen import WindowsScreen

    model = os.environ.get("ARVEX_MODEL", "claude-sonnet-5-5")
    stop = threading.Event()
    listener = _esc_listener(stop)
    screen = WindowsScreen(str(pathlib.Path(__file__).with_name("shots")) if "--save-shots" in argv else None)
    try:
        client = anthropic.Anthropic(max_retries=1, timeout=30.0)
        res = run_task(TASKS[task], client, screen, Limits(), model=model, stop=stop)
    finally:
        listener.stop()
    row = {"task": task, "model": model, "real_size": screen.real_size, "shot_size": screen.shot_size, **vars(res)}
    out = pathlib.Path(__file__).with_name("results.json")
    rows = json.loads(out.read_text()) if out.exists() else []
    out.write_text(json.dumps(rows + [row], indent=2))
    print(json.dumps(row, indent=2))
    return 2 if res.outcome == "esc" else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

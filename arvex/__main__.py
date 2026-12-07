import multiprocessing
import sys

# The echo cancelling recorder runs in a spawned process that re-imports this file as "__mp_main__" (#676).
# Importing arvex.main there loads faster_whisper, mss, webview and sounddevice, which crash its PC sound
# recorder (#692), so the import stays inside the guard.
if __name__ == "__main__":
    multiprocessing.freeze_support()
    from .main import main

    sys.exit(main())

"""The pieces `arvex.main` starts ARVEX with: arguments, checks, wiring, faces, serving and shutdown.

Nothing here imports `arvex.main`, and nothing outside `arvex.main` imports this package at import time:
the echo recorder child re-imports `__main__` and must stay light (#676, #692).
"""

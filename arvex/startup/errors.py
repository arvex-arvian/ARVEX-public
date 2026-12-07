"""The error that stops ARVEX from starting."""

from __future__ import annotations


class StartupError(Exception):
    """ARVEX can't start; the message says why."""

"""The apps installed on this PC: a list, forgiving name matching, and the Windows calls behind a wrapper.

Open and close only ever act on an `App` found in the list, never on free text. Everything that
touches Windows sits in `RealWinApps`; tests use a fake with the same methods.

This module is a re-export shim (#1729): the list and matching live in `apps_catalog.py`, the command lines in
`apps_launch.py` and the Windows calls in `apps_win.py`. Every name that moved is imported back here, so
`from arvex.apps import X` keeps working.
"""

from __future__ import annotations

# Tests patch `arvex.apps.subprocess` and `arvex.apps.os`: the same modules apps_win.py calls.
import os  # noqa: F401
import subprocess  # noqa: F401

from .apps_catalog import (  # noqa: F401
    _FILLER,
    _SKIP_NAMES,
    DEFAULT_ALIASES,
    MATCH_MIN,
    TIE_MARGIN,
    App,
    AppCatalog,
    Match,
    WinApps,
    _score,
    default_folders,
    normalise,
    parse_aliases,
)
from .apps_launch import (  # noqa: F401
    _PROFILE,
    PROTECTED_EXES,
    chrome_tab_args,
    chrome_window_args,
    exe_name,
    find_chrome,
    find_edge,
    launch_args,
    select_pids,
)
from .apps_win import (  # noqa: F401
    _AUMID,
    _PS_PROCESSES,
    _PS_SHORTCUTS,
    _PS_STORE,
    POWERSHELL_TIMEOUT,
    RealWinApps,
    foreground_exe,
    window_exe,
)

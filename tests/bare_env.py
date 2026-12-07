"""A nearly empty environment for tests that start a child process with only the variables it is given (G#420).

Windows fills in folders like %SystemDrive%\\ProgramData from the environment; with SystemDrive missing, a child
can make a folder literally named "%SystemDrive%" in its working folder. So the few Windows basics always go
through, and the tests run the child in tmp_path, never in the repo folder.
"""

import os

WINDOWS_BASICS = ("SYSTEMROOT", "SYSTEMDRIVE", "TEMP", "TMP")


def bare_env(**given: str) -> dict[str, str]:
    """Only `given`, plus the Windows basics that are set here."""
    upper = {k.upper(): v for k, v in os.environ.items()}
    return {**{k: upper[k] for k in WINDOWS_BASICS if k in upper}, **given}

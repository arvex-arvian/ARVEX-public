"""Bitwarden backend, through the official ``bw`` CLI (free plan).

ARVEX sees only the items in the Bitwarden folder named exactly ``ARVEX``. The master password is typed,
handed to ``bw`` through the environment of that one call (never the command line) and dropped. The session
key lives only in memory and ends after the unlock time or on ``lock()``. ARVEX never edits Bitwarden.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .binding import clean_name, parse_binding
from .redact import REDACTOR
from .types import Binding, SecretMissing, SecretStr, UnlockProof, VaultError, VaultLocked

log = logging.getLogger(__name__)

FOLDER = "ARVEX"
BINDING_FIELD = "arvex-binding"
PASSWORD_ENV = "ARVEX_BW_PASSWORD"
SESSION_ENV = "BW_SESSION"
TIMEOUT_SECONDS = 30.0
NOT_FOUND = "Bitwarden CLI not found, see docs/SETUP_WINDOWS.md."


@dataclass(frozen=True)
class BwResult:
    returncode: int
    stdout: str


# runner(args, extra_env) runs one ``bw`` command. ``extra_env`` is added to the environment of that call only.
Runner = Callable[[list[str], Mapping[str, str]], BwResult]


def subprocess_runner(args: list[str], extra_env: Mapping[str, str]) -> BwResult:
    """The one place ``bw`` is started. No shell, a timeout, and stderr is dropped (it may echo input)."""
    try:
        done = subprocess.run(["bw", *args], env={**os.environ, **extra_env}, capture_output=True, text=True,
                              timeout=TIMEOUT_SECONDS, check=False, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise VaultError(NOT_FOUND) from None
    except subprocess.TimeoutExpired:
        raise VaultError("Bitwarden CLI took too long to answer.") from None
    except OSError as exc:
        raise VaultError(f"Couldn't start the Bitwarden CLI ({type(exc).__name__}).") from None
    return BwResult(done.returncode, done.stdout)


class BitwardenBackend:
    def __init__(self, runner: Runner = subprocess_runner, unlock_minutes: int = 60,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._run = runner
        self._ttl = max(1, unlock_minutes) * 60.0
        self._clock = clock
        self._session: SecretStr | None = None
        self._expires = 0.0

    @property
    def locked(self) -> bool:
        if self._session is not None and self._clock() >= self._expires:
            self.lock()
        return self._session is None

    def lock(self) -> None:
        self._session = None
        REDACTOR.clear()

    def unlock(self, proof: UnlockProof) -> None:
        raise VaultError("Type your Bitwarden password on the PC.")

    def unlock_with_password(self, password: SecretStr) -> None:
        """Called by ``python -m arvex vault unlock`` only. The password is never spoken or a command argument."""
        if not password:
            raise VaultError("The master password can't be empty.")
        result = self._run(["unlock", "--passwordenv", PASSWORD_ENV, "--raw"],
                           {PASSWORD_ENV: password.get_secret_value()})
        key = result.stdout.strip()
        if result.returncode != 0 or not key:
            self.lock()
            raise VaultError("Bitwarden didn't unlock. Check the master password, and that you ran 'bw login'.")
        self._session = SecretStr(key)
        REDACTOR.learn(self._session)
        REDACTOR.learn(password)
        self._expires = self._clock() + self._ttl

    def _bw(self, args: list[str]) -> list[Any]:
        session = self._session
        if self.locked or session is None:
            raise VaultLocked("The vault is locked.")
        result = self._run(args, {SESSION_ENV: session.get_secret_value()})
        if result.returncode != 0:
            self.lock()  # the session was probably refused; make the user unlock again
            raise VaultError("Bitwarden CLI failed. Unlock the vault again.")
        try:
            data = json.loads(result.stdout)
        except ValueError:
            data = None
        if not isinstance(data, list):
            raise VaultError("Bitwarden CLI gave an answer ARVEX can't read.")
        return data

    def _items(self) -> dict[str, dict[str, Any] | None]:
        """Items of the ARVEX folder by clean name. ``None`` marks a name used by more than one item."""
        folders = self._bw(["list", "folders"])
        ids = [f.get("id") for f in folders if isinstance(f, dict) and f.get("name") == FOLDER and f.get("id")]
        if len(ids) != 1:
            return {}
        found: dict[str, dict[str, Any] | None] = {}
        for item in self._bw(["list", "items", "--folderid", ids[0]]):
            if not isinstance(item, dict) or item.get("folderId") != ids[0]:
                continue
            try:
                name = clean_name(str(item.get("name", "")))
            except VaultError:
                continue
            found[name] = None if name in found else item
        return found

    def _item(self, name: str) -> dict[str, Any]:
        items = self._items()
        if name not in items:
            raise SecretMissing(f"No saved password named '{name}'.")
        item = items[name]
        if item is None:
            raise VaultError(f"More than one Bitwarden item is named '{name}'. Rename one.")
        return item

    def names(self) -> list[str]:
        return sorted(self._items())

    @staticmethod
    def _binding_of(name: str, item: dict[str, Any]) -> Binding:
        login = item.get("login") or {}
        targets = [u.get("uri") for u in (login.get("uris") or []) if isinstance(u, dict) and u.get("uri")]
        targets += [f.get("value") for f in (item.get("fields") or [])
                    if isinstance(f, dict) and f.get("name") == BINDING_FIELD and f.get("value")]
        if not targets:
            raise VaultError(f"'{name}' isn't usable: give it one login website or an '{BINDING_FIELD}' field.")
        if len(targets) > 1:
            raise VaultError(f"'{name}' isn't usable: it has {len(targets)} targets, it needs exactly one.")
        try:
            return parse_binding(str(targets[0]))
        except VaultError as exc:
            raise VaultError(f"'{name}' isn't usable: {exc}") from None

    def binding(self, name: str) -> Binding:
        return self._binding_of(name, self._item(name))

    def reveal(self, name: str) -> SecretStr:
        """Only the filler calls this."""
        item = self._item(name)
        self._binding_of(name, item)
        password = (item.get("login") or {}).get("password")
        if not isinstance(password, str) or not password:
            raise VaultError(f"'{name}' has no password in Bitwarden.")
        REDACTOR.learn(password)
        return SecretStr(password)

    def forget(self, name: str) -> None:
        raise VaultError("Delete it in Bitwarden. ARVEX never changes your Bitwarden data.")

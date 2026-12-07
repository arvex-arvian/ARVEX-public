"""Windows Credential Manager backend, through ``keyring``.

The user name and password live only in Credential Manager, as one entry per secret under the
``ARVEX/`` prefix. The SQLite store keeps the name, the bound app or site and the last-used time.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from ..store import Store
from .redact import REDACTOR, Redactor
from .types import Binding, SecretMissing, SecretStr, UnlockProof, VaultError, VaultLocked

PREFIX = "ARVEX/"
ACCOUNT = "vault"


class CredentialManagerBackend:
    def __init__(self, store: Store, keyring_module: Any = None) -> None:
        self._store = store
        self._keyring = keyring_module
        self.locked = False

    @property
    def _kr(self) -> Any:
        if self._keyring is None:
            try:
                import keyring
            except ImportError as exc:
                raise VaultError("The 'keyring' package is missing. Run scripts\\setup.bat again.") from exc
            self._keyring = keyring
        return self._keyring

    def _call(self, fn: Any, *args: str) -> Any:
        try:
            return fn(*args)
        except Exception as exc:  # keyring errors may echo arguments; say only the type
            raise VaultError(f"Credential Manager failed ({type(exc).__name__}).") from None

    def _row(self, name: str):
        rows = self._store.execute("SELECT kind, target FROM vault WHERE name = ?", (name,))
        if not rows:
            raise SecretMissing(f"No saved password named '{name}'.")
        return rows[0]

    def names(self) -> list[str]:
        return [r["name"] for r in self._store.execute("SELECT name FROM vault ORDER BY name")]

    def entries(self) -> list[tuple[str, Binding]]:
        rows = self._store.execute("SELECT name, kind, target FROM vault ORDER BY name")
        return [(r["name"], Binding(r["kind"], r["target"])) for r in rows]

    def exists(self, name: str) -> bool:
        return bool(self._store.execute("SELECT 1 FROM vault WHERE name = ?", (name,)))

    def binding(self, name: str) -> Binding:
        row = self._row(name)
        return Binding(row["kind"], row["target"])

    def add(self, name: str, user: SecretStr, password: SecretStr, binding: Binding) -> None:
        payload = json.dumps({"user": user.get_secret_value(), "password": password.get_secret_value()})
        self._call(self._kr.set_password, PREFIX + name, ACCOUNT, payload)
        REDACTOR.learn(password)  # the user name is not a secret: learning it would mask names in speech and logs
        self._store.execute(
            "INSERT INTO vault (name, kind, target, last_used_at) VALUES (?, ?, ?, NULL) "
            "ON CONFLICT(name) DO UPDATE SET kind = excluded.kind, target = excluded.target",
            (name, binding.kind, binding.target),
        )

    def _payload(self, name: str) -> dict[str, str]:
        if self.locked:
            raise VaultLocked("The vault is locked.")
        self._row(name)
        raw = self._call(self._kr.get_password, PREFIX + name, ACCOUNT)
        if raw is None:
            raise SecretMissing(f"The saved password '{name}' is missing from Credential Manager.")
        try:
            data = json.loads(raw)
            return {"user": str(data["user"]), "password": str(data["password"])}
        except (ValueError, KeyError, TypeError):
            raise VaultError(f"The saved password '{name}' is unreadable.") from None

    def reveal(self, name: str) -> SecretStr:
        """Only the filler calls this."""
        value = SecretStr(self._payload(name)["password"])
        self._store.execute("UPDATE vault SET last_used_at = ? WHERE name = ?",
                            (datetime.now(timezone.utc).isoformat(timespec="seconds"), name))
        return value

    def reveal_user(self, name: str) -> SecretStr:
        return SecretStr(self._payload(name)["user"])

    def forget(self, name: str) -> None:
        self._row(name)
        try:
            self._kr.delete_password(PREFIX + name, ACCOUNT)
        except Exception as exc:
            if type(exc).__name__ != "PasswordDeleteError":  # already gone is fine
                raise VaultError(f"Credential Manager failed ({type(exc).__name__}).") from None
        self._store.execute("DELETE FROM vault WHERE name = ?", (name,))

    def _feed(self, redactor: Redactor) -> None:
        """Push every saved password into the redactor and return nothing. A broken entry is skipped."""
        for name in self.names():
            try:
                raw = self._kr.get_password(PREFIX + name, ACCOUNT)
                data = json.loads(raw) if raw else {}
                redactor.learn(str(data.get("password", "")))
            except Exception:  # one bad entry must not stop the rest; say nothing about it
                continue

    def lock(self) -> None:
        self.locked = True
        REDACTOR.clear()

    def unlock(self, proof: UnlockProof) -> None:
        self.locked = False
        self._feed(REDACTOR)

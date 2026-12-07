"""Shared vault types: the secret wrapper, the binding, errors and the backend protocol."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, NoReturn, Protocol


class SecretStr:
    """Holds a secret. It prints as ``***`` everywhere; only ``get_secret_value`` returns the text."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def get_secret_value(self) -> str:
        return self._value

    def __str__(self) -> str:
        return "***"

    def __repr__(self) -> str:
        return "SecretStr('***')"

    def __format__(self, spec: str) -> str:
        return "***"

    def __bool__(self) -> bool:
        return bool(self._value)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, SecretStr) and self._value == other._value

    def __hash__(self) -> int:
        return hash(self._value)

    def __reduce__(self) -> NoReturn:
        raise TypeError("SecretStr cannot be pickled or copied")

    def __copy__(self) -> NoReturn:
        raise TypeError("SecretStr cannot be pickled or copied")

    def __deepcopy__(self, memo: object) -> NoReturn:
        raise TypeError("SecretStr cannot be pickled or copied")


class VaultError(Exception):
    """A vault problem. Messages never contain a secret value or user name."""


class SecretMissing(VaultError):
    """No secret with that name."""


class VaultLocked(VaultError):
    """The vault is locked."""


@dataclass(frozen=True)
class Binding:
    kind: Literal["app", "site"]
    target: str  # exe path or exact origin, e.g. "https://jira.example.com"


@dataclass(frozen=True)
class UnlockProof:
    """Placeholder for the unlock proof (voice plus hotkey); the real check arrives with the gate work."""

    kind: str = ""


class VaultBackend(Protocol):
    locked: bool

    def names(self) -> list[str]: ...
    def binding(self, name: str) -> Binding: ...
    def reveal(self, name: str) -> SecretStr: ...
    def forget(self, name: str) -> None: ...
    def lock(self) -> None: ...
    def unlock(self, proof: UnlockProof) -> None: ...

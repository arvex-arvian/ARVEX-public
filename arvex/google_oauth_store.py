"""Where the Google grant is kept: Windows Credential Manager, or memory for tests.
Moved out of `google_oauth.py` (#1730)."""

from __future__ import annotations

import json
from typing import Any, Protocol

from .google_oauth_base import Grant, OAuthError, StoreError
from .vault.redact import REDACTOR
from .vault.types import SecretStr

KEYRING_PREFIX = "ARVEX/oauth/"
KEYRING_ACCOUNT = "grant"


class TokenStore(Protocol):
    def load(self, product: str) -> Grant | None: ...
    def save(self, product: str, grant: Grant) -> None: ...
    def delete(self, product: str) -> None: ...


class MemoryTokenStore:
    """For tests."""

    def __init__(self) -> None:
        self.grants: dict[str, Grant] = {}

    def load(self, product: str) -> Grant | None:
        return self.grants.get(product)

    def save(self, product: str, grant: Grant) -> None:
        self.grants[product] = grant

    def delete(self, product: str) -> None:
        self.grants.pop(product, None)


class KeyringTokenStore:
    """Windows Credential Manager, through ``keyring``: service ``ARVEX/oauth/<product>``, account ``grant``."""

    def __init__(self, keyring_module: Any = None) -> None:
        self._keyring = keyring_module

    @property
    def _kr(self) -> Any:
        if self._keyring is None:
            try:
                import keyring
            except ImportError:
                raise StoreError("The 'keyring' package is missing.") from None
            self._keyring = keyring
        return self._keyring

    def load(self, product: str) -> Grant | None:
        try:
            raw = self._kr.get_password(KEYRING_PREFIX + product, KEYRING_ACCOUNT)
        except OAuthError:
            raise
        except Exception as exc:  # keyring errors may echo arguments; say only the type
            raise StoreError(f"Credential Manager failed ({type(exc).__name__}).") from None
        if not raw:
            return None
        try:
            data = json.loads(raw)
            token = str(data["refresh_token"])
            scopes = tuple(str(s) for s in data["scopes"])
        except (ValueError, KeyError, TypeError):
            return None  # unreadable: treated as not signed in, so the next sign-in overwrites it
        if not token:
            return None
        REDACTOR.learn(token)
        return Grant(SecretStr(token), scopes)

    def save(self, product: str, grant: Grant) -> None:
        payload = json.dumps({"refresh_token": grant.refresh_token.get_secret_value(), "scopes": list(grant.scopes)})
        try:
            self._kr.set_password(KEYRING_PREFIX + product, KEYRING_ACCOUNT, payload)
        except Exception as exc:
            raise StoreError(f"Credential Manager failed ({type(exc).__name__}).") from None

    def delete(self, product: str) -> None:
        try:
            self._kr.delete_password(KEYRING_PREFIX + product, KEYRING_ACCOUNT)
        except OAuthError:
            raise
        except Exception as exc:
            if type(exc).__name__ != "PasswordDeleteError":  # already gone is fine
                raise StoreError(f"Credential Manager failed ({type(exc).__name__}).") from None

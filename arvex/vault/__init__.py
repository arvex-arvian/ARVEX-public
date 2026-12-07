"""The password vault (design: docs/design/act-as-me.md). Nothing here is wired to a tool or to Claude."""

from .bitwarden import BitwardenBackend
from .credman import CredentialManagerBackend
from .types import Binding, SecretMissing, SecretStr, UnlockProof, VaultBackend, VaultError, VaultLocked

__all__ = ["Binding", "BitwardenBackend", "CredentialManagerBackend", "SecretMissing", "SecretStr", "UnlockProof",
           "VaultBackend", "VaultError", "VaultLocked"]

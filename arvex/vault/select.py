"""Pick the vault backend from ``ARVEX_VAULT`` (``windows`` by default, or ``bitwarden``)."""

from __future__ import annotations

import logging
import os

from ..store import Store
from .bitwarden import BitwardenBackend
from .credman import CredentialManagerBackend
from .types import VaultBackend

log = logging.getLogger(__name__)

DEFAULT_UNLOCK_MINUTES = 60


def unlock_minutes() -> int:
    raw = os.environ.get("ARVEX_VAULT_UNLOCK_MINUTES", "").strip()
    if not raw:
        return DEFAULT_UNLOCK_MINUTES
    try:
        return max(1, int(raw))
    except ValueError:
        log.warning("ARVEX_VAULT_UNLOCK_MINUTES must be a whole number; using %d.", DEFAULT_UNLOCK_MINUTES)
        return DEFAULT_UNLOCK_MINUTES


def vault_kind() -> str:
    kind = os.environ.get("ARVEX_VAULT", "").strip().lower()
    if kind in ("", "windows"):
        return "windows"
    if kind == "bitwarden":
        return kind
    log.warning("ARVEX_VAULT=%r is not 'windows' or 'bitwarden'; using the Windows vault.", kind)
    return "windows"


def make_backend(store: Store) -> VaultBackend:
    if vault_kind() == "bitwarden":
        return BitwardenBackend(unlock_minutes=unlock_minutes())
    return CredentialManagerBackend(store)

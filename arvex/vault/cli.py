"""``python -m arvex vault add|list|remove``. Passwords are typed here, hidden, and never spoken."""

from __future__ import annotations

import argparse
import getpass
from collections.abc import Callable

from ..config import Settings
from ..store import Store, StoreError
from .binding import clean_name, parse_binding
from .bitwarden import BitwardenBackend
from .credman import CredentialManagerBackend
from .select import unlock_minutes, vault_kind
from .types import SecretMissing, SecretStr, VaultError


def run(argv: list[str], backend: CredentialManagerBackend,
        ask: Callable[[str], str] = input, ask_hidden: Callable[[str], str] = getpass.getpass,
        out: Callable[[str], None] = print) -> int:
    parser = argparse.ArgumentParser(prog="arvex vault", description="Passwords kept in Windows Credential Manager")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("add", help="save a password (typed, hidden)").add_argument("name")
    sub.add_parser("list", help="show saved names and where each is bound")
    sub.add_parser("remove", help="delete a saved password").add_argument("name")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    name = ""
    try:
        if args.action == "list":
            entries = backend.entries()
            if not entries:
                out("No saved passwords.")
            for entry_name, binding in entries:
                out(f"{entry_name}  ({binding.kind}: {binding.target})")
            return 0
        name = clean_name(args.name)
        if args.action == "remove":
            backend.forget(name)
            out(f"Removed {name}.")
            return 0
        if backend.exists(name):
            answer = ask(f"{name} already exists. Overwrite? [y/N] ").strip().lower()
            if answer not in ("y", "yes"):
                out("Nothing changed.")
                return 1
        user = ask("User name: ").strip()
        password = ask_hidden("Password (hidden): ")
        target = ask("App path (.exe) or site origin (https://...): ")
        if not user or not password:
            raise VaultError("The user name and password can't be empty.")
        backend.add(name, SecretStr(user), SecretStr(password), parse_binding(target))
        out(f"Saved {name}.")
        return 0
    except SecretMissing:
        out(f"No saved password named '{name}'.")
        return 1
    except VaultError as exc:
        out(str(exc))
        return 1
    except (EOFError, KeyboardInterrupt):
        out("Cancelled.")
        return 1


def unlock(argv: list[str], backend: BitwardenBackend, ask_hidden: Callable[[str], str] = getpass.getpass,
           out: Callable[[str], None] = print) -> int:
    """``vault unlock``: the master password is asked for hidden, never taken from the command line."""
    try:
        argparse.ArgumentParser(prog="arvex vault unlock").parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    try:
        backend.unlock_with_password(SecretStr(ask_hidden("Bitwarden master password (hidden): ")))
    except VaultError as exc:
        out(str(exc))
        return 1
    except (EOFError, KeyboardInterrupt):
        out("Cancelled.")
        return 1
    out("Bitwarden unlocked.")
    return 0


def main(argv: list[str], settings: Settings) -> int:
    if vault_kind() == "bitwarden":
        if argv[:1] == ["unlock"]:
            return unlock(argv[1:], BitwardenBackend(unlock_minutes=unlock_minutes()))
        print("ARVEX_VAULT=bitwarden: add, list and remove passwords in Bitwarden (folder ARVEX). "
              "Here you can only run 'vault unlock'.")
        return 1
    if argv[:1] == ["unlock"]:
        print("Unlock is only for Bitwarden (ARVEX_VAULT=bitwarden). The Windows vault needs no password.")
        return 1
    try:
        store = Store(settings.db_path)
    except (StoreError, OSError) as exc:
        print(f"Couldn't open the database: {exc}")
        return 1
    with store:
        return run(argv, CredentialManagerBackend(store))

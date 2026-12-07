import copy
import pickle
from pathlib import Path

import pytest

from arvex import main as main_module
from arvex.store import Store
from arvex.vault import Binding, CredentialManagerBackend, SecretMissing, SecretStr, VaultError, VaultLocked
from arvex.vault.binding import clean_name, parse_binding
from arvex.vault.cli import run

PASSWORD = "hunter2-canary"
USER = "dilshan.canary"


class PasswordDeleteError(Exception):
    pass


class FakeKeyring:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], str] = {}

    def set_password(self, service: str, account: str, value: str) -> None:
        self.items[(service, account)] = value

    def get_password(self, service: str, account: str) -> str | None:
        return self.items.get((service, account))

    def delete_password(self, service: str, account: str) -> None:
        if (service, account) not in self.items:
            raise PasswordDeleteError(service)
        del self.items[(service, account)]


@pytest.fixture
def kr() -> FakeKeyring:
    return FakeKeyring()


@pytest.fixture
def store(tmp_path: Path):
    with Store(tmp_path / "arvex.db") as s:
        yield s


@pytest.fixture
def backend(store: Store, kr: FakeKeyring) -> CredentialManagerBackend:
    return CredentialManagerBackend(store, kr)


def cli(backend, argv, answers=(), hidden=PASSWORD):
    lines: list[str] = []
    queue = list(answers)
    code = run(argv, backend, ask=lambda _p: queue.pop(0), ask_hidden=lambda _p: hidden, out=lines.append)
    return code, "\n".join(lines)


def add(backend, name="work-jira", target="https://jira.example.com"):
    return cli(backend, ["add", name], [USER, target])


def test_secretstr_never_prints_value() -> None:
    s = SecretStr(PASSWORD)
    assert PASSWORD not in f"{s} {s!r} {s!s} {s:>20}" and str(s) == "***"
    assert PASSWORD not in str(ValueError(s))
    assert s.get_secret_value() == PASSWORD
    for fn in (pickle.dumps, copy.copy, copy.deepcopy):
        with pytest.raises(TypeError):
            fn(s)


def test_add_list_remove(backend, kr, store) -> None:
    assert add(backend) == (0, "Saved work-jira.")
    assert ("ARVEX/work-jira", "vault") in kr.items
    code, text = cli(backend, ["list"])
    assert code == 0 and text == "work-jira  (site: https://jira.example.com)"
    assert PASSWORD not in text and USER not in text
    assert backend.binding("work-jira") == Binding("site", "https://jira.example.com")
    assert cli(backend, ["remove", "work-jira"])[0] == 0
    assert not kr.items and backend.names() == []
    assert store.execute("SELECT * FROM vault") == []


def test_sqlite_holds_no_secret(backend, store) -> None:
    add(backend)
    backend.reveal("work-jira")
    dump = repr([tuple(r) for r in store.execute("SELECT * FROM vault")])
    assert PASSWORD not in dump and USER not in dump
    assert store.execute("SELECT last_used_at FROM vault")[0][0] is not None


def test_remove_unknown_name(backend) -> None:
    code, text = cli(backend, ["remove", "nope"])
    assert code == 1 and "nope" in text


def test_overwrite_asks_first(backend, kr) -> None:
    add(backend)
    code, text = cli(backend, ["add", "work-jira"], ["n"])
    assert code == 1 and "Nothing changed" in text
    code, _ = cli(backend, ["add", "work-jira"], ["y", "new.user", "https://other.example.com"], hidden="pw2")
    assert code == 0
    assert backend.binding("work-jira").target == "https://other.example.com"
    assert backend.reveal("work-jira").get_secret_value() == "pw2"


def test_reveal_and_user(backend) -> None:
    add(backend)
    assert backend.reveal("work-jira").get_secret_value() == PASSWORD
    assert backend.reveal_user("work-jira").get_secret_value() == USER


def test_missing_secret_error_has_no_value(backend, kr) -> None:
    with pytest.raises(SecretMissing):
        backend.reveal("ghost")
    add(backend)
    kr.items.clear()
    with pytest.raises(SecretMissing) as info:
        backend.reveal("work-jira")
    assert PASSWORD not in str(info.value)


def test_locked_vault_refuses(backend) -> None:
    add(backend)
    backend.lock()
    with pytest.raises(VaultLocked):
        backend.reveal("work-jira")


def test_keyring_failure_message_hides_arguments(backend, kr) -> None:
    def boom(*_a):
        raise RuntimeError(PASSWORD)

    kr.set_password = boom
    with pytest.raises(VaultError) as info:
        backend.add("x", SecretStr(USER), SecretStr(PASSWORD), Binding("site", "https://a.example.com"))
    assert PASSWORD not in str(info.value) and info.value.__cause__ is None


def test_empty_password_rejected(backend) -> None:
    code, _ = cli(backend, ["add", "x"], [USER, "https://a.example.com"], hidden="")
    assert code == 1 and backend.names() == []


def test_password_is_not_a_command_line_argument(backend) -> None:
    code, _ = cli(backend, ["add", "x", PASSWORD])
    assert code != 0 and backend.names() == []


def test_names_and_bindings() -> None:
    assert clean_name(" Work-Jira ") == "work-jira"
    for bad in ("", "a b", "../x", "-x"):
        with pytest.raises(VaultError):
            clean_name(bad)
    assert parse_binding("HTTPS://Jira.Example.com:8443/") == Binding("site", "https://jira.example.com:8443")
    assert parse_binding('"C:\\Apps\\app.exe"') == Binding("app", "C:\\Apps\\app.exe")
    for bad in ("https://a.example.com/path", "https://u:p@a.example.com", "app.exe", "C:\\x.txt", "jira"):
        with pytest.raises(VaultError):
            parse_binding(bad)


def test_main_routes_vault(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setenv("ARVEX_DB_PATH", str(tmp_path / "v.db"))
    assert main_module.main(["vault", "list"]) == 0
    assert "No saved passwords" in capsys.readouterr().out

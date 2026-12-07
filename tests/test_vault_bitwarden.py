import json
import logging
from collections.abc import Mapping

import pytest

from arvex.store import Store
from arvex.vault import (
    Binding,
    BitwardenBackend,
    CredentialManagerBackend,
    SecretMissing,
    SecretStr,
    UnlockProof,
    VaultError,
    VaultLocked,
)
from arvex.vault import cli as vault_cli
from arvex.vault.bitwarden import BwResult, subprocess_runner
from arvex.vault.select import make_backend, unlock_minutes

MASTER = "master-canary-pw"
SESSION = "session-canary-key"
SECRET = "item-canary-pw"
FOLDER_ID = "f-arvex"


def item(name: str, folder: str | None = FOLDER_ID, uris: list[str] | None = None, fields: dict | None = None,
         password: str | None = SECRET) -> dict:
    return {"name": name, "folderId": folder,
            "login": {"password": password, "uris": [{"uri": u} for u in (uris or [])]},
            "fields": [{"name": k, "value": v} for k, v in (fields or {}).items()]}


class FakeBw:
    def __init__(self, items: list[dict] | None = None) -> None:
        self.calls: list[tuple[list[str], dict[str, str]]] = []
        self.items = items or []
        self.master = MASTER
        self.folders = [{"id": "f-other", "name": "Other"}, {"id": FOLDER_ID, "name": "ARVEX"}]

    def __call__(self, args: list[str], env: Mapping[str, str]) -> BwResult:
        self.calls.append((list(args), dict(env)))
        if args[0] == "unlock":
            ok = env.get("ARVEX_BW_PASSWORD") == self.master
            return BwResult(0 if ok else 1, SESSION if ok else "")
        if env.get("BW_SESSION") != SESSION:
            return BwResult(1, "")
        if args == ["list", "folders"]:
            return BwResult(0, json.dumps(self.folders))
        if args == ["list", "items", "--folderid", FOLDER_ID]:
            return BwResult(0, json.dumps([i for i in self.items if i["folderId"] == FOLDER_ID]))
        return BwResult(1, "")


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def make(items: list[dict] | None = None, minutes: int = 60) -> tuple[BitwardenBackend, FakeBw, Clock]:
    bw, clock = FakeBw(items), Clock()
    return BitwardenBackend(runner=bw, unlock_minutes=minutes, clock=clock), bw, clock


def unlocked(items: list[dict] | None = None) -> tuple[BitwardenBackend, FakeBw, Clock]:
    backend, bw, clock = make(items)
    backend.unlock_with_password(SecretStr(MASTER))
    return backend, bw, clock


GOOD = item("work-jira", uris=["https://jira.example.com"])


def test_locked_by_default() -> None:
    backend, bw, _ = make([GOOD])
    assert backend.locked
    with pytest.raises(VaultLocked):
        backend.names()
    with pytest.raises(VaultLocked):
        backend.reveal("work-jira")
    assert bw.calls == []


def test_unlock_passes_password_by_env_never_argv() -> None:
    backend, bw, _ = unlocked([GOOD])
    args, env = bw.calls[0]
    assert env == {"ARVEX_BW_PASSWORD": MASTER}
    assert MASTER not in " ".join(args)
    assert not backend.locked
    backend.names()
    for args, env in bw.calls[1:]:
        assert SESSION not in " ".join(args) and MASTER not in " ".join(args)
        assert env == {"BW_SESSION": SESSION}


def test_wrong_master_password() -> None:
    backend, _, _ = make([GOOD])
    with pytest.raises(VaultError) as err:
        backend.unlock_with_password(SecretStr("nope-canary"))
    assert "nope-canary" not in str(err.value)
    assert backend.locked


def test_empty_password_is_refused_without_calling_bw() -> None:
    backend, bw, _ = make()
    with pytest.raises(VaultError):
        backend.unlock_with_password(SecretStr(""))
    assert bw.calls == []


def test_unlocked_lists_binds_and_reveals() -> None:
    backend, _, _ = unlocked([GOOD, item("work-mail", fields={"arvex-binding": r"C:\Mail\mail.exe"})])
    assert backend.names() == ["work-jira", "work-mail"]
    assert backend.binding("work-jira") == Binding("site", "https://jira.example.com")
    assert backend.binding("work-mail") == Binding("app", r"C:\Mail\mail.exe")
    assert backend.reveal("work-jira").get_secret_value() == SECRET


def test_session_expires() -> None:
    backend, _, clock = unlocked([GOOD])
    clock.now += 59 * 60
    assert backend.names() == ["work-jira"]
    clock.now += 2 * 60
    assert backend.locked
    with pytest.raises(VaultLocked):
        backend.names()
    with pytest.raises(VaultLocked):
        backend.reveal("work-jira")


def test_lock_drops_session() -> None:
    backend, bw, _ = unlocked([GOOD])
    backend.lock()
    n = len(bw.calls)
    with pytest.raises(VaultLocked):
        backend.reveal("work-jira")
    assert len(bw.calls) == n
    assert backend._session is None


def test_item_outside_arvex_folder_is_missing() -> None:
    backend, _, _ = unlocked([GOOD, item("bank", folder="f-other", uris=["https://bank.example.com"]),
                              item("loose", folder=None, uris=["https://x.example.com"])])
    assert backend.names() == ["work-jira"]
    for name in ("bank", "loose", "ghost"):
        with pytest.raises(SecretMissing) as err:
            backend.reveal(name)
        assert str(err.value) == f"No saved password named '{name}'."  # same wording as a name that doesn't exist


def test_no_arvex_folder_means_nothing_visible() -> None:
    backend, bw, _ = unlocked([GOOD])
    bw.folders = [{"id": "f-other", "name": "arvex "}, {"id": "f2", "name": "arvex"}]
    assert backend.names() == []


def test_binding_needs_exactly_one_target() -> None:
    backend, _, _ = unlocked([
        item("none"),
        item("two-uris", uris=["https://a.example.com", "https://b.example.com"]),
        item("uri-and-field", uris=["https://a.example.com"], fields={"arvex-binding": "https://b.example.com"}),
        item("with-path", uris=["https://a.example.com/login"]),
    ])
    for name in ("none", "two-uris", "uri-and-field", "with-path"):
        for call in (backend.binding, backend.reveal):
            with pytest.raises(VaultError) as err:
                call(name)
            assert "isn't usable" in str(err.value)
            assert "https://a.example" not in str(err.value) and "https://b.example" not in str(err.value)
            assert "/login" not in str(err.value)


def test_missing_password_and_duplicate_names() -> None:
    backend, _, _ = unlocked([item("empty", uris=["https://a.example.com"], password=None), GOOD, GOOD])
    with pytest.raises(VaultError, match="no password"):
        backend.reveal("empty")
    with pytest.raises(VaultError, match="More than one"):
        backend.reveal("work-jira")


def test_forget_is_refused() -> None:
    backend, bw, _ = unlocked([GOOD])
    n = len(bw.calls)
    with pytest.raises(VaultError, match="Delete it in Bitwarden"):
        backend.forget("work-jira")
    assert len(bw.calls) == n


def test_voice_unlock_says_type_it() -> None:
    backend, _, _ = make()
    with pytest.raises(VaultError, match="Type your Bitwarden password on the PC"):
        backend.unlock(UnlockProof())
    assert backend.locked


def test_bw_failure_locks_and_hides_details() -> None:
    backend, bw, _ = unlocked([GOOD])
    bw.folders = None  # the fake then returns "null", which isn't a list
    with pytest.raises(VaultError):
        backend.names()
    backend2, bw2, _ = unlocked([GOOD])
    bw2.master = "changed"
    backend2._session = SecretStr("stale-session")  # bw refuses a stale key
    with pytest.raises(VaultError) as err:
        backend2.names()
    assert "stale-session" not in str(err.value)
    assert backend2.locked


def test_secretstr_never_in_repr_or_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    backend, _, _ = unlocked([GOOD])
    secret = backend.reveal("work-jira")
    text = " ".join([repr(secret), str(secret), f"{secret}", repr(backend._session), repr(vars(backend)),
                     caplog.text])
    for canary in (SECRET, SESSION, MASTER):
        assert canary not in text


def test_bw_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object) -> None:
        raise FileNotFoundError("bw")

    monkeypatch.setattr("arvex.vault.bitwarden.subprocess.run", boom)
    backend = BitwardenBackend(runner=subprocess_runner)
    with pytest.raises(VaultError, match="Bitwarden CLI not found"):
        backend.unlock_with_password(SecretStr(MASTER))
    assert backend.locked


def test_subprocess_runner_uses_no_shell_and_no_password_in_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict = {}

    class Done:
        returncode, stdout = 0, "x"

    def fake_run(cmd: list[str], **kw: object) -> Done:
        seen.update(cmd=cmd, **kw)
        return Done()

    monkeypatch.setattr("arvex.vault.bitwarden.subprocess.run", fake_run)
    subprocess_runner(["unlock", "--passwordenv", "ARVEX_BW_PASSWORD", "--raw"], {"ARVEX_BW_PASSWORD": MASTER})
    assert seen["cmd"][0] == "bw" and MASTER not in " ".join(seen["cmd"])
    assert seen["env"]["ARVEX_BW_PASSWORD"] == MASTER
    assert not seen.get("shell") and seen["timeout"] > 0


def test_selection(monkeypatch: pytest.MonkeyPatch, tmp_path, caplog: pytest.LogCaptureFixture) -> None:
    store = Store(tmp_path / "a.db")
    monkeypatch.delenv("ARVEX_VAULT", raising=False)
    assert isinstance(make_backend(store), CredentialManagerBackend)
    monkeypatch.setenv("ARVEX_VAULT", "bitwarden")
    assert isinstance(make_backend(store), BitwardenBackend)
    monkeypatch.setenv("ARVEX_VAULT", "keepass")
    with caplog.at_level(logging.WARNING):
        assert isinstance(make_backend(store), CredentialManagerBackend)
    assert caplog.text.count("keepass") == 1
    store.close()


def test_unlock_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARVEX_VAULT_UNLOCK_MINUTES", raising=False)
    assert unlock_minutes() == 60
    monkeypatch.setenv("ARVEX_VAULT_UNLOCK_MINUTES", "15")
    assert unlock_minutes() == 15
    monkeypatch.setenv("ARVEX_VAULT_UNLOCK_MINUTES", "soon")
    assert unlock_minutes() == 60


def test_cli_unlock_asks_hidden_and_rejects_argument() -> None:
    backend, _, _ = make([GOOD])
    out: list[str] = []
    prompts: list[str] = []

    def ask(prompt: str) -> str:
        prompts.append(prompt)
        return MASTER

    assert vault_cli.unlock([], backend, ask_hidden=ask, out=out.append) == 0
    assert not backend.locked and prompts and "hidden" in prompts[0]
    assert MASTER not in " ".join(out)
    backend.lock()
    assert vault_cli.unlock([MASTER], backend, ask_hidden=ask) != 0  # no password argument is accepted
    assert backend.locked


def test_cli_unlock_wrong_password_and_cancel() -> None:
    backend, _, _ = make([GOOD])
    out: list[str] = []
    assert vault_cli.unlock([], backend, ask_hidden=lambda _: "wrong", out=out.append) == 1
    assert backend.locked

    def cancel(_: str) -> str:
        raise KeyboardInterrupt

    assert vault_cli.unlock([], backend, ask_hidden=cancel, out=out.append) == 1
    assert out[-1] == "Cancelled."

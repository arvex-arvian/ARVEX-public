"""Who holds ARVEX's ports (#1097), with a fake psutil: no network, no real processes."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from arvex import ports
from arvex.ports import ARVEX, FOREIGN, SELF, STARTER, Holder, busy_text, holder_line, redact
from arvex.ports import holder as real_holder  # conftest swaps ports.holder out for every test

OWN_PID, OTHER_ARVEX = 100, 200


class FakeError(Exception):
    pass


class AccessDenied(FakeError):
    pass


class FakePsutil:
    CONN_LISTEN = "LISTEN"
    Error = FakeError

    def __init__(self, conns=(), procs=None, fail: Exception | None = None) -> None:
        self.conns, self.procs, self.fail = list(conns), procs or {}, fail

    def net_connections(self, kind: str):
        assert kind == "tcp"
        if self.fail is not None:
            raise self.fail
        return self.conns

    def Process(self, pid: int):  # noqa: N802 - psutil's name
        found = self.procs.get(pid)
        if isinstance(found, Exception):
            raise found
        name, cmdline = found
        return SimpleNamespace(name=lambda: name, cmdline=lambda: cmdline)


def conn(port: int, pid: int | None, status: str = "LISTEN", host: str = "127.0.0.1"):
    return SimpleNamespace(laddr=(host, port), status=status, pid=pid)


def look(fake: FakePsutil, port: int = 8765) -> Holder | None:
    return real_holder(port, own_pid=OWN_PID, arvex_pid=OTHER_ARVEX, psutil_module=fake)


def test_a_free_port_has_no_holder():
    fake = FakePsutil([conn(8766, 300), conn(8765, 301, status="TIME_WAIT")], {300: ("x", []), 301: ("y", [])})
    assert look(fake) is None


def test_arvex_itself_is_self():
    assert look(FakePsutil([conn(8765, OWN_PID)], {OWN_PID: ("python.exe", ["python", "-m", "arvex"])})).kind == SELF


@pytest.mark.parametrize("pid, cmdline", [
    (OTHER_ARVEX, ["python.exe", "some", "thing"]),  # the lifeline record says so
    (400, [r"C:\ARVEX\.venv\Scripts\python.exe", "-m", "arvex", "--no-browser"]),
    (401, ["python.exe", "-m", "arvex.__main__"]),  # no lifeline record: still ARVEX, not "Close it" and a push
    (402, [r"C:\ARVEX\.venv\Scripts\arvex.exe"]),
])
def test_another_arvex_is_arvex(pid, cmdline):
    assert look(FakePsutil([conn(8765, pid)], {pid: ("python.exe", cmdline)})).kind == ARVEX


@pytest.mark.parametrize("exe", [r"C:\ARVEX\.venv\Scripts\pythonw.exe", r"C:\Python312\python.exe"])
def test_a_starter_from_any_python_is_the_starter(exe):
    found = look(FakePsutil([conn(8767, 500)], {500: ("python.exe", [exe, "-m", "arvex.starter"])}), 8767)
    assert found == Holder(500, "python.exe", f"{exe} -m arvex.starter", STARTER)


def test_another_program_on_any_address_is_foreign():
    fake = FakePsutil([conn(8766, 600, host="0.0.0.0")], {600: ("node.exe", ["node", "recv.js", "--port", "8766"])})
    assert look(fake, 8766) == Holder(600, "node.exe", "node recv.js --port 8766", FOREIGN)


def test_an_elevated_program_is_still_named_by_its_process_id():
    found = look(FakePsutil([conn(8765, 700)], {700: AccessDenied()}))
    assert found == Holder(700, "", "", FOREIGN)
    assert busy_text("face", 8765, found).startswith("Something else is using ARVEX's face address (8765): a program,")


@pytest.mark.parametrize("error", [FakeError("denied"), OSError("nope")])
def test_a_failed_port_list_means_unknown_not_a_crash(error):
    assert look(FakePsutil(fail=error)) is None


def test_the_lifeline_record_is_read_when_no_arvex_pid_is_given(monkeypatch):
    monkeypatch.setattr(ports, "_other_arvex", lambda: 800)
    fake = FakePsutil([conn(8765, 800)], {800: ("python.exe", ["python.exe"])})
    assert real_holder(8765, own_pid=OWN_PID, psutil_module=fake).kind == ARVEX


@pytest.mark.parametrize("cmdline, hidden", [
    (["app", "--token", "abc123"], "abc123"),
    (["app", "--password=hunter2"], "hunter2"),
    (["app", "--api-key", "k-1"], "k-1"),
    (["app", "GITEA_TOKEN=s3cr3t"], "s3cr3t"),
    (["app", "--pw", "hunter2"], "hunter2"),
    (["app", "--sync", "https://dilshan:hunter2@example.org/x"], "hunter2"),
    (["app", "x" * 10 + "0123456789abcdef0123456789"], "0123456789abcdef0123456789"),
])
def test_secrets_in_a_command_line_are_masked(cmdline, hidden):
    text = redact(cmdline)
    assert hidden not in text and ports.HIDDEN in text and text.startswith("app ")


def test_a_long_command_line_is_cut():
    text = redact(["prog"] + ["arg"] * 200)
    assert len(text) == ports.MAX_CMDLINE and text.endswith("…")


def test_the_wording_names_only_the_program_and_its_process():
    h = Holder(42, "node.exe", "node --token ***", FOREIGN)
    assert busy_text("face", 8765, h) == ("Something else is using ARVEX's face address (8765): node.exe, process 42. "
                                          "Close it and start me again.")
    assert busy_text("phone", 8766, h) == ("Something else is using my phone address: node.exe. "
                                           "The phone app won't reach me until it's closed.")
    assert "--token" not in busy_text("starter", 8767, h)
    assert busy_text("face", 8765, h, named=False).startswith(
        "Something else is using ARVEX's face address (8765): a program, process 42.")
    assert holder_line(8765, h) == "Port 8765 is held by node.exe (process 42): node --token ***"


def test_the_port_report_asks_about_each_port(monkeypatch):
    h = Holder(42, "node.exe", "", FOREIGN)
    monkeypatch.setattr(ports, "holder", lambda port: h if port == 8766 else None)
    assert ports.port_report({"face": 8765, "phone": 8766}) == [("face", 8765, None), ("phone", 8766, h)]

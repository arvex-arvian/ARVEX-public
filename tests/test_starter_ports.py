"""Only one starter, and a program on its port is named (#1097). Fake holders and a fake site: no network."""

from __future__ import annotations

import logging

import pytest

from arvex import ports, starter, starter_serve
from arvex.ports import FOREIGN, SELF, STARTER, Holder

OTHER_STARTER = Holder(31, "python.exe", r"C:\Python312\python.exe -m arvex.starter", STARTER)
NODE = Holder(42, "node.exe", "node recv.js --port 8767", FOREIGN)


@pytest.fixture
def run(monkeypatch, caplog, tmp_path):
    """starter.main() with the given holders (one per look) and a site that binds or fails."""
    caplog.set_level(logging.INFO, logger="arvex.starter")
    monkeypatch.setattr(starter, "load_starter_env", lambda _path: None)
    monkeypatch.setattr(starter, "_log_to_file", lambda: None)
    monkeypatch.setattr(starter_serve, "RECORD_FILE", tmp_path / "starter.json")
    for name, value in (("ARVEX_STARTER_PORT", "8767"), ("ARVEX_PORT", "8765"), ("ARVEX_PHONE_PORT", "8766"),
                        ("ARVEX_AUTOPILOT", "0"), ("ARVEX_PHONE_HOST", "pc.tail1234.ts.net")):
        monkeypatch.setenv(name, value)
    served: list[int] = []

    def main(holders: list, bind_error: OSError | None = None) -> tuple[int, list[int]]:
        monkeypatch.setattr(ports, "holder", lambda port: holders.pop(0) if holders else None)

        class Site:
            def __init__(self, _runner, host: str, port: int) -> None:
                assert host == "127.0.0.1"
                self.port = port

            async def start(self) -> None:
                if bind_error is not None:
                    raise bind_error
                served.append(self.port)

        async def no_watch(*_args, **_kwargs) -> None:  # serve until a handover: here, at once
            return None

        monkeypatch.setattr(starter_serve.web, "TCPSite", Site)
        monkeypatch.setattr(starter_serve, "watch", no_watch)
        # The app's startup now runs (run_app was faked before): no real lifeguard probing ports. Its task is
        # cancelled at once, and on Python 3.10/3.11 asyncio.wait_for in port_open can swallow that cancel.
        monkeypatch.setattr(starter.lifeguard, "watch", no_watch)
        return starter.main(), served

    return main


def test_a_second_starter_leaves_quietly(run, caplog):
    code, served = run([OTHER_STARTER])
    assert (code, served) == (0, [])
    assert "A starter is already running (process 31)" in caplog.text


def test_another_program_on_the_starters_port_is_named(run, caplog):
    code, served = run([NODE])
    assert (code, served) == (1, [])
    assert "node.exe, process 42" in caplog.text and "node recv.js --port 8767" in caplog.text


@pytest.mark.parametrize("held", [None, Holder(1, "python.exe", "", SELF)])
def test_a_free_port_starts_the_starter(run, held):
    assert run([held]) == (0, [8767])


def test_a_starter_that_bound_first_after_the_look_still_counts(run, caplog):
    code, served = run([None, OTHER_STARTER], bind_error=OSError(10048, "in use"))
    assert (code, served) == (0, [])
    assert "A starter is already running (process 31)" in caplog.text


def test_a_failed_bind_with_no_holder_keeps_todays_message(run, caplog):
    code, _served = run([None, None], bind_error=OSError(10048, "in use"))
    assert code == 1 and "Is it running already?" in caplog.text


def test_a_port_clash_with_arvex_is_still_refused_before_any_look(run, monkeypatch, caplog):
    monkeypatch.setenv("ARVEX_STARTER_PORT", "8766")
    looks: list[int] = []
    monkeypatch.setattr(ports, "holder", lambda port: looks.append(port))
    assert starter.main() == 1
    assert looks == [] and "is the same as ARVEX_PHONE_PORT" in caplog.text

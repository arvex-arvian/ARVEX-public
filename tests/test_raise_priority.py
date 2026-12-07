"""ARVEX's priority (#2129): "Couldn't raise ARVEX's priority" at every start came from untyped ctypes calls cutting
the 64-bit process handle; now typed, and a real refusal is one warning with Windows' error number. Fakes only: no
process priority is changed here."""

import logging
import sys

import pytest

from arvex.startup import priority


class Kernel:
    def __init__(self, ok=True, error=None):
        self.ok, self.error, self.calls = ok, error, []

    def GetCurrentProcess(self):  # noqa: N802 - Windows' own name
        return -1

    def SetPriorityClass(self, handle, cls):  # noqa: N802
        self.calls.append((handle, cls))
        if self.error:
            raise self.error
        return self.ok


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(priority, "_warned", False)


def test_it_asks_for_above_normal_for_its_own_process():
    kernel = Kernel()
    assert priority.raise_priority(kernel) is True
    assert kernel.calls == [(-1, priority.ABOVE_NORMAL_PRIORITY)]


def test_a_refusal_is_one_warning_with_the_reason(caplog):
    caplog.set_level(logging.WARNING, logger="arvex")
    assert priority.raise_priority(Kernel(ok=False), last_error=lambda: 5) is False
    assert priority.raise_priority(Kernel(ok=False), last_error=lambda: 5) is False
    warnings = [r.getMessage() for r in caplog.records if "priority" in r.getMessage()]
    assert warnings == ["Couldn't raise ARVEX's priority (access denied: a job or policy holds ARVEX's priority); "
                        "it runs at normal priority"]


def test_another_error_names_its_number(caplog):
    caplog.set_level(logging.WARNING, logger="arvex")
    priority.raise_priority(Kernel(ok=False), last_error=lambda: 6)
    assert "Windows error 6" in caplog.records[-1].getMessage()


@pytest.mark.skipif(sys.platform != "win32", reason="the real kernel32 types")
def test_the_real_calls_are_typed_as_windows_declares_them():
    from ctypes import wintypes

    kernel = priority.kernel32()
    assert kernel.GetCurrentProcess.restype is wintypes.HANDLE
    assert kernel.SetPriorityClass.argtypes == (wintypes.HANDLE, wintypes.DWORD)
    assert kernel.GetPriorityClass(kernel.GetCurrentProcess()) != 0  # 0 = a cut handle, the #2129 bug


def test_an_os_error_is_one_warning_not_a_crash(caplog):
    caplog.set_level(logging.WARNING, logger="arvex")
    for _ in range(2):
        assert priority.raise_priority(Kernel(error=OSError("kernel32 gone")), last_error=lambda: 0) is False
    warnings = [r.getMessage() for r in caplog.records if "priority" in r.getMessage()]
    assert warnings == ["Couldn't raise ARVEX's priority (kernel32 gone); it runs at normal priority"]


def test_off_windows_it_does_nothing_and_stays_quiet(monkeypatch, caplog):
    caplog.set_level(logging.WARNING, logger="arvex")
    monkeypatch.setattr(priority.sys, "platform", "linux")
    monkeypatch.setattr(priority, "kernel32", lambda: pytest.fail("kernel32 loaded off Windows"))
    assert priority.raise_priority() is False
    assert caplog.records == []


def test_old_names_still_resolve():
    from arvex import main
    from arvex.startup import checks

    assert checks.raise_priority is priority.raise_priority and main.raise_priority is priority.raise_priority
    assert checks.ABOVE_NORMAL_PRIORITY == 0x8000

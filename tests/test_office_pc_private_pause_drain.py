"""PRIVATE's pause (#1665): drains that don't end, runners that come back, and odd probe files. Fakes only."""

import json

from tests.test_office_pc_private_pause import MIN, NOW, Office, pp


def test_a_fallback_drain_writes_2_first_so_a_restarted_runner_takes_at_most_2():
    o = Office(busy=10)
    o.minute(None)
    assert o.win.calls == ["write", "ctrl_c"] and o.win.capacity() == 2
    o.win.pid, o.win.draining = 200, False  # restart-on-failure brought it back after the Ctrl+C
    for _ in range(3):
        o.minute(None)
    assert o.win.calls.count("ctrl_c") == 1 and o.st["mode"] == "running"
    assert any("came back" in line for line in o.log)


def test_a_failed_fallback_ctrl_c_puts_3_back_and_is_retried():
    o = Office(ctrl_c_ok=False)
    o.minute(None)
    assert o.win.capacity() == 3 and o.st.get("mode") == "running"
    o.win.ctrl_c_ok = True
    assert o.minute(None) == "draining" and o.win.calls.count("ctrl_c") == 2


def test_a_drain_that_never_ends_is_logged_and_tried_again():
    o = Office(busy=10 ** 6)  # Ctrl+C "worked" but never reached act_runner
    o.minute(0)
    for _ in range(pp.WAIT // MIN + 2):
        o.minute(0)
    assert o.win.calls.count("ctrl_c") == 2 and o.st["mode"] == "draining"
    assert sum("did not take" in line for line in o.log) == 1


def test_a_runner_back_during_an_in_use_pause_is_logged():
    o = Office(busy=0)
    o.minute(0)
    o.minute(30)
    o.win.pid = 200
    o.minute(60)
    assert any("came back" in line for line in o.log)


def test_read_treats_infinite_and_nan_numbers_as_unknown(tmp_path):
    path = tmp_path / "activity.json"
    for text in (f'{{"idle_s": 1e400, "at": {NOW!r}}}', f'{{"idle_s": NaN, "at": {NOW!r}}}',
                 json.dumps({"idle_s": 30, "at": float("inf")})):
        path.write_text(text, encoding="utf-8")
        assert pp.read(NOW, path, mem=lambda: 6.0).idle_s is None


def test_a_broken_probe_file_is_not_logged_by_read(tmp_path, capsys):
    path = tmp_path / "activity.json"
    path.write_text("{cut off", encoding="utf-8")
    assert pp.read(NOW, path, mem=lambda: 6.0).idle_s is None
    assert "STATE FILE" not in capsys.readouterr().err

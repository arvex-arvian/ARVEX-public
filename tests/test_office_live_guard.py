"""The conftest guard (#1572) catches a test that writes the live office files or pushes, and leaves the rest alone."""

import importlib.util
import os
import pathlib
import sys
import types
import urllib.request

import pytest

from tests.office_live_guard import LiveOfficeTouched, is_live

SCRIPTS = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_real_heartbeat_and_health_page_writes_are_caught(office_hits, tmp_path):
    heartbeat = load("heartbeat")
    with pytest.raises(LiveOfficeTouched):
        heartbeat.beat()  # its default is the live C:\gitea\www\office\heartbeat.json
    gs = load("guard_status")
    log = tmp_path / "delivery-lead.log"
    log.write_text("", encoding="utf-8")
    with pytest.raises(LiveOfficeTouched):
        gs.write({}, log, 0, out_dir=pathlib.Path(r"C:\gitea\www\office"), now=1.0, free=80.0,
                 docker_state=tmp_path / "x", disk_state=tmp_path / "x", speed_state=tmp_path / "x",
                 find_disabled=lambda: None)
    assert len(office_hits) == 2 and all("gitea" in hit.lower() for hit in office_hits)
    office_hits.clear()  # caught on purpose: this test passes


def test_a_swallowed_hit_still_fails_the_test(office_hits):
    try:
        open(r"C:\gitea\office-tools\delivery_lead_state.json", "w")  # as a guard inside main()'s except would
    except Exception:  # noqa: BLE001 - delivery_lead.main() catches guard errors like this
        pass
    assert office_hits == [r"open(C:\gitea\office-tools\delivery_lead_state.json, 'w')"]  # teardown would fail
    office_hits.clear()


def test_pushes_through_notify_py_and_ntfy_are_caught(office_hits, monkeypatch):
    monkeypatch.setitem(sys.modules, "import_bundles", types.SimpleNamespace(AUTH="", call=None))
    monkeypatch.setattr(sys, "argv", ["delivery_lead.py"])
    dl = load("delivery_lead")
    with pytest.raises(LiveOfficeTouched):
        dl.push("ARVEX test", "never sent")  # the real push entry point the guards use
    with pytest.raises(LiveOfficeTouched):
        urllib.request.urlopen(urllib.request.Request("https://ntfy.sh/some-topic", data=b"x"), timeout=1)
    assert office_hits == ["notify.py was run", "a push to ntfy.sh"]
    office_hits.clear()


def test_reads_temp_files_and_other_hosts_pass(tmp_path, office_hits):
    target = tmp_path / "state.json"
    target.write_text("{}", encoding="utf-8")
    os.replace(target, tmp_path / "moved.json")
    with open(tmp_path / "moved.json", encoding="utf-8") as f:
        assert f.read() == "{}"
    assert not is_live(r"C:\Users\dilsh\ARVEX\data\x.json") and not is_live(3)
    assert is_live("C:/gitea/log/delivery-lead.log") and is_live(r"c:\GITEA\x")
    assert office_hits == []


def test_restarting_docker_or_the_runners_for_real_fails_the_test(office_hits):
    """#2162: a docker guard test once ran the real `docker desktop restart` on PRIVATE, and the runner went red."""
    import subprocess

    import pytest

    from tests.office_live_guard import LiveOfficeTouched, _system

    assert _system(["docker", "desktop", "restart"]) == "docker desktop restart"
    assert _system([r"C:\Program Files\Docker\Docker\resources\bin\docker.exe", "desktop", "stop"])
    assert _system(["explorer.exe", r"C:\Program Files\Docker\Docker\Docker Desktop.exe"])
    assert _system(["wsl", "--shutdown"])
    assert _system(["schtasks", "/End", "/TN", "ARVEX runner 2"]) == "schtasks on an office runner task"
    for one_string in ("docker desktop restart", "wsl --shutdown", ["cmd", "/c", "docker desktop restart"],
                       'cmd /c schtasks /Run /TN "ARVEX runner 2"', ["powershell", "-NoProfile", "-Command",
                                                                    "wsl --shutdown"], 'pwsh -c "docker desktop stop"'):
        assert _system(one_string), one_string
    for harmless in (["docker", "info"], ["schtasks", "/Query", "/TN", "ARVEX runner 2"], ["python", "-V"],
                     "docker info", ["cmd", "/c", "dir"], "powershell -NoProfile"):
        assert _system(harmless) is None, harmless
    with pytest.raises(LiveOfficeTouched):
        subprocess.Popen(["docker", "desktop", "restart"])
    assert office_hits == ["a real system command was run: docker desktop restart"]
    office_hits.clear()  # tripped on purpose


def test_an_asyncio_subprocess_is_checked_too(office_hits):
    """#2162: asyncio on Windows starts its own Popen subclass, so the check sits on create_subprocess_exec/_shell."""
    import asyncio

    import pytest

    from tests.office_live_guard import LiveOfficeTouched

    with pytest.raises(LiveOfficeTouched):
        asyncio.run(asyncio.create_subprocess_exec("schtasks", "/Run", "/TN", "ARVEX runner 2"))
    with pytest.raises(LiveOfficeTouched):
        asyncio.run(asyncio.subprocess.create_subprocess_shell("wsl --shutdown"))
    assert office_hits == ["a real system command was run: schtasks on an office runner task",
                           "a real system command was run: wsl --shutdown"]
    office_hits.clear()  # tripped on purpose

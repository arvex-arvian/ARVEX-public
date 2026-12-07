"""Short office report (#2374): `main` saves, prints and pushes through a fake `run`. Fake files in tmp_path and a
fake Gitea, as in test_office_pc_daily_report.py: no real PC, Gitea or push."""

import json
import pathlib
import subprocess

import pytest

from .test_office_pc_daily_report import NOW, Gitea, dr, make_paths


@pytest.fixture
def paths(tmp_path, monkeypatch):
    p = make_paths(tmp_path)
    monkeypatch.setattr(dr.ds, "PATHS", p)
    return p


def test_main_saves_prints_and_pushes(paths, tmp_path, capsys):
    incidents = tmp_path / "incidents"
    incidents.mkdir()
    sent = []

    def run(cmd, **kw):
        sent.append((cmd, pathlib.Path(cmd[-1]).read_text(encoding="utf-8"), kw))

    last = tmp_path / "last.json"
    assert dr.main(["--push", "--incidents", str(incidents)], now=NOW, call=Gitea(), run=run, last=last) == 0
    saved = json.loads(last.read_text(encoding="utf-8"))
    assert saved["at"] == NOW and saved["window"] == "17:00 to 10:00"
    assert saved["lines"][0] == "17:00 to 10:00: 7 tickets ready to build."
    assert all("http" not in line for line in saved["lines"])  # the voice command reads these, without the link
    cmd, body, kw = sent[0]
    assert cmd[1].endswith("notify.py") and "--high" not in cmd and kw == {"check": True, "timeout": 60}
    assert body == capsys.readouterr().out.strip()


def test_failed_push_exits_1_after_saving(paths, tmp_path, capsys):
    def run(cmd, **kw):
        raise subprocess.CalledProcessError(1, cmd)

    last = tmp_path / "last.json"
    assert dr.main(["--push"], now=NOW, call=Gitea(), run=run, last=last) == 1
    assert last.exists()
    assert "push failed: CalledProcessError" in capsys.readouterr().err


def test_print_only_never_pushes(paths, tmp_path):
    def run(cmd, **kw):
        raise AssertionError("pushed")

    assert dr.main([], now=NOW, call=Gitea(), run=run, last=tmp_path / "last.json") == 0

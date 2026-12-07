import json
import subprocess
from pathlib import Path

from arvex import apps as apps_module
from arvex.apps import App, AppCatalog, RealWinApps, parse_aliases, select_pids


class FakeWin:
    def __init__(self, targets=None, store=None, procs=None):
        self.targets = targets or {}
        self.store = store or []
        self.procs = procs or {}
        self.started = []
        self.closed = []
        self.front = None  # the front window's exe; None means the app started last, "" means unknown
        self.forward = []
        self.raise_to_front = True  # does bring_forward work?

    def resolve_shortcuts(self, paths):
        return {p: self.targets[p.stem] for p in paths if p.stem in self.targets}

    def store_apps(self):
        return self.store

    def start(self, app):
        self.started.append(app)

    def running(self, app):
        return self.procs.get(app.name, [])

    def front_exe(self):
        if self.front is not None:
            return self.front
        return (self.started[-1].exe or "") if self.started else ""

    def bring_forward(self, app):
        self.forward.append(app)
        if self.raise_to_front:
            self.front = app.exe or ""
        return self.raise_to_front

    def ask_to_close(self, pids):
        self.closed.append(pids)
        return len(pids)


def make_catalog(tmp_path, names, win=None, aliases=None, user=()):
    folder, user_folder = tmp_path / "all", tmp_path / "user"
    for d, items in ((folder, names), (user_folder, user)):
        d.mkdir(exist_ok=True)
        for n in items:
            (d / f"{n}.lnk").write_text("")
    win = win or FakeWin(targets={n: f"C:\\Apps\\{n}.exe" for n in [*names, *user]})
    catalog = AppCatalog([user_folder, folder], win, aliases)
    catalog.refresh()
    return catalog


def names(match):
    return [a.name for a in match.apps]


def test_exact_and_filler(tmp_path):
    c = make_catalog(tmp_path, ["Google Chrome", "Spotify", "Notepad"])
    assert names(c.find("Spotify")) == ["Spotify"]
    assert names(c.find("the spotify app")) == ["Spotify"]
    assert c.find("CHROME").kind == "one"
    assert names(c.find("chrome")) == ["Google Chrome"]


def test_typo(tmp_path):
    c = make_catalog(tmp_path, ["Google Chrome", "Spotify", "Notepad"])
    assert names(c.find("crome")) == ["Google Chrome"]
    assert names(c.find("spotifi")) == ["Spotify"]


def test_near_tie_asks(tmp_path):
    c = make_catalog(tmp_path, ["Chrome Beta", "Chrome Dev", "Spotify"])
    m = c.find("chrome")
    assert m.kind == "tie"
    assert sorted(names(m)) == ["Chrome Beta", "Chrome Dev"]


def test_none(tmp_path):
    c = make_catalog(tmp_path, ["Google Chrome", "Spotify"])
    assert c.find("zzzzqq").kind == "none"
    assert c.find("").kind == "none"
    assert c.find("the app").kind == "none"


def test_alias(tmp_path):
    c = make_catalog(tmp_path, ["Visual Studio Code", "Spotify"],
                     aliases=parse_aliases("vs code=Visual Studio Code, junk"))
    assert names(c.find("VS Code")) == ["Visual Studio Code"]


def test_unwanted_shortcuts_dropped(tmp_path):
    win = FakeWin(targets={"Spotify": "C:\\s.exe", "Spotify Website": "C:\\x.exe", "Uninstall Spotify": "C:\\u.exe",
                           "Manual": "C:\\manual.pdf"})
    c = make_catalog(tmp_path, ["Spotify", "Spotify Website", "Uninstall Spotify", "Manual", "Broken"], win=win)
    assert [a.name for a in c.apps] == ["Spotify"]  # Broken has no target; Manual is a file


def test_user_folder_wins_duplicate(tmp_path):
    win = FakeWin(targets={"Chrome": "C:\\x.exe", "chrome": "C:\\y.exe"})
    c = make_catalog(tmp_path, ["Chrome"], win=win, user=["chrome"])
    assert len(c.apps) == 1
    assert "user" in c.apps[0].launch


def test_store_apps_included(tmp_path):
    store = App("Calculator", "store", "Pkg_x!App", install_dir="C:\\Pkg")
    c = make_catalog(tmp_path, ["Spotify"], win=FakeWin(targets={"Spotify": "C:\\s.exe"}, store=[store]))
    assert names(c.find("calculator")) == ["Calculator"]


def test_scan_folders_is_names_only(tmp_path):
    folder = tmp_path / "menu"
    folder.mkdir()
    (folder / "Spotify.lnk").write_text("")
    c = AppCatalog([folder], FakeWin())
    c.scan_folders()
    assert names(c.find("spotify")) == ["Spotify"]
    assert not c.ready.is_set()


def test_missing_folder_is_fine(tmp_path):
    c = AppCatalog([tmp_path / "nope"], FakeWin())
    c.refresh()
    assert c.apps == []


def test_select_pids_filters():
    app = App("Edge", "shortcut", "x.lnk", exe="C:\\Edge\\msedge.exe")
    procs = [
        {"pid": 1, "path": "C:\\Edge\\msedge.exe", "cmd": "msedge.exe"},
        {"pid": 2, "path": "C:\\Edge\\msedge.exe", "cmd": "msedge.exe --user-data-dir=C:\\ARVEX\\data\\face"},
        {"pid": 3, "path": "C:\\Other\\x.exe", "cmd": ""},
    ]
    assert select_pids(procs, app) == [1]


def test_select_pids_never_protected_and_store_dir():
    shell = App("Explorer", "shortcut", "x.lnk", exe="C:\\Windows\\explorer.exe")
    assert select_pids([{"pid": 9, "path": "C:\\Windows\\explorer.exe", "cmd": ""}], shell) == []
    store = App("Calc", "store", "P_x!App", install_dir="C:\\Pkg\\Calc")
    procs = [{"pid": 5, "path": "C:\\Pkg\\Calc\\calc.exe", "cmd": ""},
             {"pid": 6, "path": "C:\\Pkg\\Calc2\\a.exe", "cmd": ""}]
    assert select_pids(procs, store) == [5]


def test_shortcut_name_is_data_not_script(monkeypatch):
    evil = Path("C:/x'; Stop-Computer; '.lnk")
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"], seen["kw"] = argv, kw
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({str(evil): "C:\\a.exe"}), stderr="")

    monkeypatch.setattr(apps_module.subprocess, "run", fake_run)
    out = RealWinApps().resolve_shortcuts([evil])
    assert out == {evil: "C:\\a.exe"}
    assert "Stop-Computer" not in " ".join(seen["argv"])
    assert "Stop-Computer" in seen["kw"]["input"]
    assert not seen["kw"].get("shell")
    assert seen["kw"]["timeout"] > 0


def test_store_app_ids_validated(monkeypatch):
    data = [{"name": "Good", "aumid": "Pkg_abc!App", "dir": "C:\\P"}, {"name": "Bad", "aumid": "x; calc", "dir": None}]
    monkeypatch.setattr(RealWinApps, "_powershell", lambda self, s, stdin="": data)
    assert [a.name for a in RealWinApps().store_apps()] == ["Good"]

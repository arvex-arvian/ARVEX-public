"""The bot token reaches git through the child's environment, never its command line (#1572)."""

import importlib.util
import pathlib
import sys
import types

SCRIPTS = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
AUTH = "Authorization: Basic YXJ2ZXgtYm90OmZha2UtdG9rZW4tZm9yLXRlc3RzLW9ubHk="  # a fake, not the real token
SECRET = AUTH.split()[-1]


def load(name, monkeypatch=None):
    if monkeypatch:
        monkeypatch.setattr(sys, "argv", [f"{name}.py"])  # auto_merge2 reads its plan files from argv at import
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


git_auth = load("git_auth")


def assert_hidden(calls):
    assert calls, "no git call was made"
    for argv, kwargs in calls:
        assert not any(SECRET in str(a) or "extraHeader" in str(a) for a in argv), argv
        env = kwargs["env"]
        n = int(env["GIT_CONFIG_COUNT"]) - 1
        assert (env[f"GIT_CONFIG_KEY_{n}"], env[f"GIT_CONFIG_VALUE_{n}"]) == ("http.extraHeader", AUTH)


def test_env_adds_the_header_to_a_copy_of_the_environment():
    base = {"PATH": "/bin"}
    env = git_auth.env(AUTH, base)
    assert env == {"PATH": "/bin", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader",
                   "GIT_CONFIG_VALUE_0": AUTH}
    assert base == {"PATH": "/bin"}  # the caller's mapping is untouched


def test_env_keeps_entries_already_there_and_reads_os_environ_by_default(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.autocrlf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "false")
    env = git_auth.env(AUTH)
    assert env["GIT_CONFIG_COUNT"] == "2" and env["GIT_CONFIG_KEY_0"] == "core.autocrlf"
    assert (env["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_VALUE_1"]) == ("http.extraHeader", AUTH)


def test_env_with_no_token_or_a_broken_count():
    assert git_auth.env("", {"A": "1"}) == {"A": "1"}  # the test stubs' AUTH="" adds nothing
    env = git_auth.env(AUTH, {"GIT_CONFIG_COUNT": "x"})
    assert env["GIT_CONFIG_COUNT"] == "1" and env["GIT_CONFIG_VALUE_0"] == AUTH


def recorder(calls, out="", rc=0):
    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return types.SimpleNamespace(returncode=rc, stdout=out(argv) if callable(out) else out, stderr="")
    return run


def test_import_bundles_fetch_and_push_keep_the_token_off_argv(monkeypatch, tmp_path):
    monkeypatch.setattr(pathlib.Path, "read_text", lambda self, *a, **k: "fake-token")  # no token file on CI
    ib = load("import_bundles", monkeypatch)
    monkeypatch.undo()
    monkeypatch.setattr(ib, "AUTH", AUTH)
    monkeypatch.setattr(ib, "DONE", tmp_path / "imported.txt")
    monkeypatch.setattr(ib, "call", lambda method, path, body=None: [])
    calls = []

    def out(argv):
        if "ls-remote" in argv:
            return "abc1234\trefs/heads/b1"
        return "abc1234 refs/heads/b1" if "list-heads" in argv else ""

    monkeypatch.setattr(ib.subprocess, "run", recorder(calls, out))
    ib.main([("1-b1.bundle", "b1.bundle")])
    pushes = [c for c in calls if "push" in c[0]]
    assert pushes and pushes[0][0][-1] == "refs/heads/import/b1:refs/heads/b1"  # the fast-forward push ran
    assert_hidden([c for c in calls if "verify" not in c[0]])  # the local bundle check needs no header


def test_auto_merge2_git_keeps_the_token_off_argv(monkeypatch):
    monkeypatch.setitem(sys.modules, "import_bundles", types.SimpleNamespace(AUTH=AUTH, call=None))
    am = load("auto_merge2", monkeypatch)
    calls = []
    monkeypatch.setattr(am.subprocess, "run", recorder(calls))
    am.git("fetch", "-q", "origin")
    am.run("push", "origin", "HEAD:refs/heads/main", timeout=60)
    assert_hidden(calls)
    assert calls[1][1]["timeout"] == 60  # other keywords still reach subprocess.run


def test_delivery_lead_git_keeps_the_token_off_argv_and_out_of_its_output(monkeypatch):
    monkeypatch.setitem(sys.modules, "import_bundles", types.SimpleNamespace(AUTH=AUTH, call=None))
    dl = load("delivery_lead", monkeypatch)
    calls = []

    def popen(argv, **kwargs):
        calls.append((argv, kwargs))
        return types.SimpleNamespace(pid=1, returncode=128, communicate=lambda timeout=None: ("", f"bad {AUTH}"))

    monkeypatch.setattr(dl.subprocess, "Popen", popen)
    rc, text = dl.git("fetch", "-q", "origin")
    assert_hidden(calls)
    assert "http.lowSpeedLimit=1000" in calls[0][0]  # the stall limit stays on the command line
    assert rc == 128 and SECRET not in text and "***" in text

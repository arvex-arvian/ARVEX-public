"""The installer's merge of the timing hooks into .claude/settings.local.json (#1835): keeps everything else, backs
up first, adds nothing twice and leaves a file it can't read alone."""

import json

import pytest

from scripts import rc_hook_settings
from scripts.rc_hook_settings import install, installed

PYTHONW = r"C:\ARVEX\.venv\Scripts\pythonw.exe"
HOOK = r"C:\ARVEX\scripts\rc_timing_hook.py"
OLD_COMMAND = f'"{PYTHONW}" "{HOOK}"'  # what #1121's installer wrote


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_a_new_file_gets_both_hooks(tmp_path):
    path = tmp_path / ".claude" / "settings.local.json"
    assert "UserPromptSubmit and Stop timing hooks" in install(path, PYTHONW, HOOK)
    hooks = read(path)["hooks"]
    assert hooks["UserPromptSubmit"][0]["hooks"][0] == {"type": "command", "command": OLD_COMMAND, "timeout": 5}
    assert hooks["Stop"][0]["hooks"][0]["command"] == f"{OLD_COMMAND} --event done"
    assert installed(path) and not path.with_name("settings.local.json.bak").exists()


def test_an_old_install_gets_only_the_stop_hook_and_keeps_the_rest(tmp_path):
    path = tmp_path / "settings.local.json"
    own_stop = {"hooks": [{"type": "command", "command": "my-own-stop.cmd"}]}
    old = {"permissions": {"allow": ["Bash(git status)"]}, "hooks": {
        "UserPromptSubmit": [{"hooks": [{"type": "command", "command": OLD_COMMAND, "timeout": 5}]}],
        "Stop": [own_stop]}}
    path.write_text(json.dumps(old), encoding="utf-8")
    assert not installed(path)
    assert "Added the Stop timing hook" in install(path, PYTHONW, HOOK)
    new = read(path)
    assert new["permissions"] == old["permissions"]
    assert new["hooks"]["UserPromptSubmit"] == old["hooks"]["UserPromptSubmit"]  # not added twice
    assert new["hooks"]["Stop"][0] == own_stop and len(new["hooks"]["Stop"]) == 2
    assert read(path.with_name("settings.local.json.bak")) == old
    assert installed(path)


def test_running_it_twice_changes_nothing(tmp_path):
    path = tmp_path / "settings.local.json"
    install(path, PYTHONW, HOOK)
    before = path.read_bytes()
    assert "already has the timing hooks" in install(path, PYTHONW, HOOK)
    assert path.read_bytes() == before and not path.with_name("settings.local.json.bak").exists()


@pytest.mark.parametrize("content", ["{broken", "[]", '{"hooks": []}', '{"hooks": {"Stop": {}}}'])
def test_a_file_it_cant_merge_into_is_left_alone(tmp_path, content):
    path = tmp_path / "settings.local.json"
    path.write_text(content, encoding="utf-8")
    said = install(path, PYTHONW, HOOK)
    assert said.startswith("Not changed:") and "--event done" in said
    assert path.read_text(encoding="utf-8") == content and not installed(path)


def test_installed_needs_both_hooks(tmp_path):
    path = tmp_path / "settings.local.json"
    assert not installed(path)  # missing
    path.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"command": f"{OLD_COMMAND} --event done"}]}]}}))
    assert not installed(path)  # no UserPromptSubmit: an open reply couldn't be seen
    path.write_text(json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": [{"command": OLD_COMMAND}]}],
                                          "Stop": [{"hooks": [{"command": OLD_COMMAND}]}]}}))
    assert not installed(path)  # the Stop one without --event done logs accepted lines


def test_main_wants_three_arguments(capsys):
    assert rc_hook_settings.main([]) == 2
    assert "rc_hook_settings.py" in capsys.readouterr().out

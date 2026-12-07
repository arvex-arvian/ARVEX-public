"""#216: the local brain setup script sets .env values without touching anything else."""

from pathlib import Path

import pytest

from arvex import envfile
from arvex.envfile import set_value

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "setup-local-brain.bat"


def test_replaces_the_line_in_place_and_keeps_the_rest(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# Claude\nANTHROPIC_API_KEY=sk-x\n\nARVEX_BACKUP_BRAIN=\nARVEX_TTS=edge\n", encoding="utf-8")
    assert set_value(env, "ARVEX_BACKUP_BRAIN", "ollama")
    assert env.read_text(encoding="utf-8") == (
        "# Claude\nANTHROPIC_API_KEY=sk-x\n\nARVEX_BACKUP_BRAIN=ollama\nARVEX_TTS=edge\n")
    assert not set_value(env, "ARVEX_BACKUP_BRAIN", "ollama")  # already set: nothing changes


def test_a_commented_line_is_used_and_a_missing_one_added(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# ARVEX_BACKUP_BRAIN_MODEL=\n", encoding="utf-8")
    set_value(env, "ARVEX_BACKUP_BRAIN_MODEL", "qwen2.5:7b")
    set_value(env, "ARVEX_LOCAL_FIRST", "true")
    assert env.read_text(encoding="utf-8") == "ARVEX_BACKUP_BRAIN_MODEL=qwen2.5:7b\nARVEX_LOCAL_FIRST=true\n"


def test_a_missing_file_is_created(tmp_path):
    env = tmp_path / ".env"
    set_value(env, "ARVEX_BACKUP_BRAIN", "ollama")
    assert env.read_text(encoding="utf-8") == "ARVEX_BACKUP_BRAIN=ollama\n"


@pytest.mark.parametrize("key, value", [("arvex_x", "1"), ("X=Y", "1"), ("ARVEX_X", "a b"), ("ARVEX_X", "a\nB=1"),
                                        ("ARVEX_X", '"quoted"')])
def test_unsafe_names_and_values_are_refused(tmp_path, key, value):
    with pytest.raises(ValueError):
        set_value(tmp_path / ".env", key, value)


def test_command_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(envfile, "PROJECT_ROOT", tmp_path)
    assert envfile.main(["ARVEX_BACKUP_BRAIN", "ollama"]) == 0
    assert "now set" in capsys.readouterr().out
    assert envfile.main(["ARVEX_BACKUP_BRAIN"]) == 2
    assert envfile.main(["ARVEX_BACKUP_BRAIN", "a b"]) == 1


def test_the_script_installs_pulls_and_sets_the_brain():
    text = SCRIPT.read_bytes().decode("ascii")
    assert "\r\n" in text  # a .bat needs Windows line ends
    assert "winget install --id Ollama.Ollama -e" in text
    assert "pull %MODEL%" in text and 'set "MODEL=qwen2.5:3b"' in text
    assert "-m arvex.envfile ARVEX_BACKUP_BRAIN ollama" in text
    assert "-m arvex --hardware" in text


def test_setup_can_run_the_script_without_it_waiting_for_a_key():
    # setup.ps1 (#47) passes "nopause"; double-clicking it still pauses so the message can be read.
    lines = [line.strip() for line in SCRIPT.read_bytes().decode("ascii").splitlines()]
    assert 'set "PAUSE=pause"' in lines and 'if /i "%~2"=="nopause" set "PAUSE=rem"' in lines
    assert "pause" not in lines and lines.count("%PAUSE%") == 4
    assert lines.index('if /i "%~2"=="nopause" set "PAUSE=rem"') < lines.index("%PAUSE%")
    assert "ARVEX_LOCAL_FIRST=true" not in "\n".join(lines)  # says "use local first" instead of editing .env


SETUP = SCRIPT.with_name("setup.ps1")
# What each answer to setup's brain question (#47) leaves in .env. The key itself is only ever typed into Notepad.
CHOICES = {
    "1": {},
    "2": {"ARVEX_BACKUP_BRAIN": "ollama", "ARVEX_BACKUP_BRAIN_MODEL": "qwen2.5:7b"},
    "3": {"ARVEX_BACKUP_BRAIN": "ollama", "ARVEX_BACKUP_BRAIN_MODEL": "qwen2.5:7b", "ARVEX_LOCAL_FIRST": "true"},
}


@pytest.mark.parametrize("choice", sorted(CHOICES))
def test_each_brain_choice_maps_to_these_env_values(tmp_path, choice):
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=\nARVEX_BACKUP_BRAIN=\nARVEX_LOCAL_FIRST=\n", encoding="utf-8")
    for key, value in CHOICES[choice].items():  # the same envfile calls the two scripts make
        set_value(env, key, value)
    values = dict(line.split("=", 1) for line in env.read_text(encoding="utf-8").splitlines())
    assert values["ANTHROPIC_API_KEY"] == ""  # setup never writes the key
    for key, value in CHOICES[choice].items():
        assert values[key] == value
    if choice == "1":
        assert values["ARVEX_BACKUP_BRAIN"] == "" and values["ARVEX_LOCAL_FIRST"] == ""


def test_setup_asks_for_the_brain_and_runs_these_commands():
    text = SETUP.read_bytes().decode("ascii")  # Windows PowerShell 5.1 reads a BOM-less script as ANSI
    assert "\r\n" in text
    assert "[switch]$ChooseBrain" in text
    assert "-m arvex.hardware --pick" in text
    assert '& cmd.exe /c "scripts\\setup-local-brain.bat" $model nopause' in text
    assert "-m arvex.envfile ARVEX_LOCAL_FIRST $localFirst" in text
    assert '$localFirst = if ($answer -eq "3" -and $localOk) { "true" }' in text  # only after the install worked
    assert 'Start-Process notepad.exe -ArgumentList ".env" -Wait' in text
    for option in ("1) Claude", "2) Free local brain", "3) Both: local first"):
        assert option in text
    assert '$default = if ($tag -eq "none") { "1" } else { "3" }' in text


def test_setup_never_reads_prints_or_logs_the_key():
    text = SETUP.read_bytes().decode("ascii")
    for banned in ("Get-Content", "Start-Transcript", "Out-File", "cat .env", "type .env", "-AsSecureString"):
        assert banned not in text
    assert "Select-String -Path .env" in text and "-Quiet" in text.split("Select-String -Path .env", 1)[1][:80]
    asks = [line for line in text.splitlines() if "Read-Host" in line]
    assert all("key" not in line.lower() for line in asks if "Setup didn't finish" not in line)

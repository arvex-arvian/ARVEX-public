"""Office pushes open the office thread when tapped and are logged (#2306). Stubbed urlopen, no network."""

import importlib.util
import io
import pathlib
import urllib.error

import office_push  # scripts/office-pc, on the path from conftest
import pytest

ROOT = pathlib.Path(__file__).parents[1]
TOPIC = "secret_topic-123"
LINK = "https://claude.ai/code/project/chan_X?thread=cmsg_Y"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "office-pc" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def pushes(monkeypatch, tmp_path):
    """Stubbed ntfy: records each request; a topic ending in "down" fails like a dead network."""
    sent = []

    def urlopen(req, timeout=0):
        if req.full_url.endswith("down"):
            raise urllib.error.URLError("dns")
        sent.append(req)
        return io.BytesIO()
    monkeypatch.setattr(office_push.urllib.request, "urlopen", urlopen)
    monkeypatch.delenv("ARVEX_OFFICE_THREAD_URL", raising=False)
    (tmp_path / "push-log").mkdir()
    return sent


def logged():
    path = office_push.SENT_LOG
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def test_click_is_sent_when_the_thread_link_is_set(monkeypatch, pushes):
    monkeypatch.setenv("ARVEX_OFFICE_THREAD_URL", LINK)
    office_push.send(TOPIC, "ARVEX office", "hello", "notify")
    assert pushes[0].get_header("Click") == LINK and pushes[0].full_url == f"https://ntfy.sh/{TOPIC}"


@pytest.mark.parametrize("value", ["", "   ", "http://claude.ai/x", "https://a b", "https://a\r\nX-Evil: 1"])
def test_no_click_when_the_link_is_blank_or_not_a_plain_https_link(monkeypatch, pushes, value):
    monkeypatch.setenv("ARVEX_OFFICE_THREAD_URL", value)
    office_push.send(TOPIC, "ARVEX office", "hello", "notify")
    assert pushes[0].get_header("Click") is None and pushes[0].data == b"hello"


def test_the_link_is_read_from_the_env_file_when_not_in_the_environment(pushes, tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"ARVEX_NTFY_TOPIC={TOPIC}\nARVEX_OFFICE_THREAD_URL={LINK}\n", encoding="utf-8")
    assert office_push.thread_url(env) == LINK
    assert office_push.thread_url(tmp_path / "missing.env") == ""


def test_one_log_line_per_push_without_the_topic_or_the_link(monkeypatch, pushes):
    monkeypatch.setenv("ARVEX_OFFICE_THREAD_URL", LINK)
    office_push.send(TOPIC, "ARVEX 🚨", f"Line one\nline two mentions {TOPIC}", "heartbeat", "high")
    office_push.send(TOPIC, "ARVEX office", "second", "notify")
    first, second = logged()
    assert " heartbeat | ARVEX 🚨 | Line one / line two mentions ***" in first
    assert second.endswith(" notify | ARVEX office | second")
    text = "\n".join(logged())
    assert TOPIC not in text and "claude.ai" not in text and "thread=" not in text


def test_a_log_that_cant_be_written_never_stops_the_push(monkeypatch, pushes, tmp_path):
    monkeypatch.setattr(office_push, "SENT_LOG", tmp_path / "push-log")  # a folder: open() fails
    office_push.send(TOPIC, "ARVEX office", "still sent", "notify")
    assert [r.data for r in pushes] == [b"still sent"]
    monkeypatch.setattr(office_push, "SENT_LOG", tmp_path / "no-such-folder" / "ntfy-sent.log")
    assert office_push.log_sent("notify", "t", "m") is False
    assert not (tmp_path / "no-such-folder").exists()  # never made: other PCs and CI get no stray file


def test_a_failed_push_raises_and_writes_no_line(pushes):
    with pytest.raises(OSError):
        office_push.send("topic_down", "ARVEX office", "lost", "notify")
    assert logged() == []


def test_notify_keeps_title_high_file_and_body(monkeypatch, pushes, tmp_path):
    notify = load("notify")
    env = tmp_path / ".env"
    env.write_text(f"ARVEX_NTFY_TOPIC={TOPIC}\nARVEX_OFFICE_THREAD_URL={LINK}\n", encoding="utf-8")
    monkeypatch.setattr(notify, "ENV_FILE", env)
    notify.main(["--title", "ARVEX merged", "--high", "PR", "#12", "merged"])
    body = tmp_path / "body.txt"
    body.write_text("✅ ready\n1. check it\n", encoding="utf-8")
    notify.main(["--file", str(body)])
    one, two = pushes
    assert one.get_header("Title") == "ARVEX merged" and one.get_header("Priority") == "high"
    assert one.data == b"PR #12 merged" and one.get_header("Click") == LINK
    assert two.get_header("Title") == "ARVEX office" and two.get_header("Priority") == "default"
    assert two.data == "✅ ready\n1. check it".encode()
    assert len(logged()) == 2 and logged()[0].endswith(" notify | ARVEX merged | PR #12 merged")


def test_heartbeat_pushes_open_the_thread_and_are_logged(monkeypatch, pushes, tmp_path):
    hb = load("heartbeat")
    env = tmp_path / ".env"
    env.write_text(f"ARVEX_OFFICE_THREAD_URL={LINK}\n", encoding="utf-8")
    monkeypatch.setattr(hb, "env_path", str(env))
    hb.send(TOPIC, "ARVEX: office guard on DILSHAN is silent", "It last ran 31 minutes ago.")
    assert pushes[0].get_header("Click") == LINK and pushes[0].get_header("Priority") == "high"
    assert " heartbeat | ARVEX: office guard on DILSHAN is silent | " in logged()[0]


def test_backup_push_sends_click_from_the_same_setting_and_logs_safely():
    push = (ROOT / "scripts" / "gitea" / "backup-push.ps1").read_text(encoding="utf-8")
    assert "'^ARVEX_OFFICE_THREAD_URL=(https://[!-~]+?)\\s*$'" in push and "$headers.Click =" in push
    assert "-Headers $headers" in push
    log = push[push.index("try {"):push.index("} catch {")]
    assert 'C:\\gitea\\log\\ntfy-sent.log' in log and '.Replace($topic, "***")' in log and "-ErrorAction Stop" in log
    assert push.index("Invoke-RestMethod") < push.index("Add-Content")  # logged only after it went out
    assert "$link" not in log and "Click" not in log

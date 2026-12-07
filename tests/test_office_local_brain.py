"""#1100: simple office jobs on the local brain, Claude for the rest, with a fallback and a usage log. No network."""

import json
import urllib.error

import pytest

from scripts import office_local_brain as lb


def ok_check(text):
    return text.startswith("SUMMARY:")


def post_answer(text):
    return lambda url, body, timeout: {"message": {"content": text}}


@pytest.mark.parametrize("switch", [None, "", "off", "false"])
def test_off_by_default(switch):
    assert lb.route("summary", switch) == lb.Route("claude", "local brain off")


@pytest.mark.parametrize("kind", ["build", "code-review", "security-review", "approver", "fix", "unknown"])
def test_hard_or_unknown_work_stays_with_claude(kind):
    assert lb.route(kind, "on").where == "claude"


def test_simple_jobs_go_local_unless_too_long():
    assert lb.route("ci-triage", "on") == lb.Route("local", "simple job")
    assert lb.route("summary", "on", size_chars=50000).where == "claude"


def test_a_good_answer_is_used():
    seen = {}

    def post(url, body, timeout):
        seen.update(url=url, model=body["model"], timeout=timeout)
        return {"message": {"content": "SUMMARY: all green"}}

    got = lb.ask_local("sys", "status?", ok_check, post=post)
    assert got == lb.Answer("SUMMARY: all green", "ok")
    assert seen == {"url": "http://127.0.0.1:11434/api/chat", "model": "qwen2.5:3b", "timeout": lb.TIMEOUT}


@pytest.mark.parametrize("post, why", [
    (post_answer("rambling with no format"), "answer failed the format check"),
    (post_answer("   "), "empty answer"),
    (lambda *a: (_ for _ in ()).throw(TimeoutError()), "timed out"),
    (lambda *a: (_ for _ in ()).throw(urllib.error.URLError("refused")), "local brain unreachable (URLError)"),
])
def test_claude_takes_over_with_the_reason(post, why):
    assert lb.ask_local("sys", "x", ok_check, post=post) == lb.Answer(None, why)


@pytest.mark.parametrize("url", ["http://127.0.0.1:11434@example.com", "http://user:pw@127.0.0.1:11434",
                                 "https://127.0.0.1:11434", "http://127.0.0.1.example.com:11434", "ftp://localhost",
                                 "http://[::1]:99999", "http://10.0.0.5:11434", "127.0.0.1:11434"])
def test_only_plain_http_to_this_pc_is_allowed(url):
    assert not lb.on_this_pc(url)
    got = lb.ask_local("sys", "x", ok_check, url=url, post=lambda *a: pytest.fail("must not be called"))
    assert got.text is None and "not on this PC" in got.why


@pytest.mark.parametrize("url", ["http://127.0.0.1:11434", "http://localhost:11434/", "http://[::1]:11434"])
def test_this_pc_is_allowed(url):
    assert lb.on_this_pc(url)


def test_a_check_that_raises_hands_the_job_to_claude():
    def broken(text):
        raise KeyError("x")

    got = lb.ask_local("sys", "x", broken, post=post_answer("SUMMARY: ok"))
    assert got == lb.Answer(None, "the format check failed (KeyError)")


def test_the_call_never_goes_through_a_proxy():
    assert not any(isinstance(h, lb.urllib.request.ProxyHandler) and h.proxies for h in lb._NO_PROXY.handlers)


def test_nothing_goes_to_an_address_off_this_pc():
    def post(*a):
        raise AssertionError("must not be called")

    got = lb.ask_local("sys", "x", ok_check, url="https://api.example.com", post=post)
    assert got.text is None and "not on this PC" in got.why


def test_the_log_says_where_it_ran_why_and_what_it_saved(tmp_path):
    log = tmp_path / "local-brain.jsonl"
    local = lb.route("summary", "on")
    lb.record(log, "summary", local, lb.Answer("SUMMARY: ok", "ok"), now=100)
    lb.record(log, "summary", local, lb.Answer(None, "timed out"), now=101)
    lb.record(log, "build", lb.route("build", "on"), None, now=102)
    lines = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert [(x["ran"], x["why"], x["saved_tokens"]) for x in lines] == [
        ("local", "ok", lb.LOCAL_KINDS["summary"]), ("claude", "timed out", 0),
        ("claude", "build stays with Claude", 0)]


@pytest.mark.parametrize("reply", [[], {"message": "x"}, {"message": None}, {}, {"message": {"content": 7}}, "text"])
def test_an_unexpected_reply_shape_falls_back_instead_of_raising(reply):
    """#2198: valid JSON that isn't Ollama's chat reply is a fallback with its reason, never an AttributeError."""
    assert lb.ask_local("sys", "x", ok_check, post=lambda *a: reply) == lb.Answer(None, "unexpected reply shape")


def test_a_reply_cut_off_mid_way_falls_back():
    import http.client

    def post(*a):
        raise http.client.IncompleteRead(b"{\"mess")

    assert lb.ask_local("sys", "x", ok_check, post=post) == lb.Answer(None, "local brain unreachable (IncompleteRead)")

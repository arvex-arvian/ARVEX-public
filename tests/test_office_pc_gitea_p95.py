"""#1903: the Gitea p95 script's maths and pass/fail edge. Fake reads and clocks, no network."""

import importlib.util
import pathlib

import pytest

spec = importlib.util.spec_from_file_location(
    "gitea_p95", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "gitea_p95.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)


def test_p95_nearest_rank():
    assert g.p95([float(i) for i in range(1, 21)]) == 19.0  # 20 samples: the 19th smallest
    assert g.p95([3.0, 1.0, 2.0]) == 3.0
    assert g.p95([7.0]) == 7.0


def test_p95_needs_samples():
    with pytest.raises(ValueError):
        g.p95([])


def test_exactly_five_seconds_passes_and_just_over_fails():
    assert g.verdict(5.0) is True
    assert g.verdict(5.01) is False
    text, ok = g.report([1.0] * 18 + [5.0, 9.0], 0)  # the 19th of 20 is exactly 5.0
    assert ok is True and text.startswith("PASS")
    text, ok = g.report([1.0] * 18 + [5.5, 5.5], 0)
    assert ok is False and text.startswith("FAIL")


def test_sample_times_a_read():
    ticks = iter([0.0, 2.5])
    assert g.sample(lambda: None, lambda: next(ticks)) == (2.5, True)


def test_unreachable_gitea_fails_without_a_crash():
    def refuse():
        raise ConnectionRefusedError("secret-token-123")

    seconds, failed = g.measure(refuse, 4)
    assert failed == 4
    text, ok = g.report(seconds, failed)
    assert ok is False and "did not answer" in text and "secret-token-123" not in text


def test_some_failures_count_as_the_timeout():
    calls = iter([None, None, ValueError("x"), None])

    def read():
        v = next(calls)
        if v:
            raise v

    seconds, failed = g.measure(read, 4, clock=lambda: 0.0)
    assert failed == 1 and max(seconds) == g.TIMEOUT
    text, ok = g.report(seconds, failed)
    assert ok is False and "1 failed" in text


def test_main_exit_codes_and_no_token_in_output(tmp_path, monkeypatch):
    tok = tmp_path / "t.txt"
    tok.write_text("s3cr3t-token\n")
    lines = []
    monkeypatch.setattr(g, "make_read", lambda token: (lambda: None))
    assert g.main(["--token-file", str(tok), "--samples", "3"], out=lines.append) == 0
    assert g.main(["--token-file", str(tmp_path / "missing")], out=lines.append) == 2
    tok.write_text("")
    assert g.main(["--token-file", str(tok)], out=lines.append) == 2
    assert lines and not any("s3cr3t" in line for line in lines)


def test_main_fails_when_gitea_is_down(tmp_path, monkeypatch):
    tok = tmp_path / "t.txt"
    tok.write_text("tok")

    def boom():
        raise OSError("down")

    monkeypatch.setattr(g, "make_read", lambda token: boom)
    assert g.main(["--token-file", str(tok), "--samples", "2"], out=lambda s: None) == 1


class _Resp:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.body


class _Opener:
    def __init__(self, resp=None, exc=None):
        self.resp, self.exc, self.seen = resp, exc, None

    def open(self, req, timeout=None):
        self.seen = req
        if self.exc:
            raise self.exc
        return self.resp


def test_make_read_sends_a_get_with_the_token_header():
    op = _Opener(resp=_Resp(b"[]"))
    g.make_read("tok", "http://x/api", opener=op)()
    assert op.seen.get_method() == "GET"
    assert op.seen.get_header("Authorization") == "token tok"
    assert op.seen.full_url.startswith("http://x/api/repos/")


def test_make_read_failures_count_as_failed_samples():
    import urllib.error
    bad = (_Opener(exc=urllib.error.HTTPError("u", 500, "e", None, None)), _Opener(resp=_Resp(b"not json")))
    for op in bad:
        seconds, failed = g.measure(g.make_read("tok", opener=op), 2)
        assert failed == 2 and seconds == [g.TIMEOUT] * 2


def test_redirects_are_not_followed():
    import urllib.request
    req = urllib.request.Request("http://127.0.0.1:3000/x", headers={"Authorization": "token t"})
    assert g._NoRedirect().redirect_request(req, None, 302, "Found", {}, "http://evil/") is None


def test_token_file_with_a_bom_is_read(tmp_path, monkeypatch):
    tok = tmp_path / "t.txt"
    tok.write_bytes(b"\xef\xbb\xbftok")
    got = []
    monkeypatch.setattr(g, "make_read", lambda token: got.append(token) or (lambda: None))
    assert g.main(["--token-file", str(tok), "--samples", "1"], out=lambda s: None) == 0
    assert got == ["tok"]

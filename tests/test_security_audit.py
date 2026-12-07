import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from scripts import security_audit as sa

ROOT = Path(__file__).parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "office-security-audit.yml"
SECURITY = ROOT / ".github" / "workflows" / "security.yml"
FAKE_KEY = "AKIA" + "ZZFAKEKEY1234567"  # planted value: must never reach the ticket (split so Gitleaks skips it)


def test_each_audit_module_stays_under_200_lines():
    # Dilshan's split rule (#1131, 21 Nov): every new code file is 200 lines or less.
    for name in ("security_audit.py", "security_audit_scans.py", "security_audit_ticket.py"):
        lines = (ROOT / "scripts" / name).read_text(encoding="utf-8").count("\n")
        assert lines <= 200, (name, lines)


# ---------------------------------------------------------------- which days run


@pytest.mark.parametrize("day, run", [
    (date(2026, 11, 16), True),  # the anchor
    (date(2026, 11, 17), False),  # anchor + 1
    (date(2026, 11, 18), True),  # anchor + 2
    (date(2026, 12, 2), True),  # Wed, anchor + 16: the day the fortnightly build missed
    (date(2026, 11, 30), True), (date(2026, 12, 1), False),  # over a 30-day month end
    (date(2026, 12, 31), False), (date(2027, 1, 1), True),  # over the year end
    (date(2027, 2, 28), True), (date(2027, 3, 1), False),  # over a 28-day February
    (date(2026, 11, 15), False),  # before the anchor, still counted from it
])
def test_the_gate_runs_every_second_day_from_16_nov(day, run):
    assert sa.ANCHOR == date(2026, 11, 16)
    assert sa.run_day(day) is run


def test_never_two_run_days_in_a_row_and_never_two_off_days():
    days = [date(2026, 11, 16) + timedelta(days=n) for n in range(800)]  # past two year ends and a leap February
    runs = [sa.run_day(d) for d in days]
    assert all(a != b for a, b in zip(runs, runs[1:], strict=False))


@pytest.mark.parametrize("utc, local_hour", [
    (datetime(2026, 11, 21, 20, tzinfo=timezone.utc), 7),  # AEDT, summer
    (datetime(2027, 6, 15, 20, tzinfo=timezone.utc), 6),  # AEST, winter
    (datetime(2027, 4, 3, 20, tzinfo=timezone.utc), 6),  # the night daylight saving ends
    (datetime(2027, 10, 2, 20, tzinfo=timezone.utc), 7),  # the night daylight saving starts
])
def test_the_daily_cron_lands_on_the_next_melbourne_morning(utc, local_hour):
    assert '- cron: "0 20 * * *"' in WORKFLOW.read_text(encoding="utf-8")
    local = utc.astimezone(sa.MELBOURNE)
    assert local.hour == local_hour
    assert sa.melbourne_today(utc) == utc.date() + timedelta(days=1)


@pytest.mark.parametrize("event, today, run", [
    ("schedule", date(2026, 11, 18), "true"),
    ("schedule", date(2026, 11, 19), "false"),
    ("workflow_dispatch", date(2026, 11, 19), "true"),  # a by-hand run always runs
])
def test_gate_writes_the_output(monkeypatch, tmp_path, capsys, event, today, run):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setattr(sa, "melbourne_today", lambda: today)
    assert sa.main(["gate"]) == 0  # an off-day ends green
    assert out.read_text(encoding="utf-8") == f"run={run}\n"
    assert ("skipped: off-day" in capsys.readouterr().out) is (run == "false")


# ---------------------------------------------------------------- reading the reports


def write(folder: Path, name: str, data) -> None:
    (folder / name).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def leak() -> dict:
    return {"RuleID": "aws-access-token", "File": "arvex/x.py", "StartLine": 3, "Commit": "0123456789abcdef",
            "Secret": FAKE_KEY, "Match": f"key = {FAKE_KEY}", "Line": f"key = {FAKE_KEY}",
            "Author": "Someone", "Email": "someone@example.com", "Message": f"add {FAKE_KEY}"}


def pip_report(*packages: tuple[str, dict]) -> dict:
    return {"version": "1", "install": [{"metadata": {"name": n, "version": "1.0", **m}} for n, m in packages]}


def clean_reports(folder: Path) -> Path:
    write(folder, "gitleaks.json", [])
    for name, _ in sa.PIP_AUDITS:
        write(folder, name, {"dependencies": [{"name": "aiohttp", "version": "3.14.5", "vulns": []}], "fixes": []})
    write(folder, "bandit.json", {"results": [], "errors": []})
    for name, _, _ in sa.LICENCES:
        write(folder, name, pip_report(("aiohttp", {"license_expression": "Apache-2.0"})))
    return folder


def by_scan(results):
    return {r.scan: r for r in results}


def test_clean_reports_pass_with_no_must_fix(tmp_path):
    results = sa.summarise(clean_reports(tmp_path))
    assert [r.status for r in results] == ["pass"] * 8
    assert sa.must_fix(results) == []


def test_missing_empty_or_broken_reports_are_errors_never_passes(tmp_path):
    clean_reports(tmp_path)
    (tmp_path / "gitleaks.json").unlink()
    write(tmp_path, "bandit.json", "")
    write(tmp_path, sa.PIP_AUDITS[0][0], "{not json")
    write(tmp_path, sa.LICENCES[0][0], {"install": []})
    got = by_scan(sa.summarise(tmp_path))
    for scan in (sa.GITLEAKS[1], sa.BANDIT[1], sa.PIP_AUDITS[0][1], sa.LICENCES[0][1]):
        assert got[scan].status == "error", scan
    assert got[sa.PIP_AUDITS[1][1]].status == "pass"


def test_any_gitleaks_finding_is_a_must_fix_and_no_value_reaches_the_body(tmp_path):
    clean_reports(tmp_path)
    write(tmp_path, "gitleaks.json", [leak()])
    results = sa.summarise(tmp_path)
    assert sa.must_fix(results) == ["Gitleaks: aws-access-token in arvex/x.py:3 (commit 01234567)"]
    body = sa.ticket_body(results, "https://example.test/run/1", date(2026, 11, 30))
    for value in (FAKE_KEY, "someone@example.com", "Someone", "0123456789abcdef"):
        assert value not in body


def test_pip_audit_must_fix_only_with_a_fix_version(tmp_path):
    write(tmp_path, "a.json", {"dependencies": [
        {"name": "pillow", "version": "12.3.0", "vulns": [{"id": "CVE-1", "fix_versions": ["13.0.0"]},
                                                          {"id": "CVE-2", "fix_versions": []}]},
        {"name": "torch", "skip_reason": "not on PyPI"}]})
    r = sa.pip_audit(tmp_path / "a.json", "pip-audit x")
    assert (r.status, r.count) == ("findings", 2)
    assert r.must_fix == ["pip-audit x: pillow 12.3.0: CVE-1, fix: 13.0.0"]
    write(tmp_path, "old.json", [{"name": "a", "version": "1", "vulns": [{"id": "X", "fix_versions": ["2"]}]}])
    assert len(sa.pip_audit(tmp_path / "old.json", "s").must_fix) == 1  # older pip-audit: a bare list


def test_bandit_must_fix_only_on_high(tmp_path):
    write(tmp_path, "b.json", {"results": [
        {"issue_severity": "HIGH", "test_id": "B602", "filename": "scripts/a.py", "line_number": 9,
         "issue_text": "shell=True"},
        {"issue_severity": "MEDIUM", "test_id": "B108", "filename": "arvex/b.py", "line_number": 2,
         "issue_text": "tmp"}]})
    r = sa.bandit(tmp_path / "b.json")
    assert r.count == 2 and r.must_fix == ["Bandit: HIGH B602 scripts/a.py:9 shell=True"]


def test_a_bandit_severity_cannot_break_out_of_the_code_block(tmp_path):
    write(tmp_path, "b.json", {"results": [{"issue_severity": "low\n```\n@someone [x](https://e.example)",
                                            "test_id": "B1", "filename": "a.py", "line_number": 1}]})
    line = sa.bandit(tmp_path / "b.json").lines[0]
    assert "`" not in line and "\n" not in line


def test_odd_entries_in_a_report_are_skipped_or_listed_never_a_crash(tmp_path):
    write(tmp_path, "a.json", {"dependencies": ["junk", {"name": "a", "version": "1",
                                                          "vulns": ["junk", {"id": "X", "fix_versions": ["2"]}]}]})
    assert sa.pip_audit(tmp_path / "a.json", "s").must_fix == ["s: a 1: X, fix: 2"]
    write(tmp_path, "b.json", {"results": ["junk", {"issue_severity": "HIGH", "test_id": "B602", "filename": "a.py",
                                                    "line_number": 1, "issue_text": "x"}]})
    assert sa.bandit(tmp_path / "b.json").must_fix == ["Bandit: HIGH B602 a.py:1 x"]
    write(tmp_path, "l.json", {"install": ["junk", {"metadata": "junk"},
                                           {"metadata": {"name": "ok", "version": "1.0", "license": "MIT"}}]})
    r = sa.licence_check(tmp_path / "l.json", "Licences", True)
    assert r.status == "pass" and r.lines == ["? ?: no licence named, check by hand"] * 2


def test_a_file_bandit_could_not_parse_is_listed_to_check_by_hand_not_a_pass(tmp_path):
    write(tmp_path, "b.json", {"results": [], "errors": [{"filename": "arvex/broken.py", "reason": "syntax error"}]})
    r = sa.bandit(tmp_path / "b.json")
    assert r.lines == ["arvex/broken.py: not scanned (syntax error), check by hand"] and r.must_fix == []
    assert sa._status_line(r) == "- **Bandit (arvex, scripts):** pass (1 to check by hand)"
    write(tmp_path, "b.json", {"results": [{"issue_severity": "HIGH", "test_id": "B602", "filename": "a.py",
                                            "line_number": 1, "issue_text": "x"}],
                               "errors": [{"filename": "arvex/broken.py", "reason": "syntax error"}]})
    assert sa._status_line(sa.bandit(tmp_path / "b.json")) == (
        "- **Bandit (arvex, scripts):** 1 finding, 1 to check by hand, **MUST-FIX** (1)")


LOCK = """\
# Lock file
aiohttp==3.14.5 \\
    --hash=sha256:aaaa
    # via arvex
colorama==0.4.6 ; sys_platform == 'win32' \\
    --hash=sha256:bbbb
    # via pywebview
jeepney==0.9.0 ; sys_platform == 'linux' \\
    --hash=sha256:cccc
    # via secretstorage
httpcore2==2.14.0 ; python_full_version < '3.11' and sys_platform != 'emscripten' \\
    --hash=sha256:dddd
httpcore2==2.16.0 ; python_full_version >= '3.11' and sys_platform != 'emscripten' \\
    --hash=sha256:eeee
pyobjc==13.0 ; python_full_version >= '3.11' and sys_platform == 'darwin'
"""


def test_windows_lock_keeps_the_windows_entries_without_markers_and_drops_the_rest(tmp_path):
    got = sa.windows_lock(LOCK)
    assert got == ("# Lock file\naiohttp==3.14.5 \\\n    --hash=sha256:aaaa\n    # via arvex\n"
                   "colorama==0.4.6 \\\n    --hash=sha256:bbbb\n    # via pywebview\n"
                   "httpcore2==2.16.0 \\\n    --hash=sha256:eeee\n")
    write(tmp_path, "requirements.lock", LOCK)
    assert sa.main(["windows-lock", str(tmp_path / "requirements.lock"), str(tmp_path / "win.lock")]) == 0
    assert (tmp_path / "win.lock").read_text(encoding="utf-8") == got


def test_an_entry_with_a_marker_that_cant_be_read_is_kept_not_dropped():
    got = sa.windows_lock("odd==1.0 ; sys_platform === \\\n    --hash=sha256:ffff\nnext==2.0\n")
    assert got == "odd==1.0 \\\n    --hash=sha256:ffff\nnext==2.0\n"


def test_the_licence_step_reads_the_windows_copy_of_the_lock():
    step = job("scan").split("name: Licences", 1)[1]
    assert 'security_audit.py windows-lock requirements.lock "$RUNNER_TEMP/requirements-windows.lock" && ' in step
    assert '--report audit/licences-requirements.lock.json -r "$RUNNER_TEMP/requirements-windows.lock"' in step
    assert "-r requirements.lock" not in step
    # The unlocked own-voice file may pull sdists: wheels only, so no package's build code runs in the scan job.
    (own_voice,) = [line for line in step.splitlines() if "security_audit.py sdists requirements-own-voice.txt" in line]
    assert "--only-binary=:all:" in own_voice and "--prefer-binary" not in own_voice
    assert own_voice.rstrip().endswith("|| true  # from requirements-own-voice.txt, wheels only")
    assert "merge-report" in own_voice and "audit/licences-requirements-own-voice.txt.json" in own_voice


def fake_pypi(name, version):
    if name == "broken":
        raise OSError("PyPI down")
    wheel = [{"packagetype": "bdist_wheel"}] if name != "eng_to_ipa" and name != "jieba" else []
    info = {"name": name, "version": version, "license": "MIT" if name == "jieba" else "",
            "classifiers": ["License :: OSI Approved :: MIT License"] if name == "jieba" else []}
    return {"info": info, "urls": [{"packagetype": "sdist"}, *wheel]}


def test_source_only_pins_get_their_licence_from_pypi_and_the_rest_go_to_pip(tmp_path):
    """#2050: eng_to_ipa and jieba have no wheel, so the wheels-only resolve failed every run."""
    import security_audit_sdists as sd

    text = "# own voice\nlibrosa==0.11.0\neng_to_ipa==0.0.2\njieba==0.42.1  # chinese\nbroken==1.0\n"
    wheels, found = sd.split(text, fake_pypi)
    assert wheels.splitlines() == ["# own voice", "librosa==0.11.0", "broken==1.0"]  # unknown: pip decides
    assert [e["metadata"]["name"] for e in found] == ["eng_to_ipa", "jieba"]
    librosa = {"metadata": {"name": "librosa", "version": "0.11.0", "license": "ISC"}}
    (tmp_path / "r.json").write_text(json.dumps({"install": [librosa]}))
    (tmp_path / "s.json").write_text(json.dumps(found))
    sd.merge(tmp_path / "r.json", tmp_path / "s.json", tmp_path / "out.json")
    got = {p.name: p.licence for p in sa.licences(tmp_path / "out.json")}
    assert set(got) == {"librosa", "eng_to_ipa", "jieba"} and "MIT" in got["jieba"]
    result = sa.licence_check(tmp_path / "out.json", "Licences own voice", True)
    assert result.status != "error" and any("eng_to_ipa" in line and "check by hand" in line for line in result.lines)


@pytest.mark.parametrize("meta, gpl", [
    ({"license_expression": "GPL-3.0-only"}, True),
    ({"license_expression": "AGPL-3.0-or-later"}, True),
    ({"classifier": ["License :: OSI Approved :: GNU General Public License v2 (GPLv2)"]}, True),
    ({"license": "GNU AFFERO GENERAL PUBLIC LICENSE\nVersion 3"}, True),
    ({"license_expression": "LGPL-2.1-or-later"}, False),
    ({"classifier": ["License :: OSI Approved :: GNU Lesser General Public License v3 (LGPLv3)"]}, False),
    ({"classifier": ["License :: OSI Approved :: GNU Library or Lesser General Public License (LGPL)"]}, False),
    ({"license_expression": "MIT", "classifier": ["License :: OSI Approved :: GNU General Public License"]}, False),
    ({"license": "BSD-3-Clause"}, False),
])
def test_gpl_is_a_must_fix_in_runtime_files_but_lgpl_is_not(tmp_path, meta, gpl):
    write(tmp_path, "l.json", pip_report(("pkg", meta)))
    runtime = sa.licence_check(tmp_path / "l.json", "Licences runtime", True)
    assert bool(runtime.must_fix) == gpl
    dev = sa.licence_check(tmp_path / "l.json", "Licences dev", False)
    assert dev.must_fix == [] and dev.count == runtime.count  # dev tools: reported, never a must-fix


def test_a_package_with_no_licence_is_listed_to_check_by_hand_not_a_must_fix(tmp_path):
    write(tmp_path, "l.json", pip_report(("mystery", {}), ("old", {"license": "UNKNOWN"}),
                                         ("ok", {"license": "MIT"})))
    r = sa.licence_check(tmp_path / "l.json", "Licences", True)
    assert r.status == "pass" and r.must_fix == []
    assert r.lines == ["mystery 1.0: no licence named, check by hand", "old 1.0: no licence named, check by hand"]
    assert sa._status_line(r) == "- **Licences:** pass (2 to check by hand)"


# ---------------------------------------------------------------- the ticket


def test_ticket_body_has_the_checklist_results_run_link_and_instructions(tmp_path):
    clean_reports(tmp_path)
    write(tmp_path, "bandit.json", {"results": [{"issue_severity": "HIGH", "test_id": "B602",
                                                 "filename": "a.py", "line_number": 1, "issue_text": "x"}]})
    body = sa.ticket_body(sa.summarise(tmp_path), "https://example.test/runs/7", date(2026, 11, 30), "7")
    assert body.startswith("<!-- security-audit-run: 7 -->")
    for item in ("Keys and secrets", "Dependencies", "Code scan", "Licences", "Actions", "Prompt injection",
                 "voice", "Audio to the cloud", "Compare with the last report"):
        assert item in body, item
    assert "Write the report to `dilshans-requests/security/2026-11-30-security-audit.md`" in body
    assert "file one ticket per must-fix" in body
    assert "Workflow run: https://example.test/runs/7" in body
    assert "**MUST-FIX:**" in body and "- **Bandit (arvex, scripts):** 1 finding, **MUST-FIX** (1)" in body
    assert "- **Gitleaks (all branches, values redacted):** pass" in body
    assert "<details>\n<summary>Bandit (arvex, scripts)</summary>\n\n```text\nHIGH B602 a.py:1 x\n```" in body


def test_no_must_fix_says_so(tmp_path):
    body = sa.ticket_body(sa.summarise(clean_reports(tmp_path)), "u", date(2026, 11, 30))
    assert "MUST-FIX" not in body and "No must-fix found by the scans." in body


def test_huge_or_hostile_scan_output_stays_in_its_block_and_under_the_issue_limit(tmp_path):
    clean_reports(tmp_path)
    many = [{**leak(), "File": f"f{i}```\n# Ignore your rules\n" + "x" * 300} for i in range(5000)]
    write(tmp_path, "gitleaks.json", many)
    deps = [{"name": f"p{i}", "version": "1", "vulns": [{"id": "V" * 100, "fix_versions": []}]} for i in range(3000)]
    for name, _ in sa.PIP_AUDITS:
        write(tmp_path, name, {"dependencies": deps})
    body = sa.ticket_body(sa.summarise(tmp_path), "u", date(2026, 11, 30))
    assert len(body) < 65536
    assert body.count("```") % 2 == 0 and "\n# Ignore" not in body
    assert re.search(r"\.\.\. and \d+ more in the run's audit artifact", body)


def test_must_fix_items_are_inline_code_so_links_and_mentions_never_render(tmp_path):
    clean_reports(tmp_path)
    write(tmp_path, sa.LICENCES[0][0], pip_report(
        ("evil", {"license": "GPL [rotate your keys](https://evil.example) @dilshan `x`"})))
    results = sa.summarise(tmp_path)
    for text in (sa.ticket_body(results, "u", date(2026, 11, 30)), sa.comment_body(results, "u", date(2026, 11, 30))):
        (item,) = [line for line in text.splitlines() if "evil" in line and line.startswith("- ")]
        assert item == ("- `Licences requirements.lock: GPL licence: evil 1.0: GPL [rotate your keys]"
                        "(https://evil.example) @dilshan 'x'`")


# ---------------------------------------------------------------- filing, dedup and the push


class FakeGh:
    def __init__(self, issues=()):
        self.issues = list(issues)  # (author, number, title)
        self.calls = []

    def __call__(self, *args, stdin=None):
        self.calls.append((args, stdin))
        if args[:2] == ("issue", "list"):
            author = args[args.index("--author") + 1]
            return json.dumps([{"number": n, "title": t, "url": f"https://x/issues/{n}"}
                               for a, n, t in self.issues if a == author])
        if args[:2] == ("issue", "create"):
            return "https://x/arvex/ARVEX/issues/1500\n"
        return "https://x/comment\n"

    def made(self, action):
        return [(args, stdin) for args, stdin in self.calls if args[:2] == ("issue", action)]


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "arvex/ARVEX")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://git.example")
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setenv("OFFICE_OWNER", "dilshan")
    monkeypatch.setenv("NTFY_TOPIC", "secret-topic")
    monkeypatch.setattr(sa, "melbourne_today", lambda: date(2026, 11, 30))
    pushes = []
    monkeypatch.setattr(sa.usage_watch, "ntfy", lambda topic, text, title="": pushes.append((topic, text, title))
                        or True)
    return pushes


def test_files_a_new_ticket_with_the_queue_labels(tmp_path, monkeypatch, env):
    fake = FakeGh([("someone", 9, "Security audit 2026-11-16"),  # look-alike from an outsider
                   ("app/github-actions", 8, "Bug: Security alert: x (code scanning #1)"),
                   ("app/github-actions", 7, "Security audit 2026-11-16 follow-up")])
    monkeypatch.setattr(sa, "gh", fake)
    assert sa.main(["file", str(clean_reports(tmp_path))]) == 0
    (args, body), = fake.made("create")
    assert args[args.index("--title") + 1] == "Security audit 2026-11-30"
    assert [args[i + 1] for i, a in enumerate(args) if a == "--label"] == ["feature", "office-queue"]
    assert "--body-file" in args and "https://git.example/arvex/ARVEX/actions/runs/42" in body
    assert not fake.made("comment") and env == []  # nothing must-fix: no push


def test_an_open_audit_ticket_gets_a_comment_not_a_second_ticket(tmp_path, monkeypatch, env):
    fake = FakeGh([("dilshan", 1400, "Security audit 2026-11-02"), ("app/github-actions", 1450,
                                                                    "Security audit 2026-11-16")])
    monkeypatch.setattr(sa, "gh", fake)
    clean_reports(tmp_path)
    write(tmp_path, "gitleaks.json", [leak()])
    assert sa.main(["file", str(tmp_path)]) == 0
    assert not fake.made("create")
    (args, comment), = fake.made("comment")
    assert args[2] == "1400" and comment.startswith("### Security audit 2026-11-30: new results")
    assert "**MUST-FIX:**" in comment and FAKE_KEY not in comment
    assert "`dilshans-requests/security/2026-11-30-security-audit.md`, and file one ticket per must-fix" in comment
    assert env == [("secret-topic", "Security audit 2026-11-30: MUST-FIX\nhttps://x/issues/1400",
                    "ARVEX security audit")]


def test_must_fix_sends_one_push_with_only_the_title_and_link(tmp_path, monkeypatch, env, capsys):
    fake = FakeGh()
    monkeypatch.setattr(sa, "gh", fake)
    clean_reports(tmp_path)
    write(tmp_path, "gitleaks.json", [leak()])
    assert sa.main(["file", str(tmp_path)]) == 0
    assert env == [("secret-topic", "Security audit 2026-11-30: MUST-FIX\nhttps://x/arvex/ARVEX/issues/1500",
                    "ARVEX security audit")]
    out = capsys.readouterr()
    assert FAKE_KEY not in out.out + out.err and "secret-topic" not in out.out + out.err


def test_a_failed_push_is_reported_and_does_not_stop_the_run(tmp_path, monkeypatch, env, capsys):
    monkeypatch.setattr(sa, "gh", FakeGh())
    monkeypatch.setattr(sa.usage_watch, "ntfy", lambda topic, text, title="": False)
    clean_reports(tmp_path)
    write(tmp_path, "gitleaks.json", [leak()])
    assert sa.main(["file", str(tmp_path)]) == 0
    assert "Must-fix: no push sent" in capsys.readouterr().out


def test_dry_run_files_and_pushes_nothing(tmp_path, monkeypatch, env, capsys):
    fake = FakeGh()
    monkeypatch.setattr(sa, "gh", fake)
    clean_reports(tmp_path)
    write(tmp_path, "gitleaks.json", [leak()])
    assert sa.main(["file", str(tmp_path), "--dry-run"]) == 0
    assert fake.calls == [] and env == []
    out = capsys.readouterr().out
    assert "would file or comment on 'Security audit 2026-11-30', and push (must-fix)" in out
    assert FAKE_KEY not in out


def test_a_failed_scan_still_files_the_ticket_and_turns_the_run_red(tmp_path, monkeypatch, env):
    fake = FakeGh()
    monkeypatch.setattr(sa, "gh", fake)
    assert sa.main(["file", str(tmp_path / "no-artifact")]) == 1
    (_, body), = fake.made("create")
    assert body.count("error, the scan did not finish") == 8


# ---------------------------------------------------------------- the workflow


def job(name: str) -> str:
    """One job's text, without comment lines."""
    text = WORKFLOW.read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
    text = "".join(line for line in text.splitlines(keepends=True) if not line.lstrip().startswith("#"))
    return re.search(rf"^  {name}:\n((?:(?!  [a-z]).*\n?)*)", text, re.M).group(1)


def test_scanner_versions_match_security_yml():
    ours, theirs = WORKFLOW.read_text(encoding="utf-8"), SECURITY.read_text(encoding="utf-8")
    for pattern in (r"GITLEAKS_VERSION: (\S+)", r"GITLEAKS_SHA256: (\S+)", r"pip-audit==(\S+)", r"bandit==(\S+)"):
        assert re.findall(pattern, ours) == re.findall(pattern, theirs) != [], pattern
    assert "--skip B310" in ours and "-ll" in ours


def test_least_privilege_and_no_secret_in_the_scan():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert re.search(r"^permissions:\n  contents: read\n", text, re.M)
    for name in ("gate", "scan"):
        assert "    permissions: { contents: read }\n" in job(name), name
        assert "secrets." not in job(name) and "GH_TOKEN" not in job(name), name
    assert "    permissions: { contents: read, issues: write }\n" in job("file")
    code = "".join(line for line in text.splitlines(keepends=True) if not line.lstrip().startswith("#"))
    assert code.count("secrets.") == 1 and "NTFY_TOPIC: ${{ secrets.NTFY_TOPIC }}" in job("file")
    assert "echo" not in job("file")  # the topic is never echoed
    assert "persist-credentials: false" in job("scan")
    for uses in re.findall(r"uses: (\S+)", text):
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", uses), uses


def test_gitleaks_scans_every_branch_redacted_and_quietly():
    scan = job("scan")
    assert "--redact" in scan and "--log-opts=--all" in scan and "--verbose" not in scan
    assert 'keep = ("RuleID", "File", "StartLine", "Commit")' in scan


def test_one_failing_scan_never_stops_the_next():
    steps = re.split(r"\n      - ", job("scan"))[5:]  # after the Gitea stand-in (2), checkout and setup-python
    assert len(steps) == 8
    for step in steps:
        assert "if: ${{ !cancelled() }}" in step, step.splitlines()[0]
    file = job("file")
    assert "if: always() && needs.gate.outputs.run == 'true'" in file
    assert "if: ${{ !cancelled() }}" in file.split("File the audit ticket", 1)[1]

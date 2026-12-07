"""The security-alert ticket filer: one ticket per alert, worst first, never a secret's value."""

from scripts import security_alerts as sa

CODE = {
    "number": 3,
    "html_url": "https://github.com/o/r/security/code-scanning/3",
    "rule": {"id": "js/request-forgery", "description": "Server-side request forgery",
             "security_severity_level": "critical"},
    "tool": {"name": "CodeQL"},
    "most_recent_instance": {"location": {"path": "web/app.js", "start_line": 610},
                             "message": {"text": "URL from a message"}},
}
SECRET = {"number": 1, "secret_type_display_name": "GitHub Personal Access Token", "secret": "ghp_NEVERSHOWN",
          "validity": "active"}


def test_code_ticket_names_the_alert_and_place():
    title, body = sa.code_ticket(CODE, "o/r")
    assert title == "Bug: Security alert: Server-side request forgery in web/app.js:610 (code scanning #3)"
    assert "critical" in body and "security-reviewer" in body and CODE["html_url"] in body


def test_secret_ticket_never_holds_the_secret():
    title, body = sa.secret_ticket(SECRET, "o/r")
    assert "(secret scanning #1)" in title
    assert "ghp_NEVERSHOWN" not in title + body
    assert "rotate" in body and "active" not in body  # a public ticket never says a key still works


def test_only_alerts_without_a_ticket_are_filed():
    tickets = [("code scanning #3", "a", ""), ("code scanning #30", "b", "")]
    titles = ["Bug: Security alert: SSRF in web/app.js:610 (code scanning #3)"]
    assert [t[0] for t in sa.missing(tickets, titles)] == ["code scanning #30"]


def test_worst_alerts_come_first():
    low = {**CODE, "number": 9, "rule": {"severity": "warning"}}
    high = {**CODE, "number": 8, "rule": {"security_severity_level": "high"}}
    assert [a["number"] for a in sa.by_severity([low, high, CODE])] == [3, 8, 9]

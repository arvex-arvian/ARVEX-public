"""Area label suggestions for new tickets (#2192), the second local brain job: rules first, a fake local model, no
network, and suggestions only (nothing labels a ticket)."""

import json

from scripts import office_label_suggest as ls
from scripts import office_local_brain as olb


def fake(text):
    calls = []

    def ask(system, prompt, check):
        calls.append(prompt)
        if text is None:
            return olb.Answer(None, "local brain unreachable (URLError)")
        return olb.Answer(text, "ok") if check(text) else olb.Answer(None, "answer failed the format check")

    return ask, calls


def test_paths_and_keywords_are_sorted_without_any_model():
    assert ls.rules("Auto-edit: zoom cuts", "Change arvex/youtube/rawedit_commands.py") == ["area: youtube"]
    assert ls.rules("Desk bounce with the lights", "") == ["area: lights", "area: desk"]
    assert ls.rules("Runner goes red", "The office runner on PRIVATE")[0] == "area: office"
    assert ls.rules("Something odd", "nothing to go on here") == []


def test_keywords_are_whole_words_and_far_behind_areas_are_dropped():
    assert ls.rules("Fix the deskop typo", "") == []  # not "desk"
    assert ls.rules("Lights flicker", "Lights flicker on wake. See the docs.") == ["area: lights"]
    assert len(ls.rules("voice face lights desk youtube", "")) == ls.MAX_AREAS


def test_rules_need_no_switch_and_are_logged_as_saved(tmp_path):
    log = tmp_path / "local-brain.jsonl"
    ask, calls = fake("LABELS: area: face")
    assert ls.suggest("Face glitches", "", None, ask, log) == "LABELS: area: face"
    assert calls == []
    row = json.loads(log.read_text(encoding="utf-8"))
    assert row["kind"] == "label-suggest" and row["ran"] == "rules" and row["saved_tokens"] == 2500


def test_a_named_path_counts_for_its_longest_prefix_only():
    assert ls.rules("Pairing fails", "See web/phone/pair.js") == ["area: phone"]  # not face as well
    assert ls.rules("Fix a typo", "In docs/office/local-brain.md") == ["area: office"]  # not docs as well
    assert ls.rules("Fix a typo", "In `docs\\guide.md`") == ["area: docs"]
    assert ls.rules("Glow", "(./web/face.js)") == ["area: face"]
    assert ls.rules("Odd", "see myweb/x.js") == []  # a prefix only at the start of a path


def test_a_log_it_cannot_write_still_prints_the_answer(tmp_path, capsys):
    ask, _ = fake(None)
    assert ls.suggest("Face glitches", "", None, ask, tmp_path) == "LABELS: area: face"  # a folder, not a file
    assert "can't write the log" in capsys.readouterr().err


def test_the_local_brain_only_when_switched_on(tmp_path):
    log = tmp_path / "local-brain.jsonl"
    ask, calls = fake("LABELS: area: voice")
    assert "Claude should sort it" in ls.suggest("Something odd", "hmm", None, ask, log)
    assert calls == [] and json.loads(log.read_text(encoding="utf-8"))["why"] == "local brain off"
    assert ls.suggest("Something odd", "hmm", "on", ask, log) == "LABELS: area: voice"
    assert len(calls) == 1 and "Something odd" in calls[0]


def test_a_local_answer_naming_an_unknown_label_is_never_used(tmp_path):
    log = tmp_path / "local-brain.jsonl"
    for bad in ("LABELS: area: rockets", "LABELS: priority: high", "area: voice", "LABELS: area: voice\nand more",
                "LABELS: area: voice, area: face, area: desk, area: docs"):
        ask, _ = fake(bad)
        assert "Claude should sort it" in ls.suggest("Something odd", "hmm", "on", ask, log)
    ask, _ = fake(None)
    assert "Claude should sort it" in ls.suggest("Something odd", "hmm", "on", ask, log)
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert all(r["ran"] == "claude" and r["saved_tokens"] == 0 for r in rows)


def test_parse_keeps_known_areas_once():
    assert ls.parse("LABELS: Area: Voice, area: voice, area: face") == ["area: voice", "area: face"]


def test_suggestions_only_nothing_labels_a_ticket():
    source = (ls.__file__ and open(ls.__file__, encoding="utf-8").read())
    for never in ("gh issue", "add-label", "subprocess", "urllib", "requests"):
        assert never not in source
    assert "label-suggest" in olb.LOCAL_KINDS and "label-suggest" not in olb.NEVER_LOCAL


def test_main_reads_a_ticket_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OFFICE_LOCAL_BRAIN_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.delenv("OFFICE_LOCAL_BRAIN", raising=False)
    ticket = tmp_path / "t.json"
    ticket.write_text(json.dumps({"title": "Phone pairing fails", "body": "On Android"}), encoding="utf-8")
    assert ls.main([str(ticket)]) == 0
    assert capsys.readouterr().out.strip() == "LABELS: area: phone"
    assert ls.main(["--usage", str(tmp_path / "log.jsonl")]) == 0
    assert '"rules": 1' in capsys.readouterr().out


def test_main_writes_no_log_unless_one_is_set(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("OFFICE_LOCAL_BRAIN_LOG", raising=False)
    monkeypatch.chdir(tmp_path)
    ticket = tmp_path / "t.json"
    ticket.write_text(json.dumps({"title": "Phone pairing fails"}), encoding="utf-8")
    assert ls.main([str(ticket)]) == 0
    assert capsys.readouterr().out.strip() == "LABELS: area: phone"
    assert [p.name for p in tmp_path.iterdir()] == ["t.json"]


def test_main_rejects_a_ticket_file_it_cannot_use(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("OFFICE_LOCAL_BRAIN_LOG", raising=False)
    bad = tmp_path / "t.json"
    for content, why in (("[]", "must hold one"), ('"title"', "must hold one"), ("{broken", "not a JSON ticket"),
                         (b"\xff\xfe{}", "not a JSON ticket")):
        bad.write_bytes(content if isinstance(content, bytes) else content.encode())
        assert ls.main([str(bad)]) == 2
        out = capsys.readouterr()
        assert out.out == "" and why in out.err and "Traceback" not in out.err
    assert ls.main([str(tmp_path / "missing.json")]) == 2
    assert "can't read" in capsys.readouterr().err

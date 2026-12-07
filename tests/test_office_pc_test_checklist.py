"""#2279: the test checklist's pure part (grouping, lines, ticks read back, when to publish). No Gitea, no files."""

import importlib.util
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(HERE))


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


build = load("test_checklist_build")
NOW = build.when("2026-12-02T10:00:00Z")
DAY = build.DAY


def pr(n, minute, body="", title=None):
    return {"number": n, "title": title or f"PR {n}", "body": body, "merged": True,
            "merged_at": f"2026-12-01T10:{minute:02d}:00Z", "updated_at": f"2026-12-01T10:{minute:02d}:00Z"}


def test_merged_prs_are_grouped_by_their_ticket_and_a_ticketless_pr_gets_its_own_line():
    feats, cutoff, rest = build.group([pr(11, 5, "Part of #7"), pr(10, 1, "Closes #7"), pr(12, 3, "no ticket")])
    assert [(f.key, f.prs) for f in feats] == [("f:#7", [10, 11]), ("pr:#12", [12])]
    assert feats[0].tickets == [7] and feats[1].tickets == []
    assert cutoff == build.when("2026-12-01T10:05:00Z") and rest == 0


def test_over_the_line_cap_the_rest_rolls_into_the_next_checklist(monkeypatch):
    monkeypatch.setattr(build, "MAX_LINES", 2)
    feats, cutoff, rest = build.group([pr(1, 1, "Closes #1"), pr(2, 2, "Closes #2"), pr(3, 3, "Part of #1"),
                                       pr(4, 4, "Closes #4"), pr(5, 5, "Closes #5")])
    assert [f.key for f in feats] == ["f:#1", "f:#2"] and rest == 2
    assert cutoff == build.when("2026-12-01T10:03:00Z")  # #4 and #5, merged after it, come next time


def test_a_pr_left_over_in_the_same_second_as_the_cutoff_is_not_lost(monkeypatch):
    monkeypatch.setattr(build, "MAX_LINES", 1)
    _, cutoff, rest = build.group([pr(1, 1, "Closes #1"), pr(2, 1, "Closes #2")])
    assert rest == 1 and cutoff < build.when("2026-12-01T10:01:00Z")  # read again as "merged after the cutoff"


def test_nothing_merged_is_nothing_to_list():
    assert build.group([]) == ([], None, 0)


def test_a_line_renders_and_parses_back_by_its_marker():
    feat = build.fill(build.Feature("f:#7", prs=[10, 11], title="Wake word"),
                      "Say 'ARVEX' across the room, expected: the face turns to listening", "area: **face**")
    body = build.render([feat, build.fill(build.Feature("pr:#12", prs=[12], title="Docs"), None)], "1 Dec")
    assert "- [ ] **Wake word**: try: Say 'ARVEX' across the room · where: face · expect: the face turns to " \
           "listening <!-- f:#7 prs:#10,#11 -->" in body
    assert "expect: it does what #12 says" in body and "comment `confirmed`" in body.lower()
    assert build.parse(body) == {"f:#7": False, "pr:#12": False}
    ticked = body.replace("- [ ] **Wake", "- [x] **Wake")
    assert build.parse(ticked) == {"f:#7": True, "pr:#12": False}


def test_text_from_a_pr_cannot_pose_as_a_marker_or_a_second_line():
    feat = build.fill(build.Feature("pr:#5", prs=[5], title="x <!-- f:#1 prs: -->\n- [x] y <!-- f:#2 prs: -->"), None)
    body = build.render([feat], "1 Dec")
    assert build.parse(body) == {"pr:#5": False}


def test_qa_manual_checklist_then_changelog_bullet():
    qa = ["### code-reviewer\nManual checklist:\n- nope", "### qa-tester\n\n**Manual checklist (owner)**\n\n"
          "1. [ ] Unplug the mic, expected: ARVEX says it lost the mic"]
    assert build.qa_step(qa) == "Unplug the mic, expected: ARVEX says it lost the mic"
    assert build.qa_step(["### qa-tester\nAll PASS."]) is None
    frag = "## README\n- **Lights:** x\n\n## Added\n- **Party mode.** Say **\"party\"** and the lights dance."
    assert build.changelog_step(frag) == 'Party mode. Say "party" and the lights dance.'
    assert build.split_expect("Unplug the mic, expected: ARVEX says so") == ("Unplug the mic", "ARVEX says so")
    assert build.split_expect("Just try it") == ("Just try it", "")


@pytest.mark.parametrize("body,where", [("area: **phone**", "phone"), ("x\narea: **HQ dashboard**", "HQ"),
                                        ("area: **voice**", "PC"), ("", "PC"), ("- area: **web face**", "face")])
def test_where_comes_from_the_tickets_area_line(body, where):
    assert build.where(body) == where


def test_publish_rule():
    assert build.due(NOW, None, 3, None) is True  # the first one at once
    assert build.due(NOW, None, 0, None) is False  # nothing merged
    assert build.due(NOW, None, 3, 900) is False  # one still open: merges wait for the next
    assert build.due(NOW, NOW - DAY + 60, 3, None) is False  # never twice a day
    assert build.due(NOW, NOW - DAY, 3, None) is True
    assert build.due(NOW, NOW - DAY + 60, 3, None, main_done=True) is False  # AFTER_MAIN equals EVERY today


def test_a_closed_epic_can_bring_it_sooner_once_after_main_is_shorter(monkeypatch):
    monkeypatch.setattr(build, "AFTER_MAIN", 12 * 3600)
    assert build.due(NOW, NOW - 13 * 3600, 3, None, main_done=True) is True
    assert build.due(NOW, NOW - 13 * 3600, 3, None, main_done=False) is False


def test_a_ticket_only_named_part_of_stays_open_and_one_closing_pr_is_enough():
    feats, _, _ = build.group([pr(10, 1, "Part of #7"), pr(11, 2, "Part of #7\n\nCloses #9"),
                               pr(12, 3, "Part of #8"), pr(13, 4, "Fixes #8")])
    assert [(f.key, f.prs, f.tickets, f.closes) for f in feats] == [("p:#7", [10, 11], [7], False),
                                                                     ("f:#8", [12, 13], [8], True)]
    body = build.render([build.fill(f, None) for f in feats], "1 Dec")
    assert build.parse(body) == {"p:#7": False, "f:#8": False}


def test_a_nested_comment_opener_in_pr_text_is_removed_too():
    assert "<!--" not in build.clean("a <!<!---- b") and "-->" not in build.clean("a --->> b")


def test_the_cutoff_is_hidden_in_the_body_and_read_back():
    body = build.render([build.fill(build.Feature("pr:#5", prs=[5], title="x"), None)], "1 Dec", 2, NOW - 0.001)
    assert build.next_since(body) == pytest.approx(NOW - 0.001) and build.parse(body) == {"pr:#5": False}
    assert build.next_since("no marker") is None

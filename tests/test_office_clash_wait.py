"""#1934: the manager never starts two jobs on the same files at once, and a follow-up waits for its first part.

Fake ticket and PR lists only: no gh, no network."""

from scripts.office_manager import (
    FAILED,
    IN_PROGRESS,
    QUEUE,
    Ticket,
    clash_waits,
    named_hotspots,
    named_paths,
    waits_with_files,
)
from tests.test_office_manager import NOW, OWNER, gh_issue, manager_dry_run, plan, started


def ticket(number, body, labels=()):
    return Ticket(number, f"Ticket {number}", f"area: **t{number}**.\n{body}", OWNER, set(labels), "Phase 2",
                  NOW, NOW)


def pr(number, *files, body=""):
    return {"number": number, "body": body, "files": [{"path": f} for f in files]}


def test_a_ticket_naming_a_file_an_open_pr_changes_waits():
    t = ticket(1940, "Add the hold to `scripts/office/plan.py` and its tests.")
    assert clash_waits([t], [pr(1938, "scripts/office/plan.py", body="Closes #1900")]) == {
        1940: "#1940 waits: scripts/office/plan.py is in open PR #1938"}


def test_no_overlap_no_wait():
    t = ticket(1940, "Change scripts/office/plan.py.")
    assert clash_waits([t], [pr(1938, "scripts/office/slots.py", "arvex/main.py")]) == {}


def test_a_ticket_that_names_no_files_is_never_held_and_starts():
    t = ticket(1941, "Make the face calmer when the internet is down.")
    prs = [pr(1938, "web/face.js", "arvex/assistant.py", "README.md")]
    waits = clash_waits([t], prs)
    assert waits == {}
    assert started(plan([t], waits=waits)) == [1941]


def test_a_hotspot_named_by_its_file_name_waits_while_an_open_pr_changes_it():
    t = ticket(1942, "Add one branch to assistant.py for the timer.")
    assert clash_waits([t], [pr(1938, "arvex/assistant.py")]) == {
        1942: "#1942 waits: arvex/assistant.py is in open PR #1938"}
    assert clash_waits([t], [pr(1938, "arvex/brain/core.py")]) == {}


def test_a_shared_hotspot_name_needs_its_path():
    # Two hotspots are called README.md, so the bare name means the root one only, never a README in a folder.
    assert named_hotspots("Update docs/voice-commands.d/README.md") == set()
    assert named_hotspots("Add a line to dilshans-requests/README.md") == {"dilshans-requests/README.md"}
    assert named_hotspots("Fix the link in README.md") == {"README.md"}
    t = ticket(1943, "Add today's report line to dilshans-requests/README.md")
    assert clash_waits([t], [pr(1939, "dilshans-requests/README.md")]) == {
        1943: "#1943 waits: dilshans-requests/README.md is in open PR #1939"}


def test_paths_are_read_from_plain_text_backticks_and_windows_slashes():
    text = "Edit `scripts/foo.py`, ./web/face.js and scripts\\office\\plan.py. See https://example.org/a or arvex/"
    assert named_paths(text) == {"scripts/foo.py", "web/face.js", "scripts/office/plan.py"}


def test_a_follow_up_waits_while_its_first_part_is_in_an_open_pr():
    part_of = ticket(1929, "Part of #1903: the second slice.")
    depends = ticket(1930, "**Depends on:** #1918")
    prs = [pr(1920, body="Part of #1903"), pr(1925, body="Closes #1918")]
    assert clash_waits([part_of, depends], prs) == {
        1929: "#1929 waits: its first part #1903 is in open PR #1920",
        1930: "#1930 waits: its first part #1918 is in open PR #1925"}


def test_a_follow_up_starts_once_its_first_part_merged():
    t = ticket(1929, "Part of #1903: the second slice.")
    assert clash_waits([t], []) == {}  # PR #1920 merged: no open PR links #1903 any more
    assert started(plan([t], waits=clash_waits([t], []))) == [1929]


def test_a_tickets_own_pr_never_holds_it():
    t = ticket(1944, "Part of #1903. Change scripts/office/plan.py.")
    assert clash_waits([t], [pr(1950, "scripts/office/plan.py", body="Part of #1944")]) == {}


def test_a_held_ticket_is_skipped_not_failed_and_the_next_one_starts():
    held, free = ticket(1940, "Edit scripts/office/plan.py", labels={QUEUE}), ticket(1941, "Edit web/face.js")
    waits = clash_waits([held, free], [pr(1938, "scripts/office/plan.py")])
    p = plan([held, free], waits=waits)
    assert started(p) == [1941] and p.retry == set() and p.ready == 1
    assert "#1940 waits: scripts/office/plan.py is in open PR #1938" in p.notes
    assert held.labels == {QUEUE} and FAILED not in held.labels


def test_two_tickets_naming_the_same_file_never_start_in_the_same_round():
    first, second = ticket(1940, "Edit scripts/office/plan.py"), ticket(1941, "Also edit `scripts/office/plan.py`")
    other = ticket(1942, "Edit web/face.js")
    p = plan([first, second, other], waits=clash_waits([first, second, other], []))
    assert started(p) == [1940, 1942]
    assert "#1941 waits: it names a file that #1940, in progress, also names" in p.notes
    assert second.labels == set() and p.retry == set()


def test_a_ticket_waits_while_a_ticket_still_building_names_the_same_hotspot():
    building = ticket(1939, "Add a branch to assistant.py", labels={IN_PROGRESS})
    t = ticket(1940, "Change arvex/assistant.py")
    p = plan([building, t], running={1939})
    assert started(p) == []
    assert p.notes.count("#1940 waits: it names a file that #1939, in progress, also names") == 1
    assert started(plan([ticket(1940, "Change arvex/assistant.py")])) == [1940]


def test_a_failed_or_odd_files_read_skips_only_the_file_check():
    file_t, follow = ticket(1940, "Edit scripts/office/plan.py"), ticket(1929, "Part of #1903")
    prs = [{"number": 1938, "body": "Part of #1903"}]
    for answer in (None, {"message": "Not Found"}, [{"files": []}, "x", {"number": 1938, "files": "odd"}]):
        assert waits_with_files(answer, [file_t, follow], prs) == {
            1929: "#1929 waits: its first part #1903 is in open PR #1938"}


def test_files_are_matched_to_the_open_prs():
    t = ticket(1940, "Edit scripts/office/plan.py")
    prs = [{"number": 1938, "body": ""}]
    assert waits_with_files([pr(1938, "scripts/office/plan.py")], [t], prs) == {
        1940: "#1940 waits: scripts/office/plan.py is in open PR #1938"}


def test_the_manager_run_holds_the_clashing_ticket_and_logs_why(monkeypatch, capsys):
    clashing = {**gh_issue(1940), "body": "area: **a**. Edit scripts/office/plan.py"}
    open_prs = [{"number": 1938, "body": "Closes #1", "labels": [], "headRefName": "office/issue-1",
                 "files": [{"path": "scripts/office/plan.py"}]}]
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[clashing, gh_issue(2, area="b")], open_prs=open_prs)
    assert "#1940 waits: scripts/office/plan.py is in open PR #1938" in out
    assert "Start: #2" in out and "Start: #1940" not in out


def test_the_manager_run_still_starts_tickets_when_the_files_read_fails(monkeypatch, capsys):
    errors = []
    clashing = {**gh_issue(1940), "body": "area: **a**. Edit scripts/office/plan.py"}
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[clashing], errors=errors,
                             fail=lambda args: "number,files" in args)
    assert "Start: #1940" in out
    assert "Could not read the open PRs' files" in errors[0]

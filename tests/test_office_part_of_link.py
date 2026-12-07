"""#2199: an open PR that says "Part of #N" (the fallback body, #2098) or sits on office/issue-N links to #N for the
manager, as "Closes #N" does; a merged "Part of" PR still never closes the ticket."""

from scripts.office_manager import IN_REVIEW, finished, open_pr_links, orphans_to_release

from .test_office_manager import NOW, closed_pr, ticket


def test_part_of_and_the_office_branch_link_an_open_pr():
    prs = [{"number": 1, "body": "Closes #10"}, {"number": 2, "body": "Part of #11", "headRefName": "feature/x"},
           {"number": 3, "body": "**Part of:** #12", "headRefName": "main"},
           {"number": 4, "body": "", "headRefName": "office/issue-13"},
           {"number": 5, "body": "", "headRefName": "office/issue-14-web"},
           {"number": 6, "body": "the counterpart of #15 is apart of #16", "headRefName": "office/issue-x"}]
    assert open_pr_links(prs) == {10, 11, 12, 13, 14}


def test_an_in_review_ticket_with_an_open_part_of_pr_is_not_released():
    t = ticket(7, labels=(IN_REVIEW,))
    old = closed_pr(70, "Closes #7")  # an older PR closed unmerged over an hour ago
    assert orphans_to_release([t], open_prs=[], closed_prs=[old], merged_prs=[], now=NOW) == [t]
    for open_pr in ({"number": 71, "body": "Part of #7"}, {"number": 71, "body": "", "headRefName": "office/issue-7"}):
        assert orphans_to_release([t], open_prs=[open_pr], closed_prs=[old], merged_prs=[], now=NOW) == []


def test_a_merged_part_of_pr_does_not_close_its_ticket():
    t = ticket(8)
    assert finished([t], ["Part of #8"]) == [] and finished([t], ["Closes #8"]) == [t]

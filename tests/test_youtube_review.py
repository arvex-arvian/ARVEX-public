"""The Short approve step (#845): auto checks, Dilshan's answers, and the approval that a later change undoes."""

import json
import os

import pytest

from arvex.skills import Heard, SkillContext
from arvex.skills.youtube_review import (
    SAID_APPROVED,
    SAID_KEPT,
    SAID_NO_CREDITS,
    SAID_PICK_CHANGED,
    SAID_PICK_FIRST,
    SAID_REMAKE,
    SAID_REMAKE_CUT,
    ReviewSession,
    YoutubeReviewSkill,
    card_items,
    credits_line,
)
from arvex.youtube.plan import ShortFolder
from arvex.youtube.review import Review, approved_shorts, check_licensed_media, check_not_repetitive, fingerprint
from arvex.youtube.words import script_words

SOURCED = [{"claim": "Win+V opens clipboard history", "url": "https://support.microsoft.com/x"}]
CREDIT = {"line": 2, "source": "pexels", "author": "Bo", "author_url": "", "licence": "Pexels License",
          "licence_url": "https://www.pexels.com/license/", "link": "https://www.pexels.com/video/5/", "id": 5}


def options_for(hook, title="clipboard history"):
    return {"A": {"hook": hook, "title": title},
            "B": {"hook": "Your clipboard remembers more", "title": "Clipboard history"},
            "C": {"hook": "Stop copying one thing", "title": "One shortcut, ten copies"}}


def make_short(root, name, hook="Copy ten things at once", topic="clipboard history", facts=SOURCED,
               kinds=("title", "stock"), credit=True, choice="A"):
    """A Short with options A to C and `choice` picked (None: not picked yet; "old": no options at all)."""
    path = root / name
    (path / "visuals").mkdir(parents=True)
    (path / "script.md").write_text("# Short\n", encoding="utf-8")
    script = {"topic": topic, "hook": hook, "facts": facts}
    if choice != "old":
        script["options"] = options_for(hook, topic)
        script["title"] = None
    if choice in ("A", "B", "C"):
        script["hook"], script["title"] = script["options"][choice]["hook"], script["options"][choice]["title"]
        (path / "review.json").write_text(json.dumps({"status": "draft", "choice": choice}), encoding="utf-8")
    (path / "script.json").write_text(json.dumps(script), encoding="utf-8")
    for n, kind in enumerate(kinds, 1):
        (path / "visuals" / f"line-{n}-{kind}.mp4").write_bytes(b"clip")
    (path / "credits.json").write_text(json.dumps([CREDIT] if credit else []), encoding="utf-8")
    return ShortFolder(path)


def voice_short(folder):
    """A `words.json` that speaks the script as it is now, as the voiceover step writes it."""
    script = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    lines = [script.get("hook"), *(script.get("point") or []), script.get("end_line")]
    words = [w for line in lines if isinstance(line, str) for w in script_words(line)]
    (folder.path / "words.json").write_text(json.dumps(
        {"version": 1, "words": [{"word": w, "start": i * 0.3, "end": i * 0.3 + 0.3} for i, w in enumerate(words)]}),
        encoding="utf-8")


class FakeIO:
    def __init__(self, *answers):
        self.heard = [Heard(a) for a in answers]
        self.said: list[str] = []

    async def say(self, line):
        self.said.append(line)
        return True

    async def listen(self, timeout):
        return self.heard.pop(0) if self.heard else Heard()

    async def show(self, card):
        pass


class FakeHub:
    def __init__(self):
        self.lists = []

    async def send_list(self, name, items, changed=None, **kw):
        self.lists.append((name, items))


def test_a_clean_short_passes_the_auto_checks_and_waits_for_dilshan(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-clipboard")
    results = {r.item_id: r.passed for r in Review(folder).results()}
    assert results == {"real_value": None, "not_repetitive": True, "licensed_media": True, "facts_sourced": True,
                       "content_rules": True, "synthetic_label": None,
                       "honest_title_thumbnail": None}  # no screen clip: no privacy question


def test_a_screen_clip_adds_the_privacy_question(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a", kinds=("screen", "stock"))
    assert "no_private_info" in [i.id for i in Review(folder).owner_items()]


def test_the_same_hook_or_topic_as_an_earlier_short_is_repetitive(tmp_path):
    make_short(tmp_path, "2026-10-20-old", hook="Copy ten things at once!", topic="something else")
    folder = make_short(tmp_path, "2026-10-28-new", topic="new topic")
    assert check_not_repetitive(folder).passed is False
    make_short(tmp_path, "2026-10-21-other", hook="A totally new line", topic="Clipboard history")
    other = make_short(tmp_path, "2026-10-29-x", hook="Nothing in common here", topic="clipboard history")
    assert check_not_repetitive(other).passed is False
    newest = make_short(tmp_path, "2026-10-30-y", hook="Rename forty files in one go", topic="bulk rename")
    assert check_not_repetitive(newest).passed is True


def test_a_stock_clip_without_a_credit_or_no_clips_at_all_fails(tmp_path):
    assert check_licensed_media(make_short(tmp_path, "2026-10-28-a", credit=False)).passed is False
    assert check_licensed_media(make_short(tmp_path, "2026-10-28-b", kinds=())).passed is False
    assert check_licensed_media(make_short(tmp_path, "2026-10-28-c", kinds=("title", "face"), credit=False)).passed


def test_approval_needs_every_answer_and_is_undone_by_a_change(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a")
    review = Review(folder)
    before_file = (folder.path / "review.json").read_text()
    assert review.approve() is False and (folder.path / "review.json").read_text() == before_file
    for owner in review.owner_items():
        review.answer(owner.id, True)
    assert review.approve() is True and Review(folder).approved()
    assert approved_shorts(tmp_path) == [folder]
    before = fingerprint(folder)
    clip = folder.clip(2, "stock")
    clip.write_bytes(b"a different clip")
    os.utime(clip, ns=(1, 1))
    assert fingerprint(folder) != before and not Review(folder).approved() and approved_shorts(tmp_path) == []


async def test_the_session_asks_each_question_then_approves(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a")
    hub = FakeHub()
    io = FakeIO("yes", "yes", "yes", "yes, go ahead")
    assert await ReviewSession(tmp_path, hub).run(io) == SAID_APPROVED
    assert io.said[1:4] == [i.question for i in Review(folder).owner_items()]
    assert Review(folder).approved()
    assert hub.lists[-1][0] == "Short review" and all(row["done"] for row in hub.lists[-1][1])


@pytest.mark.parametrize("answers", [("yes", "no"), ("yes",), ("yes", "yes", "yes", "open chrome")])
async def test_a_no_silence_or_new_request_keeps_a_draft(tmp_path, answers):
    folder = make_short(tmp_path, "2026-10-28-a")
    assert await ReviewSession(tmp_path, FakeHub()).run(FakeIO(*answers)) == SAID_KEPT
    assert not Review(folder).approved()


async def test_a_failed_auto_check_is_said_and_nothing_is_asked(tmp_path):
    make_short(tmp_path, "2026-10-28-a", facts=[{"claim": "x", "url": None}])
    io = FakeIO("yes")
    reply = await ReviewSession(tmp_path, FakeHub()).run(io)
    assert "1 fact without a source." in reply and io.said == []


def test_the_card_shows_why_a_row_is_not_ticked(tmp_path):
    folder = make_short(tmp_path, "2026-10-28-a", credit=False)
    rows = card_items(Review(folder).results())
    assert rows[0] == {"text": "Does it teach one thing a viewer can use today? (waiting)", "done": False}
    assert any("No licence for line 2" in r["text"] for r in rows)


def test_credits_are_read_out(tmp_path):
    assert credits_line(make_short(tmp_path, "2026-10-28-a")) == \
        "1 stock clip from Pexels, by Bo. The links are in credits.md."
    assert credits_line(make_short(tmp_path, "2026-10-28-b", credit=False)) == SAID_NO_CREDITS


async def test_the_skill_matches_strictly_and_reports_status(tmp_path):
    skill = YoutubeReviewSkill()
    assert skill.setup(SkillContext())
    skill.root = tmp_path
    assert skill.match("ARVEX, read me the credits") == "credits"
    assert skill.match("is the Short approved?") == "status"
    assert skill.match("review the quarterly report") is None
    assert skill.session(SkillContext(), "Review the Short, please") is not None
    assert skill.session(SkillContext(), "review my code") is None
    assert await skill.run(SkillContext(), "status") == "I can't find a Short with a script yet."
    make_short(tmp_path, "2026-10-28-a")
    assert (await skill.run(SkillContext(), "status")).startswith("Not yet.")


@pytest.mark.parametrize("choice", [None, "old"])
async def test_no_pick_means_no_review(tmp_path, choice):
    folder = make_short(tmp_path, "2026-10-28-a", choice=choice)
    io = FakeIO("yes", "yes", "yes", "yes")
    assert await ReviewSession(tmp_path, FakeHub()).run(io) == SAID_PICK_FIRST
    assert io.said == [] and not Review(folder).approved()


async def test_a_cut_with_a_stale_video_says_edit_the_short(tmp_path):
    from arvex.youtube.preview import choose

    folder = make_short(tmp_path, "2026-10-28-a")
    voice_short(folder)
    script = json.loads((folder.path / "script.json").read_text())
    script.update(kind="cut", hook_on_screen=True, cut_from={"id": "2026-10-25-long-video"})
    (folder.path / "script.json").write_text(json.dumps(script))
    choose(folder, "B")
    io = FakeIO("yes", "yes", "yes", "yes")
    assert await ReviewSession(tmp_path, FakeHub()).run(io) == SAID_REMAKE_CUT


async def test_a_voiceover_of_another_option_means_no_review(tmp_path):
    from arvex.youtube.preview import choose

    folder = make_short(tmp_path, "2026-10-28-a")
    voice_short(folder)  # voiced with option A
    choose(folder, "B")
    io = FakeIO("yes", "yes", "yes", "yes")
    assert await ReviewSession(tmp_path, FakeHub()).run(io) == SAID_REMAKE
    assert io.said == [] and not Review(folder).approved()


async def test_a_pick_changed_during_the_review_is_not_approved(tmp_path):
    from arvex.youtube.preview import choose

    folder = make_short(tmp_path, "2026-10-28-a")

    class TapMidway(FakeIO):
        async def listen(self, timeout):
            if len(self.heard) == 1:  # the phone picks C just before the last yes
                choose(folder, "C")
            return await super().listen(timeout)

    assert await ReviewSession(tmp_path, FakeHub()).run(TapMidway("yes", "yes", "yes", "yes")) == SAID_PICK_CHANGED
    assert not Review(folder).approved() and Review(folder).choice == "C"


def test_the_review_is_confirm_tier_so_the_voice_lock_applies():
    from arvex.skills.youtube_review import ReviewSession
    from arvex.tools import Tier

    assert ReviewSession.tier is Tier.CONFIRM

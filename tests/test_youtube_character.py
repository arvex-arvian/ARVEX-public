"""The AI character's profile, script rules, line cards and post pack (#933). Pure code: no network or ffmpeg."""

import json

import pytest

from arvex.youtube import character as ch

PROFILE = ch.load_profile()
GOV = "https://www.cyber.gov.au/protect-yourself/securing-your-devices"


def draft(hook="Is your phone screen locked?", points=4, words=20, url=GOV, **over):
    point = [" ".join(f"p{i}w{j}" for j in range(words - 1)) + " today." for i in range(points)]
    data = {"topic": "Screen lock", "hook": hook, "point": point,
            "poses": ["shocked", "wave", "point", "think", "thumbs up"][:points + 1],
            "headlines": [f"headline {i}" for i in range(points + 1)],
            "facts": [{"claim": "Lock your screen", "url": url}],
            "title": "Lock your phone screen", "caption": "A locked screen keeps snoopers out.",
            "question": "How fast does your phone lock itself?"}
    data.update(over)
    return json.dumps(data)


def script(**kw):
    return ch.parse_script(draft(**kw), PROFILE)


# ---------------------------------------------------------------- the profile


def test_byte_is_the_profile_from_the_932_plan():
    p = PROFILE
    assert (p.name, p.slug, p.counter_label) == ("Byte", "byte", "THREATS BLOCKED")
    assert p.voice_named(p.voice).id == "en-AU-WilliamNeural"
    assert [v.name for v in p.voices] == ["William", "Natasha", "Mitchell", "Connor"]
    assert set(p.poses) == {"wave", "point", "think", "shocked", "thumbs up", "shield up"}
    assert p.end_line == "That's Byte's safety check. Follow for the next one."
    assert "cyber.gov.au" in p.source_domains and len(p.past_hooks) == 5


def test_the_public_profile_holds_no_handles_logins_or_numbers():
    text = ch.PROFILE.read_text(encoding="utf-8").lower()
    for private in ("@", "login", "handle", "token", "dilshan", "byte.the.owl", "askbyteowl", "http"):
        assert private not in text
    assert not any(v.id.lower() == "en-gb-ryanneural" for v in PROFILE.voices)


@pytest.mark.parametrize("change", [
    {"voices": []}, {"voice": "Ryan"}, {"counter_start": -1}, {"counter_start": "6"}, {"slug": "../x"},
    {"default_pose": "dance"}, {"source_domains": []}, {"name": ""},
])
def test_a_broken_profile_is_refused(tmp_path, change):
    raw = json.loads(ch.PROFILE.read_text(encoding="utf-8"))
    raw.update(change)
    path = tmp_path / "p.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError):
        ch.load_profile(path)


# ---------------------------------------------------------------- the script rules


def test_a_good_script_passes_and_code_adds_the_end_line_and_end_pose():
    s = script()
    assert ch.problems(s, PROFILE, PROFILE.past_hooks, ("Dilshan",)) == []
    assert s.spoken()[-1] == PROFILE.end_line and s.poses[-1] == "shield up"
    assert len(s.poses) == len(s.headlines) == len(s.spoken())
    assert 75 <= s.words() <= 125


def test_an_unknown_pose_is_the_default_pose_and_missing_ones_are_filled():
    s = script(poses=["dance"])
    assert s.poses == ["point"] * 5 + ["shield up"]


@pytest.mark.parametrize("over, problem", [
    ({"hook": "This hook is far too long to say in two seconds"}, "the hook is 11 words"),
    ({"words": 10}, "spoken words with the end line, need 75 to 125"),
    ({"words": 35}, "spoken words with the end line, need 75 to 125"),
    ({"url": None}, "fact 1 has no https link"),
    ({"url": "http://www.cyber.gov.au/x"}, "fact 1 has no https link"),
    ({"url": "https://cyber.gov.au.evil.example/x"}, "fact 1 has no https link"),
    ({"url": "https://notcyber.gov.au/x"}, "fact 1 has no https link"),
    ({"facts": []}, "no facts with a source"),
    ({"hook": "Your password is too short!"}, "repeats an earlier video's hook"),
    ({"caption": "Made with Claude in a minute."}, "'claude'"),
    ({"title": "ARVEX shows you how"}, "'arvex'"),
    ({"title": "Dilshan's tip"}, "'dilshan'"),
    ({"hook": "Check github today?"}, "'github'"),
    ({"points": 2, "words": 35}, "2 point sentences"),
    ({"title": ""}, "the title must be"),
    ({"caption": "x" * 121}, "the caption must be"),
])
def test_each_rule_is_checked(over, problem):
    found = ch.problems(script(**over), PROFILE, PROFILE.past_hooks, ("Dilshan",))
    assert any(problem in f for f in found), found


def test_a_link_or_phone_number_in_a_spoken_line_is_refused():
    s = script()
    s.point[0] = "Visit www.example.com or call 0400 123 456 now."
    assert any("link, email or phone number" in f for f in ch.problems(s, PROFILE))


def test_a_money_promise_breaks_the_shorts_content_rules():
    s = script()
    s.point[0] = "This one trick will make you rich by Friday."
    found = ch.problems(s, PROFILE, PROFILE.past_hooks, ("Dilshan",))
    assert "it has a money promise" in found and not any("rich" in f for f in found)


def test_an_at_handle_in_the_caption_breaks_the_shorts_content_rules():
    found = ch.problems(script(caption="Tips from @cyberguy every week."), PROFILE, PROFILE.past_hooks, ("Dilshan",))
    assert "it has a real account named" in found and not any("cyberguy" in f for f in found)


def test_a_source_account_from_the_style_guides_is_refused():
    s = script()
    s.point[0] = "Copy what techdaily does every morning."
    assert ch.problems(s, PROFILE, PROFILE.past_hooks, ("Dilshan",)) == []
    found = ch.problems(s, PROFILE, PROFILE.past_hooks, ("Dilshan",), ["@techdaily"])
    assert "it has a real account named" in found


def test_a_new_hook_is_fine_and_an_earlier_videos_hook_is_not():
    s = script(hook="Is your phone screen locked?")
    assert ch.problems(s, PROFILE, ["Is your phone screen locked tonight?"]) != []
    assert ch.problems(s, PROFILE, ["Got a text about a parcel?"]) == []


def test_problems_never_hold_the_scripts_text():
    s = script(hook="Secret words appear right here today?", caption="Made with Claude")
    for line in ch.problems(s, PROFILE, ["Secret words appear right here today"]):
        assert "Secret" not in line and "Made with" not in line


@pytest.mark.parametrize("reply", ["not json", "[1, 2]", json.dumps({"hook": 3, "topic": "x"}),
                                   json.dumps({"hook": "a", "topic": "b", "point": "one"})])
def test_a_reply_in_the_wrong_shape_is_a_value_error(reply):
    with pytest.raises(ValueError):
        ch.parse_script(reply, PROFILE)


def test_the_prompt_holds_the_profile_and_earlier_hooks_as_data():
    prompt = ch.system_prompt(PROFILE, [("Passphrases NAME", "Your password is too short. POSES")])
    assert "You write one short vertical video script for Byte, a cartoon host." in prompt
    assert "- Passphrases NAME: Your password is too short. POSES" in prompt  # inserted text isn't refilled
    assert "shield up" in prompt and "scamwatch.gov.au" in prompt


def test_earlier_videos_reads_the_newest_folders_first(tmp_path):
    for name, hook in [("2026-10-31-a", "First"), ("2026-11-07-b", "Second"), ("notes", "x"),
                       ("2026-11-09-no-video", "Never made")]:
        (tmp_path / name).mkdir()
        (tmp_path / name / ch.SCRIPT).write_text(json.dumps({"topic": name, "hook": hook}), encoding="utf-8")
        if name != "2026-11-09-no-video":  # no poses or a failed edit: no pack, so not a video yet
            (tmp_path / name / ch.PACK_MD).write_text("pack", encoding="utf-8")
    (tmp_path / "2026-11-08-broken").mkdir()
    (tmp_path / "2026-11-08-broken" / ch.SCRIPT).write_text("{", encoding="utf-8")
    (tmp_path / "2026-11-08-broken" / ch.PACK_MD).write_text("pack", encoding="utf-8")
    assert ch.earlier_videos(tmp_path) == [("2026-11-07-b", "Second"), ("2026-10-31-a", "First")]
    assert ch.earlier_videos(tmp_path / "missing") == []


# ---------------------------------------------------------------- poses and cards


def png(path, colour=(255, 0, 0, 255)):
    Image = pytest.importorskip("PIL.Image")  # Pillow is a runtime requirement; skip where it isn't installed
    Image.new("RGBA", (300, 300), colour).save(path)
    return path


def test_pose_files_need_every_pose_that_is_used(tmp_path):
    assert ch.pose_files(tmp_path / "missing", ["wave"]) is None
    (tmp_path / "wave.png").write_bytes(b"png")
    assert ch.pose_files(tmp_path, ["wave", "thumbs up"]) is None
    (tmp_path / "thumbs-up.png").write_bytes(b"png")
    assert ch.pose_files(tmp_path, ["wave", "thumbs up"]) == {"wave": tmp_path / "wave.png",
                                                               "thumbs up": tmp_path / "thumbs-up.png"}


def test_a_line_card_is_1080x1920_with_the_pose_in_the_bottom_right(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    out = tmp_path / "card.png"
    ch.draw_line_card(out, "Use a passphrase", png(tmp_path / "wave.png"), "THREATS BLOCKED: 6", 2, 5,
                      PROFILE.format)
    with Image.open(out) as card:
        assert card.size == (1080, 1920)
        assert card.getpixel((1080 - ch.MARGIN - 10, 1920 - ch.MARGIN - 10))[:3] == (255, 0, 0)
        assert card.getpixel((10, 1000))[:3] == ch.NAVY


def test_a_pose_that_is_not_a_picture_is_an_os_error(tmp_path):
    pytest.importorskip("PIL.Image")
    bad = tmp_path / "wave.png"
    bad.write_bytes(b"not a png")
    with pytest.raises(OSError):
        ch.draw_line_card(tmp_path / "card.png", "x", bad, "1", 1, 1, "x")


# ---------------------------------------------------------------- the post pack


def test_the_pack_has_titles_captions_credits_and_the_ai_label_for_each_platform(tmp_path):
    s = script()
    voice = PROFILE.voice_named("William")
    path = ch.write_pack(tmp_path, s, PROFILE, 6, voice)
    pack = json.loads((tmp_path / ch.POST_JSON).read_text(encoding="utf-8"))
    for platform in ("youtube", "instagram", "tiktok"):
        assert pack[platform]["title"].startswith("Lock your phone screen")
        assert pack[platform]["caption"].endswith("Made with AI tools.")
    assert pack["youtube"]["title"] == "Lock your phone screen #Shorts"
    assert GOV in pack["youtube"]["caption"] and "cyber.gov.au" in pack["tiktok"]["caption"]
    assert pack["hashtags"] == list(PROFILE.hashtags)
    assert any("en-AU-WilliamNeural" in c for c in pack["credits"])
    text = path.read_text(encoding="utf-8")
    for needed in ("## YouTube", "## Instagram", "## TikTok", "Altered content", "Add AI label",
                   "AI-generated content", "## Pre-post check", "I opened the link", "## Credits",
                   "Nothing here is posted by ARVEX"):
        assert needed in text
    assert text.count("- [ ]") == len(ch.CHECKLIST)


# ---------------------------------------------------------------- the question comment (#1305)


def test_the_question_is_parsed_saved_and_asked_for():
    s = script(question="  How fast does   your phone lock itself? ")
    assert s.question == "How fast does your phone lock itself?"
    assert s.to_json()["question"] == s.question and s.draft_json()["question"] == s.question
    assert ch.question_problems(s, ("Dilshan",)) == []
    assert "question" in ch.system_prompt(PROFILE, []).split("Keys:")[1]


@pytest.mark.parametrize("question", [None, 5, "", "   "])
def test_a_missing_question_is_a_problem_and_never_saved(question):
    over = {} if question is None else {"question": question}
    data = json.loads(draft())
    data.pop("question")
    data.update(over)
    s = ch.parse_script(json.dumps(data), PROFILE)
    assert s.question == "" and "question" not in s.to_json()
    assert ch.question_problems(s) == ["there is no question for the comments"]
    assert ch.problems(s, PROFILE) == []  # the rest of the script still passes: only the question is missing


@pytest.mark.parametrize("question,problem", [
    ("Do you lock your phone " + "really " * 12 + "fast?", "the question is 18 words"),
    ("Lock your phone today.", "one sentence ending in a question mark"),
    ("Locked? Tell me below?", "one sentence ending in a question mark"),
    ("Did cyber.gov.au help you?", "a link or hashtag"),
    ("Is #security your thing?", "a link or hashtag"),
    ("Do you follow @someone for tips?", "a real account named"),
    ("Did Claude help you lock it?", "names a word that must not appear"),
    ("Would Dilshan lock it?", "names a word that must not appear"),
])
def test_each_question_rule_is_checked(question, problem):
    found = ch.question_problems(script(question=question), ("Dilshan",))
    assert any(problem in f for f in found), found
    assert not any(question in f for f in found)  # our own words, never the question's text


def test_the_pack_shows_the_question_or_says_to_write_one(tmp_path):
    voice = PROFILE.voice_named("William")
    text = ch.write_pack(tmp_path, script(), PROFILE, 6, voice).read_text(encoding="utf-8")
    assert "## Question comment\nHow fast does your phone lock itself?\n" in text
    assert json.loads((tmp_path / ch.POST_JSON).read_text())["question"] == "How fast does your phone lock itself?"
    text = ch.write_pack(tmp_path, script(question=""), PROFILE, 6, voice).read_text(encoding="utf-8")
    assert f"## Question comment\n{ch.NO_QUESTION}\n" in text
    assert json.loads((tmp_path / ch.POST_JSON).read_text())["question"] is None

"""Contacts list (#60): lookup, read-back, the gated send and the voice commands. Temporary files and fakes only."""

import logging

import pytest

from arvex.contacts import CALL, EMAIL, TEXT, Contact, ContactBook, read_back, send_to_contact
from arvex.skills import SkillContext, discover
from arvex.skills.contacts import ContactsSkill
from arvex.tools.policy import ToolPolicy, deny_all

PHONE, MAIL = "+94 77 000 1111", "priya@example.invalid"
FILE = f"""
[[contacts]]
name = "Amma"
phone = "{PHONE}"
aliases = ["Mum", "Mother"]

[[contacts]]
name = "Priya Rao"
email = "{MAIL}"
aliases = ["Priya"]

[[contacts]]
name = "Sam Lee"
phone = "+1 555 0100"
aliases = ["Sam"]

[[contacts]]
name = "Sam Park"
phone = "+1 555 0101"
aliases = ["Sam"]
"""


def make(tmp_path, text=FILE):
    path = tmp_path / "contacts.toml"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    book = ContactBook(path)
    book.load()
    return book


def test_missing_file_is_an_empty_list(tmp_path):
    book = make(tmp_path, None)
    assert book.names() == []
    assert book.find("Mum").contact is None


def test_unreadable_file_is_empty_and_the_log_has_no_contents(tmp_path, caplog):
    with caplog.at_level(logging.DEBUG):
        book = make(tmp_path, f'[[contacts]]\nname = "X"\nphone = "{PHONE}\n')
    assert book.names() == []
    assert PHONE not in caplog.text


def test_broken_entries_are_skipped_without_their_contents(tmp_path, caplog):
    text = f"""
[[contacts]]
phone = "{PHONE}"
[[contacts]]
name = "Bad"
phone = 12345
[[contacts]]
name = "Worse"
aliases = "Mum"
[[contacts]]
name = "Good"
phone = "+1 555 0102"
"""
    with caplog.at_level(logging.DEBUG):
        book = make(tmp_path, text)
    assert book.names() == ["Good"]
    assert caplog.text.count("skipped") == 3
    assert PHONE not in caplog.text and "Bad" not in caplog.text and "12345" not in caplog.text


@pytest.mark.parametrize("who", ["mum", "Mum ", "MUM", "  amma", "MOTHER", "  mother  "])
def test_lookup_ignores_case_and_spaces_and_matches_aliases(tmp_path, who):
    assert make(tmp_path).find(who).contact.name == "Amma"


def test_extra_spaces_inside_a_name(tmp_path):
    assert make(tmp_path).find("priya   rao", EMAIL).contact.name == "Priya Rao"


def test_unknown_name_asks_and_returns_nobody(tmp_path):
    found = make(tmp_path).find("Bob")
    assert found.contact is None and found.said == "I don't have a Bob in your contacts."


def test_two_matches_asks_which_naming_both(tmp_path):
    found = make(tmp_path).find("sam")
    assert found.contact is None
    assert "Sam Lee" in found.said and "Sam Park" in found.said and found.said.endswith("?")


def test_name_and_alias_of_one_person_is_not_ambiguous(tmp_path):
    book = make(tmp_path, '[[contacts]]\nname = "Sam"\nphone = "1"\naliases = ["sam", "Sammy"]\n')
    assert book.find("sam").contact.name == "Sam"


def test_missing_number_or_address_is_said_plainly(tmp_path):
    book = make(tmp_path)
    assert book.find("Priya", TEXT).said == "I don't have a number for Priya Rao."
    assert book.find("Priya", CALL).contact is None
    assert book.find("Mum", EMAIL).said == "I don't have an email address for Amma."
    assert book.find("Priya", EMAIL).contact.email == MAIL


def test_read_back_names_the_person_and_asks(tmp_path):
    amma = make(tmp_path).find("Mum").contact
    assert read_back(amma, TEXT, "I'm on my way") == "Text Amma: I'm on my way. Shall I send it?"
    for channel in (TEXT, CALL, EMAIL):
        said = read_back(amma, channel, "hi")
        assert said.endswith("?") and PHONE not in said and "Amma" in said
    assert MAIL not in read_back(Contact("Priya", email=MAIL), EMAIL, "hello")


async def sends(tmp_path, confirm):
    book, calls = make(tmp_path), []

    async def sender(contact, channel, message):
        calls.append((contact.name, channel, message))
        return True

    said = await send_to_contact(book, ToolPolicy(), sender, "Mum", TEXT, "on my way", confirm)
    return said, calls


async def test_send_is_gated_deny_all_sends_nothing(tmp_path):
    said, calls = await sends(tmp_path, deny_all)
    assert calls == [] and "won't" in said


async def test_send_with_a_yes_calls_the_sender_once(tmp_path):
    seen = []

    async def yes(tool, args, tier):
        seen.append((tier, args))
        return True

    said, calls = await sends(tmp_path, yes)
    assert calls == [("Amma", TEXT, "on my way")] and said == "Sent."
    assert len(seen) == 1 and seen[0][0].value == "confirm" and PHONE not in str(seen)


async def test_send_to_unknown_or_ambiguous_never_asks_or_sends(tmp_path):
    book, calls = make(tmp_path), []

    async def sender(*a):
        calls.append(a)
        return True

    async def yes(*a):
        raise AssertionError("must not ask")

    for who in ("Bob", "Sam"):
        assert await send_to_contact(book, ToolPolicy(), sender, who, TEXT, "hi", yes)
    assert calls == []


async def test_a_failed_send_is_reported(tmp_path):
    async def sender(*a):
        return False

    async def yes(*a):
        return True

    said = await send_to_contact(make(tmp_path), ToolPolicy(), sender, "Mum", TEXT, "hi", yes)
    assert said == "I couldn't send that."


def test_found_with_the_other_skills():
    assert ContactsSkill in discover()


@pytest.mark.parametrize("text,expected", [
    ("who's in my contacts", "list"), ("ARVEX, who’s in my contacts?", "list"),
    ("Reload my contacts", "reload"), ("please reload my contacts.", "reload"),
    ("text Mum I'm late", None), ("who is in my contacts list for work", None), ("contacts", None)])
def test_phrases(tmp_path, text, expected):
    assert ContactsSkill(tmp_path / "c.toml").match(text) == expected


async def test_list_names_five_then_counts_the_rest(tmp_path):
    names = "".join(f'[[contacts]]\nname = "P{i}"\nphone = "{i}"\n' for i in range(8))
    (tmp_path / "c.toml").write_text(names, encoding="utf-8")
    skill = ContactsSkill(tmp_path / "c.toml")
    skill.setup(SkillContext())
    said = await skill.run(SkillContext(), "list")
    assert said == "You have 8 contacts: P0, P1, P2, P3, P4, and 3 more."


async def test_empty_list_and_reload_pick_up_changes(tmp_path):
    path = tmp_path / "c.toml"
    skill = ContactsSkill(path)
    skill.setup(SkillContext())
    assert await skill.run(SkillContext(), "list") == "Your contacts list is empty."
    path.write_text(FILE, encoding="utf-8")
    assert await skill.run(SkillContext(), "reload") == "Reloaded. I have 4 contacts."
    said = await skill.run(SkillContext(), "list")
    assert PHONE not in said and MAIL not in said and "Amma" in said


def test_skill_has_no_tools_so_claude_sees_no_numbers():
    assert ContactsSkill().tools() == []

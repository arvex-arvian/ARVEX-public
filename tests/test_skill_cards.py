"""Hide the list card by voice (#625)."""

from types import SimpleNamespace

import pytest

from arvex.skills import SkillContext, discover
from arvex.skills.cards import SAID_DONE, SAID_NOTHING, CardsSkill

from .fakes import RecordingHub


def make():
    hub = RecordingHub()
    skill = CardsSkill()
    ctx = SkillContext(hub=hub)
    assert skill.setup(ctx)
    return skill, ctx, hub


LIST = [{"text": "milk", "done": False}]
VAGUE = ["hide that", "put that away", "ARVEX, hide that please", "close that", "Close this."]


@pytest.mark.parametrize("text", ["Hide the list.", "hide the card", "close the list", "Close the card!",
                                  "clear the screen", "hey arvex can you close the card"])
def test_hide_phrases(text):
    skill, _, _ = make()
    assert skill.match(text) == "hide"


@pytest.mark.parametrize("text", ["hide captions", "hide the files on my desktop", "how do I hide that folder",
                                  "close the card game", "hide and seek", *VAGUE,
                                  "what's on the card", "clear the screen of my history and pictures", ""])
def test_unrelated_sentences_do_not_fire(text):
    skill, _, _ = make()
    assert skill.match(text) is None


@pytest.mark.parametrize("text", VAGUE)
async def test_vague_phrases_are_ours_only_while_a_card_is_showing(text):
    skill, _, hub = make()
    await hub.send_list("shopping", LIST)
    assert skill.match(text) == "hide"


async def test_the_card_stays_ours_while_speaking_and_through_the_follow_up_listen():
    skill, _, hub = make()
    await hub.set_state("thinking")
    await hub.send_list("shopping", LIST)
    await hub.set_state("speaking")
    await hub.set_state("listening", "follow-up")
    await hub.set_state("thinking", "transcribing")  # ARVEX's own echo: it listens on
    await hub.set_state("listening", "follow-up")
    assert skill.match("close that") == "hide"


HEARD = [  # how a spoken request reaches the skills (assistant.py: _listen, then _think_and_speak)
    [("listening", "follow-up"), ("thinking", "transcribing"), ("thinking", "")],  # said in the follow-up listen
    [("idle", ""), ("listening", ""), ("thinking", "transcribing"), ("thinking", "")],  # a new wake-word turn
    [("listening", "barge-in"), ("thinking", "transcribing"), ("thinking", "")],  # cut in while ARVEX speaks
]


@pytest.mark.parametrize("turn", HEARD)
@pytest.mark.parametrize("text", [*VAGUE, "hide the list"])
async def test_a_spoken_hide_while_the_card_is_up_runs_here_and_says_done(turn, text):
    skill, ctx, hub = make()
    await hub.set_state("thinking")
    await hub.send_list("shopping", LIST)
    await hub.set_state("speaking")
    for state, detail in turn:  # the face hides the card on hearing it; this turn's skill must still see it
        await hub.set_state(state, detail)
    assert skill.match(text) == "hide"
    assert await skill.run(ctx, "hide") == SAID_DONE
    assert hub.of_type("list")[-1] == {"type": "list", "hide": True}
    assert not hub.list_view


@pytest.mark.parametrize("turn", HEARD)
async def test_close_that_goes_elsewhere_on_the_turn_after_the_card_was_hidden(turn):
    skill, _, hub = make()
    await hub.set_state("thinking")
    await hub.send_list("shopping", LIST)
    await hub.set_state("speaking")
    for state, detail in turn:  # "open Chrome": heard while the card is up, which hides it on the face
        await hub.set_state(state, detail)
    assert skill.match("open chrome") is None
    await hub.set_state("speaking")
    assert not hub.list_view
    for state, detail in HEARD[0]:  # then "close that" in the follow-up listen
        await hub.set_state(state, detail)
    assert skill.match("close that") is None  # left for Claude to close the app, or the shop covers


async def test_a_new_turn_after_the_card_timed_out_does_not_count_it(monkeypatch):
    import arvex.hub

    now = [1000.0]
    monkeypatch.setattr(arvex.hub, "time", SimpleNamespace(monotonic=lambda: now[0]))  # the hub's clock only
    skill, _, hub = make()
    await hub.send_list("shopping", LIST)
    await hub.set_state("idle")
    now[0] += arvex.hub.LIST_CARD_SECONDS + 1  # the face hid it by itself
    for state, detail in HEARD[1][1:]:
        await hub.set_state(state, detail)
    assert skill.match("close that") is None


async def test_close_that_goes_elsewhere_after_the_card_timed_out(monkeypatch):
    import arvex.hub

    now = [1000.0]
    monkeypatch.setattr(arvex.hub, "time", SimpleNamespace(monotonic=lambda: now[0]))  # the hub's clock only
    skill, _, hub = make()
    await hub.send_list("shopping", LIST)
    await hub.set_state("speaking")
    now[0] += 60  # a long read-out holds the card
    assert hub.list_view
    await hub.set_state("idle")
    now[0] += arvex.hub.LIST_CARD_SECONDS - 0.1
    assert skill.match("close that") == "hide"
    now[0] += 0.2  # the face hid it by itself (also covers Esc and a dropped link)
    assert skill.match("close that") is None


async def test_hiding_a_shown_card_tells_the_face_and_says_done():
    skill, ctx, hub = make()
    await hub.send_list("shopping", [{"text": "milk", "done": False}], None)
    assert hub.list_view
    assert await skill.run(ctx, "hide") == SAID_DONE
    assert hub.of_type("list")[-1] == {"type": "list", "hide": True}
    assert not hub.list_view


async def test_with_no_card_it_says_so_briefly():
    skill, ctx, hub = make()
    assert await skill.run(ctx, "hide") == SAID_NOTHING
    assert hub.of_type("list") == [{"type": "list", "hide": True}]  # still told, in case a face holds a stale card


async def test_with_no_hub_it_says_so_and_does_not_crash():
    skill = CardsSkill()
    assert await skill.run(SkillContext(), "hide") == SAID_NOTHING


def test_the_skill_is_found_automatically():
    assert CardsSkill in discover()

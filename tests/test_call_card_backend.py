"""The call card's backend (#1358): clean_call, the hub's show/hide and hello, the voice commands and HANG UP."""
import asyncio
import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from arvex import hub_call
from arvex.calls import card
from arvex.calls.card import clean_call, is_active
from arvex.hub import UIHub
from arvex.skills import SkillContext
from arvex.skills import call_card as skill_mod
from arvex.skills.call_card import CallCardSkill
from arvex.skills.cards import CardsSkill

CARD = {"id": "c1", "who": "Dr Perera's clinic", "goal": "Book a check-up for Friday", "stage": "on_call",
        "lines": [["They said", "We have 10am"], ["Try", "10am works"]]}


class Hub(UIHub):
    def __init__(self):
        super().__init__()
        self.sent = []

    async def broadcast(self, message):
        self.sent.append(message)


def run(coro):
    return asyncio.run(coro)


def test_clean_call_matches_the_face_rules():
    assert clean_call(CARD) == CARD
    assert clean_call({"who": "x", "stage": "nope"}) is None
    assert clean_call({"who": "  ", "stage": "dialing"}) is None
    assert clean_call("card") is None
    booked = clean_call({"who": "x", "stage": "booked", "outcome": "call_back_needed"})
    assert booked["outcome"] == "booked"
    odd = clean_call({"id": "bad id!", "who": "w" * 99, "stage": "ended", "outcome": "won", "summary": "  ",
                      "lines": [["a" * 30, "b" * 300]] * 9 + [["only one"], [1, 2]]})
    assert odd["id"] == "" and len(odd["who"]) == 60 and "outcome" not in odd and "summary" not in odd
    assert len(odd["lines"]) == 6 and odd["lines"][0] == ["a" * 16, "b" * 160]
    assert is_active(CARD) and not is_active({"stage": "ended"}) and not is_active(None)


def test_hub_show_hide_and_bad_cards():
    hub = Hub()
    assert run(hub.show_call(CARD)) is True
    assert hub.sent[-1] == {"type": "call", **CARD} and hub.call_shown == CARD
    assert run(hub.show_call({"who": "", "stage": "dialing"})) is False
    assert hub.call == CARD and len(hub.sent) == 1
    run(hub.hide_call())
    assert hub.sent[-1] == {"type": "call", "hide": True} and hub.call_shown is None


def test_an_ended_card_leaves_the_hello_after_the_face_hides_it(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(hub_call.time, "monotonic", lambda: clock[0])
    hub = Hub()
    run(hub.show_call({**CARD, "stage": "ended"}))
    assert hub.call_shown
    clock[0] += hub_call.ENDED_CARD_SECONDS + 1
    assert hub.call_shown is None
    run(hub.show_call(CARD))  # an active call stays however long it runs
    clock[0] += 3600
    assert hub.call_shown == CARD


@pytest.mark.parametrize("said,want", [("show the call card", "show"), ("ARVEX, show me the call card", "show"),
                                       ("bring back the call", "show"), ("hide the call card", "hide"),
                                       ("close the call card please", "hide"), ("show the calendar", None),
                                       ("call mum", None)])
def test_match(said, want):
    assert CallCardSkill().match(said) == want


def test_voice_show_and_hide():
    hub = Hub()
    skill = CallCardSkill()
    skill.setup(SkillContext(hub=hub))
    ctx = SkillContext(hub=hub)
    assert run(skill.run(ctx, "show")) == skill_mod.SAID_NO_CALL
    run(hub.show_call(CARD))
    assert run(skill.run(ctx, "show")) == skill_mod.SAID_SHOWN and hub.sent[-1]["type"] == "call"
    assert run(skill.run(ctx, "hide")) == skill_mod.SAID_HIDDEN and hub.call_shown is None
    assert run(skill.run(ctx, "hide")) == skill_mod.SAID_NOTHING
    assert run(skill.run(ctx, "show")) == skill_mod.SAID_SHOWN and hub.sent[-1] == {"type": "call", **CARD}
    assert hub.call_shown == CARD


def test_show_does_not_bring_back_an_old_ended_card(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(hub_call.time, "monotonic", lambda: clock[0])
    hub = Hub()
    skill = CallCardSkill()
    ctx = SkillContext(hub=hub)
    run(hub.show_call({**CARD, "stage": "ended"}))
    clock[0] += 86400  # a day later
    sent = len(hub.sent)
    assert run(skill.run(ctx, "show")) == skill_mod.SAID_NO_CALL and len(hub.sent) == sent


def test_clear_the_screen_also_hides_the_call_card():
    hub = Hub()
    cards = CardsSkill()
    cards.setup(SkillContext(hub=hub))
    run(hub.show_call(CARD))
    assert cards.match("clear the screen") == "hide"
    assert run(cards.run(SkillContext(hub=hub), "hide")) == "Done."
    assert hub.call_shown is None and {"type": "call", "hide": True} in hub.sent
    assert hub.call == CARD  # kept, so "show the call card" and HANG UP still work


@pytest.fixture
def wired(tmp_path):
    skill_mod.clear_hooks()
    hub = Hub()
    from arvex.actionlog import ActionLog
    actions = ActionLog(tmp_path / "actions.jsonl")
    skill = CallCardSkill(actions=actions)
    skill.setup(SkillContext(hub=hub, settings=SimpleNamespace(db_path=None)))
    told = []
    skill_mod.on_hangup(lambda call_id: told.append(call_id))
    yield hub, actions, told
    skill_mod.clear_hooks()


def test_hang_up_tells_the_hooks_logs_and_ends_the_card(wired):
    hub, actions, told = wired
    run(hub.show_call(CARD))
    run(hub.handle_message({"type": "call_hangup", "id": "c1"}))
    assert told == ["c1"]
    assert hub.call["stage"] == "ended" and hub.sent[-1]["stage"] == "ended"
    entry = json.loads(actions.path.read_text(encoding="utf-8").splitlines()[-1])
    assert entry["tool"] == "call_hangup" and entry["how"] == "button" and entry["source"] == "face"


@pytest.mark.parametrize("message", [{"type": "call_hangup", "id": "old"}, {"type": "call_hangup", "id": ""},
                                     {"type": "call_hangup"}, {"type": "call_hangup", "id": 5}])
def test_stale_or_empty_hang_up_is_ignored(wired, message):
    hub, actions, told = wired
    run(hub.show_call(CARD))
    before = list(hub.sent)
    run(hub.handle_message(message))
    assert told == [] and hub.sent == before and not actions.path.exists()


def test_hang_up_on_an_ended_call_or_no_card_is_ignored(wired):
    hub, _actions, told = wired
    run(hub.handle_message({"type": "call_hangup", "id": "c1"}))
    run(hub.show_call({**CARD, "stage": "ended"}))
    run(hub.handle_message({"type": "call_hangup", "id": "c1"}))
    assert told == []


def test_a_broken_hook_does_not_stop_the_others(wired):
    hub, _actions, told = wired

    def broken(_call_id):
        raise RuntimeError("boom")

    skill_mod._hooks.insert(0, broken)

    async def later(call_id):
        told.append(f"async {call_id}")

    skill_mod.on_hangup(later)
    run(hub.show_call(CARD))
    run(hub.handle_message({"type": "call_hangup", "id": "c1"}))
    assert told == ["c1", "async c1"] and hub.call["stage"] == "ended"


@pytest.mark.parametrize("hide", ["call_card", "clear_the_screen"])
def test_hide_then_show_then_hang_up_on_a_live_call(wired, hide):
    hub, _actions, told = wired
    ctx = SkillContext(hub=hub)
    run(hub.show_call(CARD))
    if hide == "call_card":
        run(CallCardSkill().run(ctx, "hide"))
    else:
        run(CardsSkill().run(ctx, "hide"))
    assert hub.call_shown is None
    assert run(CallCardSkill().run(ctx, "show")) == skill_mod.SAID_SHOWN and hub.call_shown == CARD
    run(hub.handle_message({"type": "call_hangup", "id": "c1"}))
    assert told == ["c1"] and hub.call["stage"] == "ended"


def test_hang_up_works_while_the_card_is_hidden(wired):
    hub, _actions, told = wired
    run(hub.show_call(CARD))
    run(hub.hide_call())
    run(hub.handle_message({"type": "call_hangup", "id": "c1"}))
    assert told == ["c1"]


def test_a_hook_that_hangs_does_not_stop_the_card(wired, monkeypatch, caplog):
    hub, _actions, told = wired
    monkeypatch.setattr(skill_mod, "HOOK_SECONDS", 0.05)

    async def stuck(_call_id):
        await asyncio.Event().wait()

    skill_mod._hooks.insert(0, stuck)
    run(hub.show_call(CARD))
    with caplog.at_level(logging.WARNING, logger=skill_mod.log.name):
        run(asyncio.wait_for(hub.handle_message({"type": "call_hangup", "id": "c1"}), 5))
    assert told == ["c1"] and hub.call["stage"] == "ended"
    assert "took longer" in caplog.text and "hook failed" not in caplog.text  # a timeout, not a crash, on 3.10 too


def test_a_newer_card_while_hooks_run_is_not_overwritten(wired):
    hub, _actions, _told = wired
    newer = {**CARD, "id": "c2", "stage": "dialing"}

    async def call_loop_moves_on(_call_id):
        await hub.show_call(newer)

    skill_mod.on_hangup(call_loop_moves_on)
    run(hub.show_call(CARD))
    run(hub.handle_message({"type": "call_hangup", "id": "c1"}))
    assert hub.call == newer and hub.sent[-1] == {"type": "call", **newer}


def test_two_faces_tapping_hang_up_at_once_run_the_hooks_once(wired):
    hub, actions, told = wired

    async def slow(call_id):
        await asyncio.sleep(0.01)
        told.append(f"slow {call_id}")

    skill_mod.on_hangup(slow)

    async def both():
        await hub.show_call(CARD)
        tap = {"type": "call_hangup", "id": "c1"}
        await asyncio.gather(hub.handle_message(tap), hub.handle_message(tap))

    run(both())
    assert told == ["c1", "slow c1"]
    assert len(actions.path.read_text(encoding="utf-8").splitlines()) == 1


def test_card_limits_match_the_face():
    js = (Path(__file__).resolve().parents[1] / "web" / "call-card.js").read_text(encoding="utf-8")
    for name in ("MAX_WHO", "MAX_GOAL", "MAX_SUMMARY", "MAX_LINES", "MAX_LABEL", "MAX_LINE", "MAX_ID"):
        assert int(re.search(rf"const {name} = (\d+);", js)[1]) == getattr(card, name), name
    for name in ("STAGES", "ACTIVE"):
        assert tuple(re.findall(r'"(\w+)"', re.search(rf"const {name} = \[(.*?)\];", js)[1])) == getattr(card, name)
    assert tuple(re.findall(r"(\w+):", re.search(r"const OUTCOMES = \{(.*?)\};", js)[1])) == card.OUTCOMES
    assert int(re.search(r"const END_HIDE_MS = (\d+);", js)[1]) / 1000 < hub_call.ENDED_CARD_SECONDS


async def test_a_new_face_gets_the_call_card_in_its_hello():
    from aiohttp.test_utils import TestClient, TestServer

    from arvex.server import create_app

    hub = UIHub()
    async with TestClient(TestServer(create_app(hub))) as client:
        ws = await client.ws_connect("/ws")
        assert "call" not in await ws.receive_json()
        await ws.close()
        await hub.show_call(CARD)
        ws = await client.ws_connect("/ws")
        assert (await ws.receive_json())["call"] == CARD  # a reload mid-call gets the card back
        await ws.close()

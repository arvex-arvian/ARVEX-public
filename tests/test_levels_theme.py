"""HQ follows the theme on every tab (#1239): `/levels?only=theme`, the theme skill telling it, and the prompt lines."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from aiohttp import WSServerHandshakeError

from arvex import themes
from arvex.brain.prompts import SYSTEM_PROMPT
from arvex.levels import LevelFeed
from arvex.levels_theme import MAX_THEME_WATCHERS, ThemeWatchers
from arvex.skills import SkillContext
from arvex.skills._theme_setting import ThemeSetting
from arvex.skills._theme_words import ThemeRequest
from arvex.skills.theme import ThemeSkill

from .fakes import RecordingHub
from .test_levels import BrokenWS, GoodWS, StuckWS, client, within  # noqa: F401  (client is a fixture)

HQ_ORIGIN = {"Origin": "http://127.0.0.1:8770"}
THEME = "/levels?only=theme"
BLUE_GREEN = themes.message(themes.get("blue-green"))
OFF = themes.message(None)


# ---- the watchers ---------------------------------------------------------------------------------------------

async def test_announce_keeps_the_theme_and_sends_it_to_every_watcher():
    watchers, a, b = ThemeWatchers(), GoodWS(), GoodWS()
    assert watchers.last == OFF  # the normal colours until the theme skill says otherwise
    assert watchers.add(a) and watchers.add(b)
    await within(watchers.announce(BLUE_GREEN))
    assert watchers.last == BLUE_GREEN
    assert [json.loads(t) for t in a.sent] == [json.loads(t) for t in b.sent] == [BLUE_GREEN]


async def test_a_stuck_or_broken_watcher_is_dropped_and_never_holds_up_the_others():
    watchers = ThemeWatchers(send_timeout=0.05)
    good, stuck, broken, closed = GoodWS(), StuckWS(), BrokenWS(), GoodWS()
    closed.closed = True
    dropped = []
    for ws in (good, stuck, broken, closed):
        watchers.add(ws, lambda ws=ws: dropped.append(ws))
    await within(watchers.announce(BLUE_GREEN), 1.0)  # one stuck socket costs one timeout, not one each
    assert len(watchers) == 1 and dropped == [stuck, broken, closed]
    await within(watchers.announce(OFF))
    assert [json.loads(t) for t in good.sent] == [BLUE_GREEN, OFF] and closed.sent == []


async def test_the_cap_counts_only_watchers_still_open():
    watchers = ThemeWatchers()
    socks = [GoodWS() for _ in range(MAX_THEME_WATCHERS)]
    assert all(watchers.add(ws) for ws in socks) and watchers.full
    assert not watchers.add(GoodWS())
    await watchers.remove(socks[0])
    assert watchers.add(GoodWS())


def test_the_feed_has_its_own_theme_watchers():
    assert isinstance(LevelFeed().theme, ThemeWatchers)


# ---- the server -----------------------------------------------------------------------------------------------

async def test_hq_gets_the_theme_on_connecting_and_on_each_change_and_never_level_frames(client):  # noqa: F811
    client.feed.theme.last = BLUE_GREEN
    ws = await within(client.ws_connect(THEME, headers=HQ_ORIGIN))
    assert json.loads((await within(ws.receive())).data) == BLUE_GREEN
    assert not client.feed.active  # the mic does no work for it
    await asyncio.sleep(0.05)  # several level ticks (every 0.01 s) would have come by now on the levels path
    await within(client.feed.theme.announce(OFF))
    assert json.loads((await within(ws.receive())).data) == OFF  # the next message is the change, not a frame
    await within(ws.send_str(json.dumps({"type": "ask", "text": "hello"})))  # read and dropped
    await within(client.feed.theme.announce(BLUE_GREEN))
    assert json.loads((await within(ws.receive())).data) == BLUE_GREEN
    assert not client.hub.clients  # never a face
    await within(ws.close())
    await within(_until(lambda: len(client.feed.theme) == 0))


@pytest.mark.parametrize("origin", ["https://dilshan.example-tailnet.ts.net", "http://evil.example", "null",
                                    "http://127.0.0.1:8771"])
async def test_a_foreign_origin_is_refused_on_the_theme_socket_too(client, origin):  # noqa: F811
    with pytest.raises(WSServerHandshakeError) as err:
        await within(client.ws_connect(THEME, headers={"Origin": origin}))
    assert err.value.status == 403


async def test_a_fifth_theme_watcher_is_turned_away_but_the_chart_still_connects(client):  # noqa: F811
    socks = [await within(client.ws_connect(THEME, headers=HQ_ORIGIN)) for _ in range(MAX_THEME_WATCHERS)]
    with pytest.raises(WSServerHandshakeError) as err:
        await within(client.ws_connect(THEME, headers=HQ_ORIGIN))
    assert err.value.status == 503
    chart = await within(client.ws_connect("/levels", headers=HQ_ORIGIN))
    assert "mic" in json.loads((await within(chart.receive())).data)
    for ws in (*socks, chart):
        await within(ws.close())


async def _until(check, seconds: float = 5.0) -> None:
    while not check():
        await asyncio.sleep(0.01)


# ---- the theme skill ------------------------------------------------------------------------------------------

def make(tmp_path, levels):
    hub = RecordingHub()
    setting = ThemeSetting(tmp_path / "theme.json")
    skill = ThemeSkill(setting)
    ctx = SkillContext(hub=hub)
    skill.setup(ctx)
    ctx.assistant = SimpleNamespace(self_state=None, levels=levels)  # what Assistant.__init__ does after setup
    return skill


async def test_set_next_and_off_reach_hq_as_well_as_the_face(tmp_path):
    levels = SimpleNamespace(theme=ThemeWatchers())
    hq = GoodWS()
    levels.theme.add(hq)
    skill = make(tmp_path, levels)
    await skill.run(skill.ctx, ThemeRequest("set", "blue-green"))
    await skill.run(skill.ctx, ThemeRequest("next"))
    await skill.run(skill.ctx, ThemeRequest("off"))
    sent = [json.loads(t) for t in hq.sent]
    assert [m["name"] for m in sent] == ["Blue and green", "Blue and purple", None]
    assert sent == skill.ctx.hub.of_type("theme") and levels.theme.last == OFF


async def test_hq_opened_before_any_change_gets_the_saved_theme(tmp_path):
    (tmp_path / "theme.json").write_text(json.dumps({"theme": "burgundy-gold"}), encoding="utf-8")
    levels = SimpleNamespace(theme=ThemeWatchers())
    make(tmp_path, levels)
    await within(_until(lambda: levels.theme.last != OFF))  # seeded once the Assistant exists
    assert levels.theme.last == themes.message(themes.get("burgundy-gold"))


async def test_without_a_levels_feed_the_skill_carries_on_quietly(tmp_path):
    skill = make(tmp_path, None)
    assert await skill.run(skill.ctx, ThemeRequest("set", "white-rose")) == "White and rose theme on."
    assert skill.ctx.hub.of_type("theme")[-1]["name"] == "White and rose"


# ---- the prompt (conversation-designer's lines, word for word) --------------------------------------------------

def test_the_prompt_tells_claude_colours_are_set_theme_and_not_the_face():
    prompt = " ".join(SYSTEM_PROMPT.split())
    assert ("set_theme changes your screen colours to a named theme (blue and green, blue and purple, burgundy and "
            "gold, white and rose) or off for your normal colours; a theme is not a face and does not change the "
            "room lights;") in prompt
    assert '"change your colours" is set_theme, "change your look" is set_face' in prompt
    assert "your own face, voice, screens, console, sleep, interruptions, colours or music." in prompt
